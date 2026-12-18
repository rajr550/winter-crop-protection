"""Rebuild static schemas and synthetic responses with a frozen clock."""
from datetime import datetime
import json

from .ingestion.catalogue import SHARED, load
from .optimization.planner import plan
from .smoke import example
from .validation.models import Snapshot, Rule


def write(path, obj):
    (SHARED / path).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf8")


def main():
    write("schemas/advisor-request.schema.json", Snapshot.model_json_schema())
    write("schemas/advisor-rule.schema.json", Rule.model_json_schema())
    clock = datetime.fromisoformat("2026-12-18T11:40:53.712062+00:00")
    rules = load(True)
    results = {}
    for case in ["combined", "guidance", "scarce", "pump_failure", "cheaper", "stale",
                 "expired", "completed", "equipment", "earlier_onset", "preview", "hi", "mr"]:
        body = example(clock)
        stock = body["resources"]["resources"]
        if case == "guidance":
            body.update(mode="guidance", topic="water")
        elif case == "scarce":
            stock["workers"] = 1
        elif case == "pump_failure":
            stock.update(pump_available=False, water_litres=1000)
        elif case == "cheaper":
            body["constraints"]["cost_below_inr"] = 115
        elif case == "stale":
            body["weather"]["stale"] = True
        elif case in ("expired", "completed"):
            task = results["combined"]["data"]["tasks"][0].copy()
            if case == "expired":
                task["deadline"] = clock.isoformat()
                body["expired_task_ids"] = [task["task_id"]]
            else:
                task["status"] = "COMPLETED"
            body["previous_tasks"] = [task]
        elif case == "equipment":
            body["constraints"]["exclude_equipment"] = ["irrigation_line"]
        elif case == "earlier_onset":
            body["risk"]["expected_start"] = "2026-12-18T11:58:00+00:00"
        elif case == "preview":
            body["preview"] = True
        elif case in ("hi", "mr"):
            body["language"] = case
        result = plan(Snapshot.model_validate(body), rules, clock, simulation=True)
        results[case] = dict(success=True, data=result, error=None)
    write("mock_data/simulation-results.json", results)


if __name__ == "__main__":
    main()
