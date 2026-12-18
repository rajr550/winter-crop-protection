import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "agentic-intelligence"))
WORKER = any((base / "agent/planning.py").is_file() for base in (ROOT, ROOT / "agentic-intelligence"))
from starlette.testclient import TestClient
from intelligence.api import create_app
from intelligence.smoke import example, headers
from intelligence.ingestion.catalogue import load, SHARED
from intelligence.optimization.planner import plan
from intelligence.validation.models import Snapshot

KEY = secrets.token_urlsafe(32)
PATH = "/internal/v1/optimize"
ZIP = Path(os.getenv("MEMBER3_ZIP", ROOT.parent / "Member-3-Assignment.zip"))


class Advisor(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.body = example(self.now)
        self.stock = self.body["resources"]["resources"]
        self.rules = load(True)

    def run_plan(self):
        return plan(Snapshot.model_validate(self.body), self.rules, self.now, True)

    def test_scarcity_and_deadlines(self):
        data = self.run_plan()
        self.assertEqual(data["estimated_cost_inr"], 115)
        first, second = data["tasks"]
        self.assertEqual(first["priority"], 1)
        self.assertLess(first["deadline"], second["deadline"])
        self.assertEqual(second["deadline"], self.body["constraints"]["finish_by"])
        self.stock["workers"] = 1
        only, = self.run_plan()["tasks"]
        self.assertEqual(only["plot_id"], first["plot_id"])
        self.assertIn(second["plot_id"], self.run_plan()["remaining_risks"][0])

    def test_resources(self):
        self.stock.update(water_litres=1000, pump_available=False)
        for task in self.run_plan()["tasks"]:
            self.assertNotIn("pump", task["references"][0]["equipment"])
            self.assertNotIn("water_litres", task["required_resources"])
        self.stock.update(electricity_hours=0, budget_inr=0)
        self.assertIsNone(self.run_plan())

    def test_cheaper(self):
        self.body["constraints"]["cost_below_inr"] = 115
        self.assertLess(self.run_plan()["estimated_cost_inr"], 115)
        self.body["constraints"]["cost_below_inr"] = 30
        self.assertIsNone(self.run_plan())

    def test_timing(self):
        self.body["risk"]["expected_start"] = (self.now+timedelta(minutes=18)).isoformat()
        self.assertEqual(len(self.run_plan()["tasks"]), 1)
        self.body["constraints"]["finish_by"] = (self.now+timedelta(minutes=5)).isoformat()
        self.assertIsNone(self.run_plan())

    def test_topics_and_equipment(self):
        self.body.update(mode="guidance", topic="water")
        self.assertTrue(self.run_plan()["tasks"][0]["required_resources"]["pump_available"])
        self.body["constraints"]["exclude_equipment"] = ["irrigation_line"]
        self.assertIsNone(self.run_plan())
        self.body["topic"] = "covers"
        self.stock["protective_cover_acres"] = 7
        self.assertEqual(len(self.run_plan()["tasks"]), 2)
        for topic in ["general", "timing", "priority", "equipment"]:
            self.body["topic"] = topic
            self.assertEqual(bool(self.run_plan()), topic != "equipment")

    def test_language(self):
        results = []
        for lang in ["en", "hi", "mr"]:
            self.body["language"] = lang
            task = self.run_plan()["tasks"][0]
            self.assertNotIn("?", task["action"])
            self.assertEqual(task["action"], task["references"][0]["action"])
            results.append(task)
        for field in ["reason", "action"]:
            self.assertEqual(len({t[field] for t in results}), 3)
        self.assertTrue(all(t["required_resources"] == results[0]["required_resources"] and
                            t["references"][0]["source"] == results[0]["references"][0]["source"]
                            for t in results))

    def test_revisions(self):
        original = self.run_plan()
        self.body.update(preview=True)
        self.assertEqual(self.run_plan(), original)
        first = original["tasks"][0]
        self.body["previous_tasks"] = [first]
        self.assertEqual(self.run_plan(), original)
        self.body["expired_task_ids"] = [first["task_id"]]
        self.assertNotEqual(first["task_id"], self.run_plan()["tasks"][0]["task_id"])
        self.body["expired_task_ids"] = []
        for status in ["FAILED", "COMPLETED", "REJECTED", "MISSED", "INFEASIBLE"]:
            first["status"] = status
            self.assertNotEqual(self.run_plan()["tasks"][0]["action"], first["action"])
        self.body["previous_tasks"] = []
        self.body["language"] = "mr"
        self.body["constraints"]["excluded_tasks"] = [dict(first, reason="failed")]
        self.assertNotIn("pump", self.run_plan()["tasks"][0]["references"][0]["equipment"])

    def test_weather_and_missing_evidence(self):
        for patch in [dict(stale=True), dict(current={}), dict(current={"temperature_c": -20}),
                      dict(hazards=["RAIN"]), dict(updated_at=(self.now-timedelta(hours=3)).isoformat()),
                      dict(hourly_forecast=[dict(time=self.body["risk"]["expected_start"], temperature_c=-20)])]:
            self.body = example(self.now)
            self.body["weather"].update(patch)
            self.assertIsNone(self.run_plan())
        self.body = example(self.now)
        self.body["location"]["district"] = "Sikar"
        self.assertIsNone(self.run_plan())
        self.body = example(self.now)
        for plot in self.body["plots"]:
            plot["growth_stage"] = None
        self.assertIsNone(self.run_plan())

    def test_hourly_and_scope(self):
        start = self.now + timedelta(hours=3)
        hours = [dict(time=(start+timedelta(hours=i)).isoformat(), temperature_c=1)
                 for i in range(5)]
        self.body["weather"]["hourly_forecast"] = hours
        self.assertTrue(self.run_plan())
        hours[2]["temperature_c"] = -20
        self.assertIsNone(self.run_plan())
        hours.pop(2)
        self.assertIsNone(self.run_plan())
        hours.insert(2, dict(time=(start+timedelta(hours=2)).isoformat(), temperature_c=1))
        self.body["weather"]["source"] = "historical replay"
        self.assertIsNone(plan(Snapshot.model_validate(self.body), self.rules, self.now))

    def test_missing_prerequisites_and_context(self):
        self.rules = [r.model_copy(update={"prerequisites": ["unverified"]}) for r in self.rules]
        self.assertIsNone(self.run_plan())
        self.rules = [r.model_copy(update={"min_age_days": 10, "soil_type": "Loam",
                                           "variety": "Fixture"}) for r in load(True)]
        self.assertIsNone(self.run_plan())
        self.body["plots"][0].update(soil_type="Loam", variety="Fixture",
                                     sowing_date=(self.now.date()-timedelta(days=11)).isoformat())
        self.assertEqual(len(self.run_plan()["tasks"]), 1)

    def test_manual_reference_grid(self):
        # Independent enumeration. Each row gives water, covers, INR and minutes.
        wheat = [(1600, 0, 40, 19), (0, 4, 60, 19), (0, 0, 100, 19)]
        tomato = [(1200, 0, 30, 15), (0, 3, 45, 15), (0, 0, 75, 15)]
        skip = (0, 0, 0, 0)
        for water in (0, 1200, 1600, 2800):
            for covers in (0, 3, 4, 7):
                for money in (29, 50, 95, 175):
                    self.stock.update(water_litres=water, protective_cover_acres=covers, budget_inr=money)
                    best = max((a != skip, b != skip, -(a[2]+b[2]))
                               for a in [skip, *wheat] for b in [skip, *tomato]
                               if a[0]+b[0] <= water and a[1]+b[1] <= covers and a[2]+b[2] <= money)
                    result = self.run_plan() or dict(tasks=[], estimated_cost_inr=0)
                    ids = {t["plot_id"] for t in result["tasks"]}
                    self.assertEqual(best, (*(p["plot_id"] in ids for p in self.body["plots"]),
                                             -result["estimated_cost_inr"]))

    def test_operational_separation(self):
        with TestClient(create_app(KEY)) as c:
            self.assertEqual(c.post(PATH, json=self.body, headers=headers(self.body, PATH, KEY)).json(),
                             {"success": True, "data": None, "error": None})

    def test_auth(self):
        now = int(self.now.timestamp())
        with TestClient(create_app(KEY, simulation=True)) as c:
            for change in [dict(aud="central"), dict(iss="other"), dict(sub="other"),
                           dict(method="GET"), dict(path="/wrong"), dict(exp=now+600),
                           dict(iat=now-90, exp=now-30), dict(iat=now+60, exp=now+120)]:
                h = headers(self.body, PATH, KEY, **change)
                self.assertEqual(c.post(PATH, json=self.body, headers=h).status_code, 401)
            for h in [{}, headers(self.body, PATH, secrets.token_urlsafe(32))]:
                self.assertEqual(c.post(PATH, json=self.body, headers=h).status_code, 401)
            h = headers(self.body, PATH, KEY, farm_id=self.body["plots"][0]["plot_id"])
            self.assertEqual(c.post(PATH, json=self.body, headers=h).status_code, 403)

    def test_retry(self):
        with TestClient(create_app(KEY, simulation=True)) as c:
            h = headers(self.body, PATH, KEY)
            result = c.post(PATH, json=self.body, headers=h)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), c.post(PATH, json=self.body, headers=h).json())
            self.stock["workers"] = 0
            self.assertEqual(c.post(PATH, json=self.body, headers=h).status_code, 409)
            self.stock["workers"] = -1
            self.assertEqual(c.post(PATH, json=self.body, headers=h).status_code, 422)


