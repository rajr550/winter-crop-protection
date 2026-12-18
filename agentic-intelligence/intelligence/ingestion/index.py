"""Index reviewer-pinned UTF-8 excerpts from versioned S3. Never run on API startup."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import os

from .catalogue import load
from ..retrieval.store import TITAN, UPSERT, aws_client, connect, digest, embed


def index(rules, bucket, s3, runtime, dsn, today):
    hashes = sorted({h for r in rules if r.decision == "approved" and r.reviewed_on <= today <= r.valid_until
                     for h in r.evidence_sha256})
    rows = []
    for h in hashes:
        obj = s3.get_object(Bucket=bucket, Key=f"reviewed/{h}.txt")
        with closing(obj["Body"]) as stream:
            raw = stream.read(9601)
        text = raw.decode("utf-8")
        if (not text.strip() or len(text) > 2400 or digest(text) != h
                or obj.get("VersionId") in (None, "", "null")):
            raise ValueError("invalid S3 excerpt, checksum or version")
        rows.append((h, text, obj["VersionId"], TITAN, embed(runtime, text)))
    if rows:
        with closing(connect(dsn, readonly=False)) as db, db, db.cursor() as cursor:
            cursor.executemany(UPSERT, rows)
    return len(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Read S3, invoke Titan and write PostgreSQL")
    args = parser.parse_args()
    rules = load()
    today = datetime.now(timezone.utc).date()
    hashes = {h for r in rules if r.reviewed_on <= today <= r.valid_until for h in r.evidence_sha256}
    print("Current approved excerpts:", len(hashes))
    if not hashes or not args.apply:
        return
    region = os.environ["AWS_DEFAULT_REGION"]
    print("Indexed:", index(rules, os.environ["ADVISOR_BUCKET"], aws_client("s3", region),
                            aws_client("bedrock-runtime", region), os.environ["ADVISOR_INDEX_DSN"], today))


if __name__ == "__main__":
    main()
