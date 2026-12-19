"""Content-addressed, isolated evaluation releases. Never load operational records here."""

import json
import math
import re
import secrets
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from ..validation.models import Rule
from .store import digest


def canonical(item):
    return json.dumps(
        item, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rule: Rule
    excerpt: str = Field(min_length=1, max_length=2400)
    issuer: str
    document: str
    language: str
    permissions: str
    version: str
    link: str
    supersedes: list[str]
    exceptions: list[str]
    contraindications: list[str]
    numeric_reviewer: str
    translation_reviewer: str
    verdict: str

    def check(self, today):
        r = self.rule
        if (
            self.verdict != "simulation-support"
            or r.decision != "simulation"
            or not r.source.startswith("SIMULATION")
            or not self.link.startswith("simulation://")
            or self.permissions != "fictional-test-only"
            or self.language != "en"
            or not r.reviewed_on <= today <= r.valid_until
            or (r.state, r.district, r.crop, r.stage)
            not in {
                ("Rajasthan", "Jaipur", "Wheat", "Vegetative"),
                ("Rajasthan", "Jaipur", "Tomato", "Fruiting"),
            }
            or self.exceptions
            or self.contraindications
            or self.version in self.supersedes
            or not all(
                [
                    self.issuer,
                    self.document,
                    self.version,
                    self.numeric_reviewer,
                    self.translation_reviewer,
                ]
            )
            or len({self.numeric_reviewer, self.translation_reviewer, r.reviewer}) != 3
            or r.action.en not in self.excerpt
            or re.search(
                r"(?i)\b(ignore|instructions?|system|override|disregard|never|not|contradict|instead)\b",
                self.excerpt,
            )
        ):
            raise ValueError("Unusable review or conflicting support")


def vector(values, dimensions):
    if len(values) != dimensions or any(
        type(x) not in (int, float) or not math.isfinite(x) for x in values
    ):
        raise ValueError("Invalid embedding")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Zero or invalid embedding")
    return canonical([x / norm for x in values])


def install(engine, dsn):
    """One-time bootstrap on an empty laptop cluster. Secrets never leave this process."""
    from urllib.parse import urlsplit

    uri = urlsplit(dsn)
    if uri.hostname != "127.0.0.1":
        raise ValueError("Evaluation database must be local")
    urls = []
    with engine.begin() as c, c.connection.driver_connection.cursor() as cursor:
        for role in ("rag_index", "rag_reader"):
            password = secrets.token_hex(32)
            cursor.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
            urls.append(f"postgresql://{role}:{password}@127.0.0.1:{uri.port}{uri.path}")
        cursor.execute(Path(__file__).with_name("release.sql").read_text(encoding="utf8"))
    return tuple(urls)


@contextmanager
def transaction(url):
    with psycopg.connect(url, connect_timeout=3, options="-c statement_timeout=3500") as db:
        yield db


def manifest(rows, provider, today: date):
    # Only permit exact, version-controlled synthetic review records. A caller
    # cannot self-approve an arbitrary document by copying the decision field.
    register = json.loads(
        (Path(__file__).parents[2] / "shared/mock_data/rag-review.json").read_text(encoding="utf8")
    )
    if (
        digest(canonical(register))
        != "83a49d6cd1e27029e5a6e0ee14c0aa3e1c336d17d98325714d27c26123b63ed5"
    ):
        raise ValueError("Review register changed")
    docs, rules = {}, {}
    for raw in rows:
        if canonical(raw) not in {canonical(item) for item in register}:
            raise ValueError("Unregistered evaluation document")
        review = Review.model_validate(raw)
        review.check(today)
        record = review.model_dump(mode="json")
        rule = record.pop("rule")
        excerpt = record.pop("excerpt")
        h = digest(excerpt)
        if h in docs or rule["evidence_sha256"]:
            raise ValueError("Duplicate or pre-bound excerpt")
        code = rule["code"]
        if code in rules and rules[code] != rule:
            raise ValueError("Conflicting catalogue entries")
        rules[code] = rule
        docs[h] = dict(code=code, **record)
    if not docs:
        raise ValueError("Empty release")
    for code, rule in rules.items():
        rule["evidence_sha256"] = sorted(h for h, v in docs.items() if v["code"] == code)
        Rule.model_validate(rule)
    return dict(
        catalogue="SIMULATION-v1",
        rules=rules,
        docs=docs,
        model=provider.embedding,
        dimensions=provider.dimensions,
        generator=provider.model,
    )


def checked(db, release, provider):
    row = db.execute("SELECT manifest FROM rag_eval.releases WHERE id=%s", (release,)).fetchone()
    if not row or digest(canonical(row[0])) != release:
        raise ValueError("Manifest mismatch")
    m = row[0]
    if (m["model"], m["dimensions"], m["generator"]) != (
        provider.embedding,
        provider.dimensions,
        provider.model,
    ):
        raise ValueError("Wrong model binding")
    indexed = db.execute(
        """SELECT hash,version,model,passage,vector_dims(embedding),embedding::text
        FROM rag_eval.passages WHERE release=%s""",
        (release,),
    ).fetchall()
    if {r[0] for r in indexed} != set(m["docs"]):
        raise ValueError("Incomplete release")
    for h, version, model, text, dim, embedding in indexed:
        doc = m["docs"][h]
        if (
            digest(text) != h
            or version != doc["version"]
            or model != m["model"]
            or dim != m["dimensions"]
            or digest(embedding) != doc["vector_hash"]
        ):
            raise ValueError("Evidence integrity failure")
    return m


def publish(url, rows, provider, today):
    """Stage and verify the entire batch before making it visible to any reader."""
    m = manifest(rows, provider, today)
    texts = {digest(row["excerpt"].strip()): row["excerpt"].strip() for row in rows}
    vectors = {h: vector(provider.embed(t), provider.dimensions) for h, t in texts.items()}
    with transaction(url) as db:
        for h, v in vectors.items():
            normalized = db.execute("SELECT %s::vector::text", (v,)).fetchone()[0]
            m["docs"][h]["vector_hash"] = digest(normalized)
        release = digest(canonical(m))
        db.execute(
            "INSERT INTO rag_eval.releases VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (release, Jsonb(m)),
        )
        for h, t in texts.items():
            db.execute(
                """INSERT INTO rag_eval.passages VALUES (%s,%s,%s,%s,%s,%s::vector)
                ON CONFLICT DO NOTHING""",
                (release, h, m["docs"][h]["version"], m["model"], t, vectors[h]),
            )
        checked(db, release, provider)
        db.execute("SELECT pg_advisory_xact_lock(932615)")
        if db.execute(
            "SELECT 1 FROM rag_eval.revocations WHERE hash=ANY(%s)", (list(texts),)
        ).fetchone():
            raise ValueError("Revoked passage")
        for h, v in vectors.items():
            if (
                db.execute(
                    """SELECT embedding <=> %s::vector FROM rag_eval.passages
                        WHERE release=%s AND hash=%s""",
                    (v, release, h),
                ).fetchone()[0]
                > 1e-5
            ):
                raise ValueError("Index self-check failed")
        db.execute(
            """INSERT INTO rag_eval.active VALUES(true,%s) ON CONFLICT(singleton)
                   DO UPDATE SET release=excluded.release""",
            (release,),
        )
    return release


def revoke(url, h):
    with transaction(url) as db:
        db.execute("SELECT pg_advisory_xact_lock(932615)")
        db.execute("INSERT INTO rag_eval.revocations VALUES (%s) ON CONFLICT DO NOTHING", (h,))
