"""One offline launch for the demonstration or complete Phase 4 evidence matrix."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from audit_phase3 import audit
from verify_phase1 import ADVISOR, CENTRAL, ROOT, fingerprint

LABELS = ("cold1", "cold2", "restart")


def read(path):
    return path.read_text(encoding="utf-8-sig")


def check_demo(folder):
    doc = json.loads(read(folder / "journey.json"))
    assert doc["simulation"] and doc["warning_before_inference"] and all(doc["consumers"])
    assert doc["generation_count"] > 0 and not doc["pending_after_drain"]
    assert doc["restored"]["ledger_before"] == doc["restored"]["ledger_after"] == 1
    assert (
        doc["pump_after"]["water_litres"] == 8000 and doc["pump_after"]["pump_available"] is False
    )
    assert [r[1] for r in doc["timeline"]] == [
        "HIGH",
        "HIGH",
        "HIGH",
        "CRITICAL",
        "UNKNOWN",
        "LOW",
        "HIGH",
    ]
    assert doc["demo"][3]["change"] == {"pump_available": False}
    assert doc["demo"][4]["plan_version"] == 4
    pubs = doc["publications"]
    assert sorted(r["version"] for r in pubs) == [1, 1, 2, 3, 4, 5, 6]
    assert len({r["event"] for r in pubs}) == len({r["decision"] for r in pubs}) == len(pubs)
    citations = 0
    for row in pubs:
        assert row["tasks"] and row["release"] == doc["release"]
        for t in row["tasks"]:
            assert hashlib.sha256(t["passage"].encode()).hexdigest() == t["ref"]["passage"]
            assert t["ref"]["decision_id"] == row["decision"]
            if row["resources"] >= 6:
                assert not t["resources"].get("pump_available")
            citations += 1
    paths = json.loads(read(folder / "openapi.json"))["paths"]
    assert {"post", "delete"} <= set(paths["/api/v1/farms/{farm_id}/monitoring-consent"])
    return dict(
        cited_tasks=citations,
        inbox=doc["inbox_seconds"],
        first_reply=doc["first_response_seconds"],
        generations=doc["generation_count"],
        consumers=doc["consumers"],
        flags=doc["budget_flags"],
        journey_sha256=hashlib.sha256((folder / "journey.json").read_bytes()).hexdigest(),
    )


def check_regression(log):
    # Validate nested evidence, not just the outer process status.
    outputs = [Path(name.strip()) for name in re.findall(r"^(?:Evidence|Report) (.+)$", log, re.M)]
    assert len(outputs) == 3 and all(path.is_relative_to(ROOT) for path in outputs)
    first, second, third = [json.loads(read(p)) for p in outputs]
    assert all(row["exit"] == 0 for stage in (first, second, third) for row in stage["checks"])
    assert third["local_gate"] and second["complete"] and len(second["checks"]) == 3
    counts = [item for row in first["checks"] for item in row["counts"]]
    assert counts == ["4 passed", "Ran 107 tests", "38 passed"], counts
    assert re.findall(r"(\d+) passed", log)[:2] == ["15", "8"]
    assert not re.search(r"\d+ skipped|skipped=\d+", log)
    return dict(
        reports=[p.name for p in outputs],
        earlier_tests=172,
        skipped=0,
        phase3_citations=audit(outputs[-1].with_suffix("")),
    )


def collect(base):
    runs = {}
    for label in LABELS:
        faults = read(base / f"{label}-faults.log")
        assert "8 passed" in faults and "skipped" not in faults and "failed" not in faults
        runs[label] = dict(
            faults=8,
            **check_demo(base / label),
            **check_regression(read(base / f"{label}-regression.log")),
        )
    assert len({r["journey_sha256"] for r in runs.values()}) == 3
    assert len({r["reports"][-1] for r in runs.values()}) == 3
    return runs


def run(base, label, kind, args):
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("AWS_") or k in (
            "SSLKEYLOGFILE",
            "PYTHONOPTIMIZE",
            "DATABASE_URL",
            "ADVISOR_DATABASE_URL",
            "TEST_DATABASE_URL",
            "ADVISOR_RETRIEVAL",
            "ADVISOR_SIGNING_KEY",
        ):
            del env[k]
    env.update(
        PYTHONPATH=os.pathsep.join(map(str, [ROOT, ADVISOR])),
        HF_HUB_OFFLINE="1",
        AWS_EC2_METADATA_DISABLED="true",
        TEMP=str(base),
        TMP=str(base),
    )
    print(label, kind, flush=True)
    before = monotonic()
    result = subprocess.run(
        [sys.executable, "-X", "utf8", *args],
        cwd=CENTRAL,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf8",
        errors="replace",
        timeout=2400,
    )
    # Persist only the status lines and report locations. Never log bearer tokens or tickets.
    lines = [
        line
        for line in result.stdout.splitlines()
        if re.match(
            r"^(Evidence |Report |PASS |FAILED |ERROR |[0-9]+ (?:passed|failed|skipped))", line
        )
    ]
    (base / f"{label}-{kind}.log").write_text("\n".join(lines), encoding="utf8")
    print(label, kind, result.returncode, round(monotonic() - before, 2), "seconds", flush=True)
    if result.returncode:
        raise RuntimeError(f"{label} {kind} failed, inspect {base}")


def main():
    if not __debug__:
        raise SystemExit("Enable assertions for acceptance")
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--all",
        action="store_true",
        help="Two clean runs plus a third with restore, each including all regressions",
    )
    args = parser.parse_args()
    base = ROOT / ".phase4-runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    base.mkdir(parents=True)
    print("Local evidence", base, flush=True)
    path = base / "summary.json"
    result = dict(
        complete=False,
        full=args.all,
        source=fingerprint(
            p
            for folder in (CENTRAL, ADVISOR / "intelligence", ROOT / "agent")
            for p in folder.rglob("*")
            if p.suffix in (".sql", ".py") and ".local" not in p.parts
        ),
        runs={},
    )
    path.write_text(json.dumps(result, indent=2))
    for label in LABELS if args.all else ("demo",):
        folder = base / label
        folder.mkdir()
        run(base, label, "demo", ["phase4.py", str(folder)])
        result["runs"][label] = check_demo(folder)
        if args.all:
            run(
                base,
                label,
                "faults",
                ["-m", "pytest", "test_phase4.py", "-q", "--disable-warnings", "-rs"],
            )
            run(base, label, "regression", [str(ROOT / "verify_phase3.py"), "--all"])
        path.write_text(json.dumps(result, indent=2))
    if args.all:
        result["runs"] = collect(base)
    result["complete"] = True
    path.write_text(json.dumps(result, indent=2))
    print("PASS", "local matrix" if args.all else "local demonstration", path)


if __name__ == "__main__":
    main()
