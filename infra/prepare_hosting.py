"""Offline estimate and release bundle. Never reads AWS credentials or calls AWS."""
from pathlib import Path
import argparse
import json
import zipfile

ROOT = Path(__file__).resolve().parents[1]
STACKS = ["release", "foundation", "advisor-storage", "worker", "central", "advisor", "web"]
WEB = ["index.html", "manifest.webmanifest", "app.js", "sw.js", "style.css", "192.png", "512.png"]


def estimate(hours, workers, allowance):
    # us-east-1 Linux x86, central and advisor each 0.5 vCPU + 1 GB.
    cpu = 1 + workers * .25
    costs = {
        "Fargate": hours * 3600 * cpu * (.000011244 + 2 * .000001235),
        "Two load balancers": hours * 2 * .0225,
        "NAT gateway": hours * .045,
        "Three public IPv4 addresses": hours * 3 * .005,
        "PostgreSQL compute": hours * .016,
        "20 GB database storage estimate": hours / 730 * 2.30,
        "Usage and ancillary allowance": allowance,
    }
    costs["Planning total USD"] = sum(costs.values())
    return {k: round(v, 2) for k, v in costs.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=int, default=730)
    parser.add_argument("--workers", type=int, choices=range(1, 11), default=2)
    parser.add_argument("--allowance", type=float, default=20)
    args = parser.parse_args()
    if args.hours < 1 or not 0 <= args.allowance < float("inf"):
        parser.error("Use positive hours and a finite nonnegative allowance.")
    costs = estimate(args.hours, args.workers, args.allowance)
    print(json.dumps(costs, indent=2))
    print("Estimate only. No free tier or credits assumed. NOT a spending limit.")
    files = {f"web/{n}": ROOT / "frontend/app" / n for n in WEB}
    for n in ["farm.bundle.js", "farm.webp"]:
        files["web/" + n] = ROOT / "frontend/design" / n
    for n in STACKS:
        files[f"infra/{n}.yaml"] = ROOT / "infra" / (n + ".yaml")
    for n in ["HOSTING.md", "ADVISOR.md", "README.md", "prepare_hosting.py", "publish_web.py", "check_release.py"]:
        files["infra/" + n] = ROOT / "infra" / n
    for path in files.values():
        if not path.is_file():
            raise SystemExit(f"Missing {path.name}. Build the PWA before packaging.")
    with zipfile.ZipFile(ROOT / "FarmSaathi-AWS-review.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, path in files.items():
            z.write(path, name)
        z.writestr("estimate.json", json.dumps({"inputs":vars(args), "usd":costs}, indent=2))


if __name__ == "__main__":
    main()
