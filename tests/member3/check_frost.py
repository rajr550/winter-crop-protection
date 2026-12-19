"""Explicit Windows integration test. Requires the pinned encoder and pgserver."""

import json
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError

from frost_review import ROOT, RUN, Scenario, opened, review, review_snapshot, worker_snapshot


class FrostReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        RUN.mkdir(exist_ok=True)
        tmp = stack.enter_context(tempfile.TemporaryDirectory(dir=RUN))
        cls.db, cls.encoder = stack.enter_context(opened(tmp, True))
        cls.cases = json.loads((ROOT / "examples/frost_review.json").read_text("utf8"))

    def run_case(self, number, **changes):
        s = Scenario.model_validate(self.cases[number] | changes)
        r = review(self.db, self.encoder, s)
        self.assertFalse(r["publishable"])
        for item in r["references"] + r["options"]:
            self.assertEqual(item["crop"], s.crop)
            self.assertIn(s.stage, item["stages"])
            self.assertTrue(r["sources"][item["source"]]["url"].startswith("https://"))
        self.assertFalse(any(i["phase"] == "historical" for i in r["options"]))
        return r

    def test_tomato_substitution(self):
        self.assertEqual(self.run_case(0)["options"][0]["id"], "tomato-cover")
        alt = self.run_case(0, resources=["waxed_cups", "labour", "monitoring"])
        self.assertEqual([x["id"] for x in alt["options"]], ["tomato-cups"])
        self.assertFalse(self.run_case(0, minimum_c=-4)["options"])
        self.assertFalse(self.run_case(0, frost_warning=False)["options"])

    def test_wheat_exposure_and_timing(self):
        r = self.run_case(1)
        self.assertEqual(r["references"][0]["reference_c"], [-4.44])
        self.assertEqual(r["references"][0]["temperature"]["minutes"], 120)
        self.assertEqual(r["options"][0]["id"], "wheat-scout")
        self.assertFalse(self.run_case(1, minimum_c=2)["options"])
        self.assertFalse(self.run_case(1, stage="tillering")["options"])

    def test_potato_labour_and_stage(self):
        self.assertFalse(self.run_case(2)["options"])
        r = self.run_case(2, resources=["labour", "monitoring", "cover"])
        self.assertEqual(r["options"][0]["id"], "potato-cover")
        self.assertFalse(self.run_case(2, stage="stored tubers")["references"])

    def test_no_invented_mustard_temperature(self):
        r = self.run_case(3)
        self.assertEqual(r["options"][0]["source"], "cold")
        self.assertFalse(any("temperature" in i for i in r["references"]))
        self.assertFalse(self.run_case(3, water_l=0)["options"])
        self.assertFalse(self.run_case(3, resources=["water"])["options"])

    def test_grape_design(self):
        r = self.run_case(4)
        self.assertEqual(r["options"][0]["capacity"]["litres_for_assumed_window"], 56000)
        self.assertEqual(r["references"][0]["reference_c"], [-2.8, -6.1])
        for change in (
            dict(water_l=55999),
            dict(flow_l_min=230),
            dict(wind_ms=0.6),
            dict(rotation_s=45),
            dict(minimum_c=-3),
            dict(resources=[]),
        ):
            self.assertFalse(self.run_case(4, **change)["options"])

    def test_cultivar_and_season(self):
        self.assertFalse(self.run_case(4, cultivar="Thompson Seedless")["references"])
        self.assertFalse(self.run_case(4, stage="dormant")["options"])
        r = self.run_case(4, stage="dormant", phase="seasonal", resources=["labour"])
        self.assertEqual(r["options"][0]["id"], "grapes-pruning")

    def test_invalid_inputs(self):
        for change in (
            dict(crop="apple"),
            dict(water_l=-1),
            dict(wind_ms=float("nan")),
            dict(frost_warning="false"),
            dict(publish=True),
        ):
            with self.assertRaises(ValidationError):
                self.run_case(4, **change)

    def test_cosine_ranking(self):
        materials = ["cover", "waxed_cups", "labour", "monitoring"]
        for question, first in [
            ("individual waxed paper cups", "tomato-cups"),
            ("row cover exposed foliage", "tomato-cover"),
        ]:
            self.assertEqual(
                self.run_case(0, resources=materials, question=question)["options"][0]["id"], first
            )

    def test_repository_snapshots(self):
        for name, count in (("member3", 1), ("combined", 2)):
            raw = json.loads((ROOT / f"examples/{name}-request.json").read_text("utf8"))
            s = worker_snapshot(raw)
            result = review_snapshot(self.db, self.encoder, s, datetime.now(timezone.utc))
            self.assertEqual(len(result["plots"]), count)
            self.assertFalse(result["publishable"])
            if count == 2:
                self.assertIn("gap", result["plots"][0])
            tomato = result["plots"][-1]["evidence"]
            self.assertEqual(tomato["references"][0]["id"], "tomato-foliage")
            self.assertFalse(tomato["options"])
            self.assertFalse(tomato["scenario"]["frost_warning"])
            self.assertNotIn("previous_tasks", json.dumps(result))
            self.assertNotIn("farm_id", json.dumps(result))

    def test_worker_payload_and_weather(self):
        from intelligence.validation.models import Snapshot

        from agent.tools import advisor_payload

        raw = json.loads((ROOT / "examples/member3-request.json").read_text("utf8"))
        now = datetime.now(timezone.utc)
        raw["risk"].update(
            expected_start=now + timedelta(hours=1), expected_end=now + timedelta(hours=2)
        )
        raw["weather"].update(
            source="unit fixture",
            updated_at=now,
            hourly_forecast=[
                dict(time=now + timedelta(hours=h), temperature_c=t) for h, t in [(1, 0.5), (2, 0)]
            ],
        )
        s = Snapshot.model_validate(advisor_payload(raw))

        def plot():
            return review_snapshot(self.db, self.encoder, s, now)["plots"][0]["evidence"]

        r = plot()
        self.assertTrue(r["scenario"]["frost_warning"])
        self.assertEqual(r["scenario"]["minimum_c"], 0)
        self.assertNotIn("cover", r["scenario"]["resources"])
        s.resources.resources.protective_cover_acres = 3
        self.assertIn("cover", plot()["scenario"]["resources"])
        self.assertFalse(plot()["options"])  # No confirmation of monitoring in v1.
        s.weather.stale = True
        self.assertFalse(plot()["scenario"]["frost_warning"])
        s.weather.farm_id = s.risk.assessment_id
        with self.assertRaisesRegex(ValueError, "Farm mismatch"):
            plot()
