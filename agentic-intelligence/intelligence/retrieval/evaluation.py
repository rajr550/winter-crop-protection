"""A server-only advisor for synthetic farms. No notification or publication clients."""

import logging
from datetime import timedelta
from time import monotonic
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..optimization.planner import plan
from ..validation.models import Rule
from .grounding import SYSTEM, EvidenceUnavailable, Grounding
from .releases import canonical, checked, digest, transaction, vector


def active(db, provider):
    row = db.execute("SELECT release FROM rag_eval.active WHERE singleton").fetchone()
    if not row:
        raise EvidenceUnavailable("No release")
    return row[0], checked(db, row[0], provider)


class Evaluation:
    def __init__(self, url, provider, farms):
        self.url, self.provider, self.farms = url, provider, frozenset(farms)
        if not self.farms or not all(f.startswith("00000000-0000-4000-8000-") for f in self.farms):
            raise ValueError("Synthetic farms required")

    def ready(self):
        with transaction(self.url) as db:
            active(db, self.provider)
        return True

    def decide(self, snapshot, now, operation):
        if snapshot.resources.farm_id not in self.farms:
            raise EvidenceUnavailable("Outside evaluation")
        try:
            with transaction(self.url) as db:
                # Serialize retries of one operation, without serializing unrelated farms.
                identity = digest(
                    canonical([snapshot.resources.farm_id, str(operation), snapshot.mode])
                )
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,2))", (identity,))
                release, manifest = active(db, self.provider)
                key = digest(canonical(snapshot.model_dump(mode="json")))
                prior = db.execute(
                    """SELECT record FROM rag_eval.decisions WHERE record->>'operation'=%s
                                   ORDER BY created DESC LIMIT 1""",
                    (identity,),
                ).fetchone()
                run = Session(self, release, manifest, now)
                if prior:
                    record = prior[0]
                    if record["input"] != key:
                        raise ValueError("Changed operation")
                    if record["release"] != release:
                        return None
                    if record["result"] is None:
                        return None
                    db.execute("SELECT pg_advisory_xact_lock_shared(932615)")
                    if not valid(db, self.provider, record, now):
                        return None
                    return record["result"]
                rules = [Rule.model_validate(r) for r in manifest["rules"].values()]
                result = plan(snapshot, rules, now, simulation=True, retriever=run)
                elapsed = monotonic() - run.start
                refreshed = now + timedelta(seconds=elapsed)
                if result:
                    expires = min(
                        snapshot.weather.updated_at + timedelta(hours=2),
                        snapshot.risk.expected_start,
                        snapshot.constraints.finish_by or snapshot.risk.expected_start,
                        refreshed.replace(hour=0, minute=0, second=0, microsecond=0)
                        + timedelta(days=1),
                    )
                    expires = min(expires, refreshed + timedelta(seconds=60))
                record = dict(
                    environment="SIMULATION",
                    release=release,
                    catalogue=manifest["catalogue"],
                    decision_id=run.id,
                    input=key,
                    operation=identity,
                    farm=digest(snapshot.resources.farm_id),
                    # Keep the authorized input for independent local publication validation.
                    publication_input=snapshot.model_dump(mode="json") if snapshot.publication else None,
                    assessment=snapshot.risk.assessment_id,
                    resource_version=snapshot.resources.version,
                    topic=snapshot.topic,
                    evaluated_at=now.isoformat(),
                    expires=expires.isoformat() if result else None,
                    embedding=self.provider.embedding,
                    generation=self.provider.model,
                    prompt=digest(SYSTEM),
                    citations=[t["references"][0]["grounding"] for t in result["tasks"]]
                    if result
                    else [],
                    eligible=run.eligible,
                    rank=run.rank,
                    query=run.query,
                    model_input=run.model_input,
                    selected=run.selected,
                    solver_input=sorted(run.selected),
                    seconds=round(elapsed, 4),
                    retrieval_seconds=getattr(run, "retrieval_seconds", 0),
                    result=result,
                    outcome="supported" if result else run.reason,
                )
                # Serialize the last freshness check with promotion and revocation.
                db.execute("SELECT pg_advisory_xact_lock_shared(932615)")
                run.check(run.selected, refreshed)
                db.execute(
                    "INSERT INTO rag_eval.decisions(id,release,record) VALUES (%s,%s,%s)",
                    (run.id, release, Jsonb(record)),
                )
                return result
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "rag_evaluation_rejected error=%s", type(exc).__name__
            )
            raise EvidenceUnavailable() from exc

    def explain(self, ref, snapshot, now, task=None):
        """Resolve historical citations exclusively from the signed farm's original decision."""
        from uuid import UUID

        decision = str(UUID(ref["decision_id"]))
        with transaction(self.url) as db:
            db.execute("SELECT pg_advisory_xact_lock_shared(932615)")
            row = db.execute(
                "SELECT record FROM rag_eval.decisions WHERE id=%s", (decision,)
            ).fetchone()
            if (
                not row
                or row[0]["farm"] != digest(snapshot.resources.farm_id)
                or not row[0]["result"]
            ):
                raise ValueError("Unbound task")
            record = row[0]
            matches = [
                t for t in record["result"]["tasks"] if t["references"][0]["grounding"] == ref
            ]
            if not matches or (task is not None and task not in matches):
                raise ValueError("Unbound task")
            unchanged = record["input"] == digest(canonical(snapshot.model_dump(mode="json")))
            current = unchanged and valid(db, self.provider, record, now)
            return dict(
                status="current" if current else "historical",
                environment="SIMULATION",
                reason=(task or matches[0])["reason"] if current else None,
                source=matches[0]["references"][0]["source"],
            )

    def verify(self, task, snapshot, now):
        return self.explain(task["references"][0]["grounding"], snapshot, now, task)["status"]


