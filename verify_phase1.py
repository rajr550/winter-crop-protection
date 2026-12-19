"""Repeat the laptop acceptance run and keep a redacted, append-only run summary."""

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

ROOT = Path(__file__).resolve().parent
CENTRAL = ROOT / "central system"
ADVISOR = ROOT / "agentic-intelligence"
OUTPUT = ROOT / ".phase1-runs"


def fingerprint(paths):
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Also run both component suites")
    parser.add_argument(
        "--tcp", action="store_true", help="Also require the real TCP advisor probe"
    )
    args = parser.parse_args()
    OUTPUT.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        TMP=str(OUTPUT),
        TEMP=str(OUTPUT),
        PG_BIN=str(Path(sys.prefix) / "Lib/site-packages/pgserver/pginstall/bin"),
    )
    # Never inherit a teammate's database or record TLS secrets in a shared file.
    for name in ("TEST_DATABASE_URL", "DATABASE_URL", "SSLKEYLOGFILE", "PYTHONPATH"):
        env.pop(name, None)
    env["PYTHONPATH"] = os.pathsep.join(map(str, [ROOT, ADVISOR]))
    start = datetime.now(timezone.utc)
    output = OUTPUT / (start.strftime("%Y%m%dT%H%M%S%fZ") + ".json")
    report = {
        "utc": start.isoformat(),
        "run": "joint offline",
        "python": sys.version.split()[0],
        "revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "scenario_ist": ["2026-12-18 23:59", "2026-12-19 00:01", "route exercise 18:00"],
        "migrations": ["006", "agent/schema.sql", "phase1-001"],
        "model": None,
        "fixtures_sha256": fingerprint(
            [
                *CENTRAL.joinpath("fixtures").glob("*.json"),
                *ADVISOR.joinpath("shared/mock_data").glob("*.json"),
            ]
        ),
        "code_sha256": fingerprint(
            p
            for folder in [CENTRAL, ROOT / "agent", ADVISOR / "intelligence"]
            for p in folder.rglob("*")
            if p.suffix in (".py", ".sql") and ".local" not in p.parts
        ),
        "catalogue": "simulation only",
        "checks": [],
    }
    checks = [("joint", CENTRAL, ["-m", "pytest", "test_integration.py", "-q", "--tb=short"])]
    if args.all:
        checks.extend(
            [
                ("agent", ROOT, ["tests/run_postgres.py"]),
                ("central", CENTRAL, ["-m", "pytest", "tests", "-q", "--tb=short"]),
            ]
        )
    if args.tcp:
        checks.append(("advisor TCP", ROOT, ["-m", "intelligence.local_https", "--check"]))
    for label, folder, command in checks:
        print("Running", label, flush=True)
        before = monotonic()
        try:
            run = subprocess.run(
                [sys.executable, "-X", "utf8", *command],
                cwd=folder,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=240,
                text=True,
                encoding="utf8",
                errors="replace",
            )
            transcript, status = run.stdout, run.returncode
        except subprocess.TimeoutExpired:
            transcript, status = "Timeout", 124
        # Only test names and counts go to disk. Never persist whole tracebacks.
        row = dict(
            name=label,
            seconds=round(monotonic() - before, 2),
            expected_exit=0,
            exit=status,
            counts=re.findall(r"Ran \d+ tests|\d+ passed|\d+ skipped|skipped=\d+", transcript),
            failed=re.findall(r"^(?:FAILED |FAIL: |ERROR: )([\w.:/]+)", transcript, re.M),
        )
        if "CERTIFICATE_VERIFY_FAILED" in transcript:
            row["failure"] = "CERTIFICATE_VERIFY_FAILED"
        report["checks"].append(row)
        output.write_text(json.dumps(report, indent=2), encoding="utf8")
        print(row, flush=True)
        if status:
            print(transcript[-2500:])
    print("Evidence", output)
    if any(row["exit"] for row in report["checks"]):
        return 1
    print("PASS", "including TCP" if args.tcp else "offline only (TCP untested in this run)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
