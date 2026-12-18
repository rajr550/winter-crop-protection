"""Exercise the merged worker and advisor without real farmers or AWS."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

import httpx

from agent.contracts import now
from agent.demo import Fixture
from agent.planning import select
from agent.tools import Router, Service, advisor_payload
from agent.worker import configured_advisor
from tests.test_dialogue import result

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agentic-intelligence"))
from intelligence.ingestion.catalogue import load
from intelligence.local_https import simulation_client
from intelligence.optimization.planner import plan
from intelligence.smoke import example
from intelligence.validation.models import Snapshot


class Bridge(unittest.TestCase):
    def setUp(self):
        self.f = Fixture(lang="en")
        self.addCleanup(self.f.db.db.close)

    def test_joint_https_guidance_preview_and_confirmation(self):
        f = self.f
        with simulation_client() as (client, key):
            calls = []
            client.event_hooks["request"].append(lambda req: calls.append(req.url.path))
            f.agent.advisor = Service(str(client.base_url), key, "advisor", client)
            f.agent.process(f.event())
            saved = deepcopy(f.data)
            writes = deepcopy(f.ops)
            for topic in ["general", "timing", "water", "equipment", "priority"]:
                frame = f.chat("guidance " + topic)
                self.assertTrue(frame["references"])
                self.assertIsNone(frame["plan_id"])
                self.assertEqual(calls[-1], "/internal/v1/guidance")
            # Only two acres of covers for a three-acre plot. No fallback to another topic.
            self.assertFalse(f.chat("guidance covers")["references"])
            preview = f.chat("what if pump failed")
            self.assertTrue(preview["references"])
            self.assertNotIn("pump", preview["references"][0]["equipment"])
            self.assertEqual(calls[-1], "/internal/v1/optimize")
            prompt = f.chat("pump failed")
            self.assertEqual(f.data, saved)
            self.assertEqual(f.ops, writes)
            confirmation = f.inbound(prompt=prompt)
            reply = f.agent.process(confirmation)
            self.assertEqual(reply["plan_version"], 2)
            self.assertNotIn("pump", reply["references"][0]["equipment"])
            self.assertEqual(f.data["plan"]["resource_version"], 6)
            self.assertIsNone(f.agent.process(confirmation))
            self.assertEqual(calls.count("/internal/v1/optimize"), 3)

    def test_model_read_tools_use_signed_advisor_without_writes(self):
        f = self.f
        runtime = Mock()
        runtime.converse.side_effect = [
            result("search_guidance", {"topic": "water"}),
            result("optimize_resources", {"change": {"pump_available": False}}, "b"),
            result("route_turn", {"intent": "answer"}, "c"),
            TimeoutError(),  # Keep the original evidence when the summary is unavailable.
        ]
        f.agent.router = Router("test", runtime)
        with simulation_client() as (client, key):
            calls = []
            client.event_hooks["request"].append(lambda req: calls.append(req.url.path))
            f.agent.advisor = Service(str(client.base_url), key, "advisor", client)
            saved = deepcopy(f.data)
            reply = f.chat("How much water? What if the pump fails?")
            self.assertEqual(calls, ["/internal/v1/guidance", "/internal/v1/optimize"])
            self.assertTrue(reply["references"])
            self.assertIsNone(reply["plan_id"])
            self.assertEqual(f.data, saved)
            self.assertFalse(f.ops)

    def test_decimal_boundary_and_real_overage(self):
        clock = now()
        body = example(clock)
        for plot, acres in zip(body["plots"], [0.5, 1]):
            plot["area_acres"] = acres
        caps = body["resources"]["resources"]
        caps["electricity_hours"] = 0.3
        result = plan(Snapshot.model_validate(body), load(True), clock, simulation=True)
        self.assertEqual([t["required_resources"]["electricity_hours"] for t in result["tasks"]],
                         [0.1, 0.2])
        self.assertEqual(len(select(result, body)["tasks"]), 2)
        caps["electricity_hours"] = 0.299
        with self.assertRaises(ValueError):
            select(result, body)

    def test_cached_plan_requires_fresh_weather(self):
        f = self.f
        f.agent.process(f.event())
        f.data["weather"]["updated_at"] = (now()-timedelta(hours=3)).isoformat()
        self.assertIn("stale", f.chat("plan")["content"])
        f.data["weather"].pop("updated_at")
        self.assertFalse(f.chat("why 1")["references"])

    def test_weather_changes_during_advice(self):
        for command in ["guidance", "what if pump failed", "replan"]:
            with self.subTest(command=command):
                f = Fixture(lang="en")
                self.addCleanup(f.db.db.close)
                original = f.advise

                def changed(event, snapshot):
                    result = original(event, snapshot)
                    f.data["weather"]["current"]["temperature_c"] = -10
                    return result

                f.advise = changed
                frame = f.chat(command)
                self.assertIn("records changed", frame["content"])
                self.assertFalse(frame["references"])
                self.assertFalse(f.ops)

    def test_simulated_evidence_and_late_tasks_withheld(self):
        clock = now()
        body = example(clock)
        result = plan(Snapshot.model_validate(body), load(True), clock, simulation=True)
        body["weather"]["source"] = "Field station"
        with self.assertRaises(ValueError):
            select(result, body)
        body["weather"]["source"] = "SIMULATION"
        body["constraints"] = {}
        result["tasks"][0]["deadline"] = body["risk"]["expected_end"]
        with self.assertRaises(ValueError):
            select(result, body)

    def test_service_errors_are_distinct_from_empty_guidance(self):
        f = self.f
        for status, payload in [(409, {}), (200, []), (200, dict(success=True, data=None, error=None))]:
            with httpx.Client(transport=httpx.MockTransport(
                lambda request: httpx.Response(status, json=payload)
            )) as client:
                f.agent.advisor = Service("https://advisor.invalid", "a"*32, "advisor", client)
                reply = f.chat("guidance")
                expected = "cannot verify" if isinstance(payload, dict) and payload.get("success") else "unavailable"
                self.assertIn(expected, reply["content"])
                self.assertFalse(f.ops)

    def test_configuration(self):
        self.assertIsNone(configured_advisor({}))
        env = dict(CENTRAL_SIGNING_KEY="c"*32, ADVISOR_URL="https://advisor.invalid")
        for key in ["short", env["CENTRAL_SIGNING_KEY"]]:
            with self.assertRaises(ValueError):
                configured_advisor(dict(env, ADVISOR_SIGNING_KEY=key))
        with self.assertRaises(ValueError):
            configured_advisor(dict(env, ADVISOR_URL="https://advisor.invalid/api/v1",
                                    ADVISOR_SIGNING_KEY="a"*32))

    def test_only_required_central_data_crosses_boundary(self):
        clock = now()
        body = example(clock)
        body["previous_tasks"] = plan(Snapshot.model_validate(body), load(True), clock, True)["tasks"]
        body["previous_tasks"][0]["notes"] = "private"
        body["weather"]["coordinates"] = "private"
        body["risk"]["plot_assessments"][0]["comment"] = "private"
        body["resources"]["farmer_name"] = "private"
        body["weather"]["hourly_forecast"] = [
            dict(time=body["risk"]["expected_start"], temperature_c=1, station="private")
        ]
        sent = advisor_payload(body)
        self.assertNotIn("private", str(sent))
        parsed = Snapshot.model_validate(sent)
        self.assertEqual(parsed.previous_tasks[0].task_id, body["previous_tasks"][0]["task_id"])
        self.assertEqual(parsed.weather.hourly_forecast[0].temperature_c, 1)
        self.assertIn("notes", body["previous_tasks"][0])
