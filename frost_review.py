"""Windows offline evidence review. Uses only the local Phase 4 database helper."""
# ruff: noqa: E402

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / d) for d in ("agentic-intelligence", "central system")]
from intelligence.ingestion.frost import RELEASE, ROWS, audit, index
from intelligence.retrieval.frost import Scenario, review
from intelligence.retrieval.local_models import LocalEncoder
from services.central.database import local_db

RUN = ROOT / ".phase2-runs"
CHECKED = "79c5ebc7b2115eb180c0f4b707b206ea3ecf8dfda8d1b7bb8598bd362a41253c"


@contextmanager
def opened(folder, rebuild=False):
    if RELEASE != CHECKED:
        raise ValueError("Changed catalogue. Repeat documentary checks before updating CHECKED.")
    encoder = LocalEncoder(ROOT / ".phase2-models")
    with local_db(folder) as url, psycopg.connect(url.replace("+psycopg", "")) as db:
        if rebuild:
            index(db, encoder)
            db.commit()
        db.read_only = True
        yield db, encoder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", action="store_true", help="Check local archived originals")
    parser.add_argument("--index", action="store_true", help="Build or refresh the local index")
    parser.add_argument("--case", type=Path, help="UTF-8 JSON scenario or scenario list")
    args = parser.parse_args()
    if args.audit:
        audit(RUN / "sources")
    if args.index or args.case:
        with opened(RUN / "frost-db", args.index) as (db, encoder):
            if args.index:
                print(f"Indexed {len(ROWS)} passages under {RELEASE}", file=sys.stderr)
            if args.case:
                data = json.loads(args.case.read_text("utf-8-sig"))
                cases = data if isinstance(data, list) else [data]
                print(
                    json.dumps(
                        [review(db, encoder, Scenario.model_validate(s)) for s in cases],
                        ensure_ascii=False,
                        indent=2,
                    )
                )
    elif not args.audit:
        parser.print_help()


if __name__ == "__main__":
    main()