@unittest.skipUnless(ZIP.is_file() or WORKER,
                     "Supply the team ZIP or merge agent/ to run worker tests")
class Worker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not WORKER:
            tmp = tempfile.TemporaryDirectory(dir=ROOT)
            cls.addClassCleanup(tmp.cleanup)
            with zipfile.ZipFile(ZIP) as archive:
                for name in archive.namelist():
                    if name.startswith("agent/") and name.endswith((".py", ".sql")):
                        archive.extract(name, tmp.name)
            sys.path.insert(0, tmp.name)
            cls.addClassCleanup(sys.path.remove, tmp.name)

    def test_selection(self):
        from agent.planning import select
        now = datetime.now(timezone.utc)
        for name in ["combined-request.json", "member3-request.json"]:
            body = json.loads((SHARED / "mock_data" / name).read_text(encoding="utf8"))
            fresh = example(now)
            body["weather"] = fresh["weather"]
            for k in ["expected_start", "expected_end"]:
                body["risk"][k] = fresh["risk"][k]
            body["constraints"].update(fresh["constraints"])
            for old in body["previous_tasks"]:
                old["deadline"] = fresh["constraints"]["finish_by"]
            result = plan(Snapshot.model_validate(body), load(True), now, True)
            self.assertTrue(select(result, body)["tasks"])

    def test_confirmation(self):
        from agent.demo import Fixture
        from agent.tools import Service
        with TestClient(create_app(KEY, simulation=True)) as c:
            f = Fixture()
            self.addCleanup(f.db.db.close)
            f.agent.advisor = Service("https://advisor.test", KEY, "advisor", client=c)
            event = f.event()
            f.agent.process(event)
            before = copy.deepcopy(f.data["plan"])
            self.assertTrue(before["tasks"][0]["required_resources"]["pump_available"])
            f.agent.process(event)
            self.assertEqual(before, f.data["plan"])
            prompt = f.chat("मेरा पानी का पंप खराब हो गया है")
            self.assertTrue(f.data["resources"]["resources"]["pump_available"])
            f.chat(prompt=prompt)
            after = f.data["plan"]
            self.assertEqual(after["resource_version"], 6)
            self.assertNotIn("pump_available", after["tasks"][0]["required_resources"])
            self.assertNotEqual(before["tasks"][0]["task_id"], after["tasks"][0]["task_id"])
            self.assertTrue(f.chat("why 1"))
            self.assertEqual(after, f.data["plan"])
