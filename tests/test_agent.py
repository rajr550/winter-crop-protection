import json
import os
import unittest
from copy import deepcopy
from datetime import timedelta
from threading import Event as Flag
from threading import Thread
from unittest.mock import Mock
from uuid import uuid4

from pydantic import ValidationError

from agent.contracts import Decision, Event, now
from agent.demo import Fixture, ident
from agent.store import Store, accept, history
from agent.tools import Unavailable


class Cases(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.run_event = self.f.agent.process
        self.addCleanup(self.f.db.db.close)

    def count(self, table):
        return self.f.db.row("SELECT COUNT(*) FROM " + table)[0]

    def test_crash_after_commit(self):
        e = self.f.event()
        self.run_event(e)
        self.assertIsNone(self.run_event(e))
        self.assertIsNone(self.run_event(self.f.event()))
        self.assertEqual(self.count("m2_outbox"), 1)
        self.assertEqual(self.f.data["plan"]["version"], 1)
        self.assertEqual(len(self.f.schedules), 1)

    def test_hindi_pump(self):
        f = self.f
        self.run_event(f.event())
        f.data["plan"]["version"] = 3
        request = f.chat("मेरा पानी का पंप खराब हो गया है")
        self.assertEqual(request["change"], {"pump_available": False})
        self.assertEqual(f.data["resources"]["version"], 5)
        f.chat("yes")
        self.assertTrue(f.data["resources"]["resources"]["pump_available"])
        e = f.inbound(prompt=request)
        frame = self.run_event(e)
        self.assertEqual(frame["plan_version"], 4)
        self.assertEqual(f.data["resources"]["version"], 6)
        self.assertEqual(f.data["resources"]["resources"]["water_litres"], 8000)
        for task in f.data["plan"]["tasks"]:
            self.assertFalse(task["required_resources"].get("pump_available"))
        self.assertIsNone(self.run_event(e))
        self.assertIsNone(
            self.run_event(
                f.event(
                    "RESOURCE_UPDATED", dict(resource_version=6, changed_fields=["pump_available"])
                )
            )
        )
        f.chat(prompt=request)
        self.assertEqual(f.data["resources"]["version"], 6)

    def test_expired_and_refused(self):
        f = self.f
        request = f.chat("pump failed")
        f.chat(prompt=request, yes=False)
        f.chat(prompt=request)
        request = f.chat("pump failed")
        stale = {**request, "expires_at": (now() - timedelta(seconds=1)).isoformat()}
        f.db.row_write(
            "UPDATE m2_messages SET body=? WHERE id=?", json.dumps(stale), request["message_id"]
        )
        f.chat(prompt=request)
        self.assertEqual(f.data["resources"]["version"], 5)

    def test_conflict(self):
        f = self.f
        request = f.chat("pump failed")
        f.data["resources"]["version"] = 6
        again = f.chat(prompt=request)
        self.assertNotEqual(request["confirmation_id"], again["confirmation_id"])
        self.assertEqual(again["resource_version"], 6)
        self.assertTrue(f.data["resources"]["resources"]["pump_available"])

    def test_partial_failure_after_write(self):
        f = self.f
        e = f.inbound(prompt=f.chat("pump failed"))
        orig = f.tool

        def fail(event, name, **kw):
            result = orig(event, name, **kw)
            if name == "patch":
                raise TimeoutError()
            return result

        f.tool = fail
        with self.assertRaises(TimeoutError):
            self.run_event(e)
        f.tool = orig
        self.assertEqual(self.run_event(e)["plan_version"], 1)
        self.assertEqual(f.data["resources"]["version"], 6)

    def test_partial_failure_after_plan(self):
        f = self.f
        e = f.event()
        orig = f.tool

        def fail(event, name, **kw):
            result = orig(event, name, **kw)
            if name == "publish":
                raise TimeoutError()
            return result

        f.tool = fail
        with self.assertRaises(TimeoutError):
            self.run_event(e)
        f.tool = orig
        self.assertEqual(self.run_event(e)["plan_version"], 1)
        self.assertEqual(len(f.schedules), 1)

    def test_isolation(self):
        f = self.f
        a = f.inbound("weather")
        other = Fixture(f.db, 1000)
        b = other.event()
        with self.assertRaises(PermissionError):
            self.run_event(a.model_copy(update={"farmer_id": b.farmer_id}))
        with self.assertRaises(PermissionError):
            other.agent.process(other.event("USER_MESSAGE", a.payload))
        with self.assertRaises(PermissionError):
            with f.db.tx() as c:
                history(c, a.model_copy(update={"conversation_id": b.conversation_id}))
        self.assertEqual(self.count("m2_outbox"), 0)

    def test_duplicate_incoming(self):
        f = self.f
        e = f.inbound("weather")
        with f.db.tx() as c:
            raw = history(c, e)["items"][0]
            raw.pop("seq")
            self.assertFalse(accept(c, e, raw)[1])
            with self.assertRaises(ValueError):
                accept(c, e, dict(raw, content="changed"))
        self.run_event(e)
        with f.db.tx() as c:
            self.assertEqual(history(c, e, 1)["next_seq"], 2)

    def test_followup(self):
        f = self.f
        self.run_event(f.event())
        fid = next(iter(f.schedules))
        due = (now() - timedelta(minutes=1)).isoformat()
        f.db.row_write("UPDATE m2_followups SET due=?", (due))
        payload = dict(followup_id=fid, due_at=due)
        self.assertEqual(self.run_event(f.event("FOLLOWUP_DUE", payload))["plan_version"], 1)
        self.assertIsNone(self.run_event(f.event("FOLLOWUP_DUE", payload)))
        f.db.row_write("UPDATE m2_followups SET active=1")
        f.chat("resources")
        self.assertIsNone(self.run_event(f.event("FOLLOWUP_DUE", payload)))

    def test_resolution(self):
        f = self.f
        self.run_event(f.event())
        f.data["incident"]["status"] = "CLOSED"
        self.assertIsNone(self.run_event(f.event()))
        self.assertIsNotNone(
            self.run_event(f.event("FROST_RESOLVED", dict(revision=2, reason="clear")))
        )
        self.assertIsNone(
            self.run_event(f.event("FROST_RESOLVED", dict(revision=2, reason="clear")))
        )
        self.assertEqual(f.db.row("SELECT active FROM m2_followups"), (0,))

    def test_closed_while_planning(self):
        f = self.f
        orig = f.advise

        def close(e, data):
            f.data["incident"]["status"] = "CLOSED"
            return orig(e, data)

        f.advise = close
        self.run_event(f.event())
        self.assertIsNone(f.data["plan"])

    def test_escalate_forecast_preserve_completed(self):
        f = self.f
        self.run_event(f.event())
        task = f.data["plan"]["tasks"][0]
        task["status"] = "COMPLETED"
        completed = deepcopy(task)
        f.data["resources"]["resources"]["pump_available"] = False
        f.data["incident"].update(revision=2, assessment_id=ident(900))
        f.data["risk"].update(assessment_id=ident(900), severity="CRITICAL")
        self.assertEqual(
            self.run_event(f.event("FROST_ESCALATED", dict(revision=2, previous_severity="HIGH")))[
                "plan_version"
            ],
            2,
        )
        self.assertEqual(f.data["plan"]["tasks"][0], completed)
        self.assertIsNone(self.run_event(f.event("FORECAST_UPDATED", dict(revision=1))))
        f.data["incident"].update(revision=3, assessment_id=ident(901))
        f.data["risk"]["assessment_id"] = ident(901)
        self.assertEqual(self.run_event(f.event("FORECAST_UPDATED"))["plan_version"], 3)

    def test_unsupported(self):
        f = self.f
        f.data["weather"]["stale"] = True
        self.assertIsNone(self.run_event(f.event())["plan_id"])
        f.data["weather"]["stale"] = False
        f.data["farm"]["plots"][1]["growth_stage"] = None
        self.assertIsNone(self.run_event(f.event())["plan_id"])
        f.data["farm"]["plots"][1]["growth_stage"] = "Fruiting"
        orig = f.advise
        for change in (
            {"required_resources": {"workers": 10}},
            {"references": []},
            {"deadline": now().isoformat()},
            {"plot_id": ident(900)},
        ):

            def bad(e, data):
                proposal = orig(e, data)
                proposal["tasks"][0].update(change)
                return proposal

            f.advise = bad
            self.assertIsNone(self.run_event(f.event())["plan_id"])
        self.assertIsNone(f.data["plan"])

    def test_missing_services(self):
        f = self.f
        f.agent.advisor = None
        self.assertIsNone(self.run_event(f.event())["plan_id"])
        f.agent.router = Mock()
        f.agent.router.route.side_effect = Unavailable()
        self.assertEqual(f.chat("resources")["language"], "hi")
        self.assertFalse(f.ops)

    def test_validation(self):
        data = self.f.event().model_dump()
        for update in (
            {"sequence": 0},
            {"event_id": "bad"},
            {"timestamp": "2026-01-01T12:00:00"},
            {"payload": {}},
            {"schema_version": "2.0"},
        ):
            with self.assertRaises(ValidationError):
                Event.model_validate({**data, **update})
        for change in (
            {"workers": -1},
            {"pump_available": 1},
            {"water_litres": 5, "workers": 1.5},
            {"url": "bad"},
        ):
            with self.assertRaises(ValidationError):
                Decision(intent="change", change=change)

    def test_no_unreviewed_plan_read(self):
        self.run_event(self.f.event())
        self.f.data["plan"]["tasks"][0]["references"][0]["reviewed"] = False
        self.assertIsNone(self.f.chat("plan")["plan_id"])

    def test_guidance_does_not_publish(self):
        f = self.f
        f.agent.router = Mock()
        f.agent.router.route.return_value = Decision(intent="guidance", topic="water")
        f.advise = Mock(wraps=f.advise)
        self.assertTrue(f.chat("water advice")["references"])
        self.assertEqual(f.advise.call_args.args[1]["topic"], "water")
        self.assertEqual(f.ops, {})

    def test_outside_incident(self):
        f = self.f
        f.inc = None
        self.assertIn("8.5", f.chat("weather")["content"])
        self.assertIsNone(f.chat("plan")["plan_id"])

    def test_late_replay(self):
        older = self.f.inbound("pump failed")
        self.f.chat("resources")
        self.assertIsNone(self.run_event(older))
        self.assertEqual(self.count("m2_review"), 1)


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "requires isolated PostgreSQL")
class Parallel(unittest.TestCase):
    def test_two_real_connections(self):
        from psycopg2 import connect

        dsn = os.environ["TEST_DATABASE_URL"]
        schema = "test_" + uuid4().hex
        with connect(dsn) as con:
            with con.cursor() as c:
                c.execute("CREATE SCHEMA " + schema)
        self.addCleanup(self.drop, con, schema)
        scoped = dsn + ("&" if "?" in dsn else "?") + "options=-csearch_path%3D" + schema
        dbs = [Store(scoped), Store(scoped)]
        for db in dbs:
            self.addCleanup(db.db.close)
        a, b = Fixture(dbs[0]), Fixture(dbs[1], 1000)
        start, release = Flag(), Flag()
        orig = a.advise

        def pause(e, data):
            start.set()
            release.wait(8)
            return orig(e, data)

        a.advise = pause
        replies = []
        first = a.event()
        thread = Thread(target=lambda: replies.append(a.agent.process(first)))
        thread.start()
        try:
            self.assertTrue(start.wait(5))
            self.assertIsNotNone(b.agent.process(b.event()))
            with self.assertRaises(RuntimeError):
                b.agent.process(first)
        finally:
            release.set()
            thread.join()
        self.assertEqual(replies[0]["plan_version"], 1)
        self.assertIsNone(b.agent.process(first))
        prompt = a.chat("pump failed, time 40 min, water 500")
        a.agent.store = dbs[1]
        self.assertEqual(a.chat(prompt=prompt)["plan_version"], 2)
        self.assertEqual(a.data["resources"]["resources"]["water_litres"], 500)
        self.assertIn("finish_by", dbs[0].limits(first))
        self.assertEqual(dbs[1].limits(b.event()), {})

    @staticmethod
    def drop(con, schema):
        with con:
            with con.cursor() as c:
                c.execute("DROP SCHEMA " + schema + " CASCADE")
        con.close()