def valid(db, provider, record, now):
    from datetime import datetime

    if (
        not record["expires"]
        or now >= datetime.fromisoformat(record["expires"])
        or now < datetime.fromisoformat(record["evaluated_at"])
    ):
        return False
    release, _ = active(db, provider)
    return (
        release == record["release"]
        and not db.execute(
            "SELECT 1 FROM rag_eval.revocations WHERE hash=ANY(%s)",
            (list(record["selected"].values()),),
        ).fetchone()
    )


class Session(Grounding):
    decision = "simulation"

    def __init__(self, service, release, manifest, now):
        self.service, self.release, self.manifest = service, release, manifest
        self.id, self.start, self.date = str(uuid4()), monotonic(), now.date()
        self.eligible, self.rank, self.selected = [], [], {}
        self.query, self.model_input = None, None
        self.reason = "scope_or_hourly_coverage"

    def supported(self, rules, topic, signals, temperatures):
        self.eligible = sorted(rules)
        self.reason = "no_eligible_rule" if not rules else "no_authorized_passage"
        self.selected = super().supported(rules, topic, signals, temperatures)
        if self.selected:
            self.reason = "no_feasible_schedule"
        return self.selected

    def search(self, allowed, query):
        # Split retrieval (embedding + vector ranking) from model selection in the local audit.
        started = monotonic()
        self.query = digest(query)
        provider = self.service.provider
        v = vector(provider.embed(query), provider.dimensions)
        with transaction(self.service.url) as db:
            rows = db.execute(
                """SELECT hash,passage,version,embedding <=> %s::vector AS distance
                FROM rag_eval.passages WHERE release=%s AND model=%s AND hash=ANY(%s)
                AND NOT EXISTS(SELECT 1 FROM rag_eval.revocations r WHERE r.hash=passages.hash)
                ORDER BY distance,hash""",
                (v, self.release, provider.embedding, sorted(allowed)),
            ).fetchall()
        self.rank = [
            dict(hash=h, version=version, score=1 - distance, rank=i)
            for i, (h, _, version, distance) in enumerate(rows, 1)
        ]
        self.retrieval_seconds = getattr(self, "retrieval_seconds", 0) + monotonic() - started
        return [(h, text) for h, text, _, _ in rows]

    def select(self, context, evidence):
        self.reason = "model_abstained"
        self.model_input = {code: digest(v["passage"]) for code, v in evidence.items()}
        reply = self.service.provider.select(SYSTEM, context, evidence)
        if type(reply) is not dict or set(reply) != {"ids"}:
            raise ValueError("Invalid select_evidence result")
        return reply["ids"]

    def check(self, chosen, now):
        if monotonic() - self.start > 90 or now.date() != self.date:
            raise EvidenceUnavailable("Decision expired")
        with transaction(self.service.url) as db:
            release, _ = active(db, self.service.provider)
            if (
                release != self.release
                or db.execute(
                    "SELECT 1 FROM rag_eval.revocations WHERE hash=ANY(%s)",
                    (list(chosen.values()),),
                ).fetchone()
            ):
                raise EvidenceUnavailable("Release changed")

    def citation(self, code, h):
        return dict(
            decision_id=self.id,
            release=self.release,
            passage=h,
            rule=code,
            version=self.manifest["docs"][h]["version"],
            environment="SIMULATION",
        )
