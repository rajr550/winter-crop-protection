"""Local source register, snapshot audit and isolated pgvector ingestion."""

import hashlib
import html
import json
import re
import sys
from pathlib import Path

from ..retrieval.releases import canonical, vector
from ..retrieval.store import digest

BASE = Path(__file__).resolve().parents[1] / "knowledge_base"
SOURCES = json.loads((BASE / "frost_sources.json").read_text("utf8"))
ROWS = json.loads((BASE / "frost_records.json").read_text("utf8"))
RELEASE = digest(canonical([SOURCES, ROWS]))


def audit(folder):
    """Verify archived primary documents. No network access or automatic approvals."""
    from pypdf import PdfReader

    for name, src in SOURCES.items():
        if name == "imd":
            print("imd: historical web copy only, no local original", file=sys.stderr)
            continue
        fragment = src["url"].partition("#")[2]
        file = folder / (name + (".pdf" if fragment else ".html"))
        data = file.read_bytes()
        if hashlib.sha256(data).hexdigest().upper() != src["sha256"]:
            raise ValueError(f"Changed source {name}. Review before replacing.")
        if fragment:
            page = int(fragment.removeprefix("page="))
            content = PdfReader(file).pages[page - 1].extract_text()
        else:
            content = html.unescape(re.sub("<[^>]+>", " ", data.decode("utf8", "replace")))
        text = " ".join(content.split())
        for anchor in src["anchors"]:
            if anchor not in text:
                raise ValueError(f"{name}: missing {anchor}")
        print(name, "digest and text anchors match", file=sys.stderr)


def passage(row):
    return " ".join(
        [
            row["crop"],
            *row["stages"],
            row.get("cultivar", ""),
            row["claim"],
            row["timing"],
            *row["resources"],
            row["caution"],
            canonical(row.get("temperature", row.get("design", ""))),
        ]
    )


def index(db, encoder):
    db.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    db.execute("""CREATE TABLE IF NOT EXISTS frost_review (
        release text, model text, id text, crop text NOT NULL, stages text[] NOT NULL,
        evidence jsonb NOT NULL, embedding public.vector(384) NOT NULL,
        PRIMARY KEY (release,model,id))""")
    if len({r["id"] for r in ROWS}) != len(ROWS):
        raise ValueError("Duplicate evidence ID")
    for row in ROWS:
        if (
            row["phase"] not in {"reference", "historical", "before", "after", "seasonal"}
            or row["source"] not in SOURCES
            or (row["source"] == "imd" and row["phase"] != "historical")
        ):
            raise ValueError("Invalid source or phase")
        db.execute(
            """INSERT INTO frost_review VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::vector)
                    ON CONFLICT (release,model,id) DO UPDATE SET
                    evidence=excluded.evidence, embedding=excluded.embedding,
                    crop=excluded.crop, stages=excluded.stages""",
            (
                RELEASE,
                encoder.embedding,
                row["id"],
                row["crop"],
                row["stages"],
                canonical(row),
                vector(encoder.embed(passage(row)), encoder.dimensions),
            ),
        )
