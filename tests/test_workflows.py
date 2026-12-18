"""Exercise the worker using real routing, state and validation plus fake external services."""

from copy import deepcopy
from datetime import timedelta
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from agent.commands import Commands
from agent.contracts import now
from agent.demo import Fixture, ident
from agent.tools import Router, schema


class Workflows(TestCase):
    def setUp(self):
        self.f = Fixture(lang="en")
        self.addCleanup(self.f.db.db.close)
        self.f.advise = Mock(wraps=self.f.advise)
        self.run_event = self.f.agent.process

    def start(self):
        return self.run_event(self.f.event())

    def snapshot(self):
        return self.f.advise.call_args.args[1]

    def test_production_bedrock_contract(self):
        br = Mock()
        model = Router("model", br)
        self.f.agent.router = model
        self.assertIn("workers_delta", schema()["properties"])
        values = dict(water_litres=2000, budget_inr=500, electricity_hours=2)
        decision = dict(intent="change", change=values, workers_delta=-1, available_minutes=180)
        br.converse.return_value = {
            "output": {
                "message": {"content": [{"toolUse": {"name": "route_turn", "input": decision}}]}
            }
        }
        request = self.f.chat(
            "I have 2,000 litres, power for two hours, one worker absent, ₹500 and three hours available."
        )
        self.assertEqual(request["change"], dict(values, workers=2))
        self.assertEqual(self.f.data["resources"]["version"], 5)
        self.assertIn("Finish by", request["content"])
        frame = self.f.chat(prompt=request)
        self.assertEqual(frame["plan_version"], 1)
        self.assertEqual(self.f.data["resources"]["version"], 6)
        self.assertIn("finish_by", self.snapshot()["constraints"])
        self.assertEqual(self.snapshot()["resources"]["resources"]["workers"], 2)
        self.assertEqual(br.converse.call_count, 1)

    def test_batch_atomic_on_refusal_and_replay(self):
        f = self.f
        text = "water 1200 L, workers 2, power outage, covers 0.5 acres, budget ₹500, pump failed, time 3 hours"
        prompt = f.chat(text)
        self.assertEqual(len(prompt["change"]), 6)
        f.chat(prompt=prompt, yes=False)
        self.assertEqual(f.data["resources"]["version"], 5)
        self.assertEqual(f.db.row("SELECT COUNT(*) FROM m2_limits"), (0,))
        e = f.inbound(prompt=f.chat(text))
        self.run_event(e)
        self.assertIsNone(self.run_event(e))
        self.assertEqual(f.data["resources"]["version"], 6)
        self.assertEqual(f.data["resources"]["resources"], prompt["change"])
        self.assertEqual(f.advise.call_count, 1)
        self.assertIn("finish_by", self.snapshot()["constraints"])
        restored = f.chat("1 worker joined, electricity 4 hours, pump fixed")
        self.assertEqual(
            restored["change"], dict(pump_available=True, electricity_hours=4, workers=3)
        )

    def test_stale_delta_never_reapplied(self):
        p = self.f.chat("1 worker absent")
        self.f.data["resources"].update(version=6)
        self.f.data["resources"]["resources"]["workers"] = 7
        self.assertEqual(self.f.chat(prompt=p)["type"], "AGENT_MESSAGE")
        self.assertEqual(self.f.data["resources"]["resources"]["workers"], 7)

    def test_reject_partial_or_ambiguous(self):
        for text in (
            "water 100, water 5",
            "workers 2, something",
            "water -1",
            "water 2 gallons",
            "pump failed, pump fixed",
            "pump failed?",
            "9 workers absent",
            "equipment failed",
        ):
            self.assertIn("specify", self.f.chat(text)["content"])
        self.assertFalse(self.f.ops)

    def test_hypothetical_is_read_only(self):
        self.start()
        ops = deepcopy(self.f.ops)
        before = deepcopy(self.f.data)
        result = self.f.chat("what if no water, pump failed, workers 1, budget 200?")
        self.assertIn("Nothing saved", result["content"])
        self.assertTrue(self.snapshot()["preview"])
        self.assertEqual(self.snapshot()["resources"]["resources"]["water_litres"], 0)
        self.assertIsNone(result["plan_id"])
        self.assertEqual(before, self.f.data)
        self.assertEqual(ops, self.f.ops)

    def test_languages(self):
        choice = Commands().route(
            "I have only 2,000 litres of water, electricity is available for 2 hours, 1 worker is absent and I cannot spend more than ₹500.",
            [],
            "en",
        )
        self.assertEqual(choice.workers_delta, -1)
        self.assertEqual(
            choice.change.values_dict(),
            dict(water_litres=2000, budget_inr=500, electricity_hours=2),
        )
        for text in ("पानी 500 लीटर, मजदूर 1", "पाणी 500 लिटर, कामगार 1"):
            d = Commands().route(text, [], "hi")
            self.assertEqual(d.change.values_dict(), dict(water_litres=500, workers=1))

    def test_weather_signals_are_owned_by_s1(self):
        self.start()
        f = self.f
        for rev, code in enumerate(
            [
                "EARLIER_ONSET",
                "TEMPERATURE_DROP",
                "COLD_WAVE",
                "EXTENDED_FROST",
                "RAIN",
                "HEAVY_RAIN",
            ],
            2,
        ):
            aid = str(uuid4())
            f.data["risk"].update(assessment_id=aid, change_codes=[code])
            f.data["incident"].update(assessment_id=aid, revision=rev)
            if code == "COLD_WAVE":
                f.data["risk"]["hazard_type"] = "COLD_WAVE"
            frame = self.run_event(f.event("FORECAST_UPDATED"))
            self.assertIn(code, self.snapshot()["change_codes"])
            self.assertEqual(frame["plan_version"], rev)
            if code == "COLD_WAVE":
                self.assertIn("Cold wave", frame["content"])
                self.assertNotIn("Frost risk", frame["content"])
            self.assertIsNone(self.run_event(f.event("FORECAST_UPDATED")))

    def test_two_crops_higher_risk_first_and_coverage(self):
        f = self.f
        f.data["risk"]["plot_assessments"][0]["risk_level"] = "CRITICAL"
        f.data["farm"]["plots"][0].update(growth_stage="Seedling", sowing_date="2026-12-15")
        original = f.advise

        def options(e, data):
            tomato = original(e, data)
            tomato["tasks"] = [t for t in tomato["tasks"] if t["plot_id"] == f.plot]
            tomato["tasks"][0]["priority"] = 1
            wheat = deepcopy(tomato)
            t = wheat["tasks"][0]
            t.update(plot_id=ident(103), task_id=ident(880), reason="Seedling stage, critical risk")
            t["references"][0].update(crop="Wheat", stage="Seedling")
            both = deepcopy(wheat)
            both["tasks"].append(deepcopy(tomato["tasks"][0]))
            both["tasks"][1]["priority"] = 2
            for t in both["tasks"]:
                t["required_resources"]["water_litres"] = 5000
            return {"options": [tomato, wheat, both]}

        f.advise = Mock(side_effect=options)
        reply = self.start()
        self.assertEqual(f.data["plan"]["tasks"][0]["plot_id"], ident(103))
        self.assertIn("No pending action for — Tomato", reply["content"])
        self.assertEqual(self.snapshot()["plots"][0]["sowing_date"], "2026-12-15")
        self.assertIn("Seedling stage, critical risk", f.chat("why 1")["content"])
        self.assertIn("Wheat", f.chat("risk")["content"])
        self.assertEqual(f.advise.call_count, 1)

    def test_missing_data_and_stale_forecast(self):
        f = self.f
        f.data["farm"]["plots"][1]["growth_stage"] = None
        self.assertIn("growth stage", self.start()["content"])
        f.advise.assert_not_called()
        f.data["farm"]["plots"][1]["growth_stage"] = "Fruiting"
        old = f.advise

        def stale(e, data):
            f.data["weather"]["stale"] = True
            return old(e, data)

        f.advise = stale
        self.assertIsNone(self.start()["plan_id"])
        self.assertFalse(f.ops)

    def test_feedback_persists_and_rejects_renamed_id(self):
        self.start()
        f = self.f
        old = f.advise

        def blocked(e, data):
            out = old(e, dict(data, constraints={}))
            out["tasks"][0]["task_id"] = str(uuid4())
            return out

        f.advise = Mock(side_effect=blocked)
        result = f.chat("task 1 failed")
        self.assertIsNone(result["plan_id"])
        self.assertEqual(self.snapshot()["constraints"]["excluded_tasks"][0]["reason"], "failed")
        self.assertIsNone(f.chat("plan")["plan_id"])
        self.assertEqual(f.data["plan"]["version"], 1)
        f.advise = old
        self.assertEqual(f.chat("reset limits")["plan_version"], 1)
        self.assertEqual(f.chat("plan")["plan_version"], 1)

    def test_feedback_requires_exact_task(self):
        self.start()
        self.assertIn("Which pending task", self.f.chat("task 8 rejected")["content"])
        self.assertEqual(self.f.advise.call_count, 1)
        for reason in ("missed", "rejected", "infeasible", "failed"):
            self.f.chat("task 1 " + reason)
            self.assertEqual(self.snapshot()["constraints"]["excluded_tasks"][0]["reason"], reason)
            self.f.chat("reset limits")

    def test_time_and_equipment_constraints(self):
        f = self.f
        self.start()
        old = f.advise

        def unchanged(e, data):
            out = old(e, data)
            out["tasks"][0]["deadline"] = f.deadline
            out["tasks"][0]["references"][0]["equipment"] = ["tractor"]
            return out

        f.advise = Mock(side_effect=unchanged)
        self.assertIsNone(f.chat("time 20 min")["plan_id"])
        self.assertIn("finish_by", self.snapshot()["constraints"])
        f.chat("reset limits")
        self.assertIsNone(f.chat("tractor broken")["plan_id"])
        self.assertEqual(self.snapshot()["constraints"]["exclude_equipment"], ["tractor"])

    def test_cheaper_and_retry_after_publish(self):
        f = self.f
        self.start()
        f.data["plan"]["estimated_cost_inr"] = 500
        proposal = deepcopy(f.data["plan"])

        def priced(e, data):
            return dict(tasks=proposal["tasks"], estimated_cost_inr=300, remaining_risks=[])

        f.advise = Mock(side_effect=priced)
        e = f.inbound("cheaper")
        old = f.tool

        def fail(event, name, **kw):
            out = old(event, name, **kw)
            if name == "publish":
                raise TimeoutError()
            return out

        f.tool = fail
        with self.assertRaises(TimeoutError):
            self.run_event(e)
        f.tool = old
        self.assertEqual(self.run_event(e)["plan_version"], 2)
        self.assertEqual(f.advise.call_count, 1)
        self.assertIsNone(f.chat("cheaper")["plan_id"])
        self.assertEqual(f.data["plan"]["version"], 2)

    def test_missed_deadline_on_followup(self):
        f = self.f
        self.start()
        old = deepcopy(f.data["plan"]["tasks"][0])
        past = (now() - timedelta(minutes=2)).isoformat()
        f.data["plan"]["tasks"][0]["deadline"] = past
        fid = next(iter(f.schedules))
        f.db.row_write("UPDATE m2_followups SET due=?", past)
        frame = self.run_event(f.event("FOLLOWUP_DUE", dict(followup_id=fid, due_at=past)))
        self.assertIn("deadline has passed", frame["content"])
        self.assertIn(old["task_id"], self.snapshot()["expired_task_ids"])
        if frame["plan_id"]:
            self.assertNotEqual(f.data["plan"]["tasks"][0]["task_id"], old["task_id"])
