"""Run the isolated Windows Phase 3 checks. Never download models or use a cloud fallback."""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from time import monotonic

from verify_phase1 import ADVISOR, CENTRAL, ROOT, fingerprint


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--all", action="store_true", help="Include the Phase 1 and 2 regression suites"
    )
    parser.add_argument(
        "--component-only", action="store_true", help="Skip real models. Cannot pass Gate 3."
    )
    args = parser.parse_args()
    out = ROOT / ".phase3-runs"
    out.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(map(str, [ROOT, ADVISOR])),
        TMP=str(out),
        TEMP=str(out),
        HF_HUB_OFFLINE="1",
        AWS_EC2_METADATA_DISABLED="true",
    )
    for key in (
        "SSLKEYLOGFILE",
        "ADVISOR_DATABASE_URL",
        "ADVISOR_RETRIEVAL",
        "TEST_DATABASE_URL",
        "PYTHONOPTIMIZE",
        "ADVISOR_SIGNING_KEY",
        "DATABASE_URL",
    ):
        env.pop(key, None)
    start = datetime.now(timezone.utc)
    path = out / (start.strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    folder = path.with_suffix("")
    folder.mkdir()
    for key in list(env):
        if key.startswith("AWS_") and key != "AWS_EC2_METADATA_DISABLED":
            del env[key]
    record = dict(
        utc=start.isoformat(),
        environment="SIMULATION",
        scenario_ist="2026-12-18 18:00",
        version=sys.version.split()[0],
        schema=["006", "phase1-001", "rag_eval", "pilot-1"],
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        fixtures=fingerprint(
            [
                *CENTRAL.joinpath("fixtures").glob("*.json"),
                *ADVISOR.joinpath("shared/mock_data").glob("*.json"),
            ]
        ),
        source=fingerprint(
            p
            for folder in (CENTRAL, ADVISOR / "intelligence", ROOT / "agent")
            for p in folder.rglob("*")
            if p.suffix in (".py", ".sql") and ".local" not in p.parts
        ),
        checks=[],
        complete=False,
        real_models=not args.component_only,
    )
    checks = [("component", ["-m", "pytest", "test_phase3.py", "-q", "--tb=short"])]
    if not args.component_only:
        checks.append(
            (
                "real local models",
                [
                    "real_phase3.py",
                    str(folder),
                    "hi",
                    "en",
                    "mr",
                    "initial",
                    "complete",
                    "replace_failed",
                    "lifecycle",
                    "closure",
                    "removal",
                ],
            )
        )
    if args.all:
        checks.append(("regression", [str(ROOT / "verify_phase2.py"), "--all"]))
    for label, command in checks:
        print("Running", label, flush=True)
        before = monotonic()
        row = dict(name=label, expected_exit=0, exit=None)
        record["checks"].append(row)
        path.write_text(json.dumps(record, indent=2), encoding="utf8")
        status = subprocess.run([sys.executable, "-X", "utf8", *command], cwd=CENTRAL, env=env)
        row.update(exit=status.returncode, seconds=round(monotonic() - before, 2))
        path.write_text(json.dumps(record, indent=2), encoding="utf8")
    record["complete"] = not any(r["exit"] for r in record["checks"])
    record["local_gate"] = (
        record["complete"] and record["real_models"] and len(list(folder.glob("*.json"))) == 9
    )
    path.write_text(json.dumps(record, indent=2), encoding="utf8")
    print("Report", path)
    if not record["complete"] or (not args.component_only and not record["local_gate"]):
        return 1
    print(
        "PASS component only"
        if args.component_only
        else "PASS Phase 3 local RAG on fictional evidence only"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
