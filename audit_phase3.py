"""Cross-check saved simulation reports offline without starting the services."""

import json
import sys
from hashlib import sha256
from pathlib import Path


def audit(folder):
    reports = {p.stem: json.loads(p.read_text(encoding="utf8")) for p in folder.glob("*.json")}
    assert set(reports) == {
        "hi",
        "en",
        "mr",
        "initial",
        "complete",
        "replace_failed",
        "lifecycle",
        "closure",
        "removal",
    }
    count = 0
    for name, report in reports.items():
        assert report["environment"] == "SIMULATION" and report["scenario"] == name
        entries = report["publications"]
        assert len({row["decision"] for row in entries}) == len(entries)
        assert len({row["event"] for row in entries}) == len(entries)
        for row in entries:
            for task in row["tasks"]:
                ref = task["ref"]
                assert ref["decision_id"] == row["decision"] and ref["release"] == row["release"]
                assert sha256(task["passage"].encode()).hexdigest() == ref["passage"]
                count += 1

    for language in ("hi", "en", "mr"):
        case = reports[language]
        entries = case["publications"]
        assert [(row["version"], row["resources"]) for row in entries] == [
            (1, 3),
            (2, 4),
            (3, 5),
            (4, 6),
        ]
        tasks = [row["tasks"][0] for row in entries]
        assert len({task["plot"] for task in tasks}) == 1
        assert (
            len({task["task"] for task in tasks[:3]}) == 1 and tasks[2]["task"] != tasks[3]["task"]
        )
        assert [t["ref"]["rule"] for t in tasks] == ["tomato_pump"] * 3 + ["tomato_manual"]
        # Check rendered numerals and source labels separately from the typed references.
        for index, price, label in [(0, 30, "pump"), (-1, 75, "manual")]:
            message = case["messages"][index]
            assert all(
                text in message
                for text in (
                    "#" + tasks[index]["plot"][-6:],
                    "02:00 IST",
                    "₹" + str(price),
                    "SIMULATION ONLY / Tomato / " + label,
                )
            ), language
        assert "1200" in case["messages"][0] and "0.6" in case["messages"][0]
        stock = case["result"]["resources"]["resources"]
        assert stock["pump_available"] is False and stock["water_litres"] == 8000
        assert case["result"]["consumption"] == 0 and case["result"]["clients"] == 2

    # R09 links two independent runs via the exact revoked passage, not a random ID.
    revoked = reports["removal"]
    published = reports["initial"]["publications"][0]["tasks"][0]["ref"]["passage"]
    assert revoked["result"]["outcome"] == published and revoked["statuses"] == [409]
    assert not revoked["publications"] and not revoked["result"]["active"]
    assert reports["complete"]["result"]["consumption"] == 1
    assert reports["replace_failed"]["result"]["consumption"] == 0
    assert reports["lifecycle"]["result"]["outcome"] == [
        ["CRITICAL", "OPEN"],
        ["UNKNOWN", "OPEN"],
        ["LOW", "CLOSED"],
    ]
    assert (
        reports["closure"]["statuses"] == [200, 409] and reports["closure"]["result"]["active"] == 0
    )
    return count


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    directory = Path(sys.argv[1])
    print("PASS offline audit of", audit(directory), "cited tasks in nine scenarios")
