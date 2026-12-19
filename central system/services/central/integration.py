"""Opt-in shared database and worker identity for the integrated pilot only."""

from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import jwt
from fastapi import HTTPException

from .database import one, query


def install(engine):
    # Explicit additive cutover after 006, never during an ordinary S1 startup.
    with engine.begin() as c:
        if query(c, "SELECT version_num FROM alembic_version").scalar() != "006":
            raise RuntimeError("Apply S1 through 006 first")
        query(c, "SELECT pg_advisory_xact_lock(8872026)")
        if not query(c, "SELECT to_regclass('public.phase1_archive')").scalar():
            root = Path(__file__).resolve().parents[3]
            for path in [
                root / "agent/schema.sql",
                Path(__file__).with_name("shared.sql"),
            ]:
                c.exec_driver_sql(path.read_text(encoding="utf8"))
        if query(c, "SELECT version FROM shared_revision").scalar_one() != "phase1-001":
            raise RuntimeError("Unexpected shared schema")
    engine.update_execution_options(shared_threads=True)


def accept(c, owner, row, frame):
    from agent.store import accept as store_turn

    event = SimpleNamespace(
        farmer_id=str(owner),
        farm_id=str(row["farm_id"]),
        incident_id=str(row["incident_id"]),
        conversation_id=str(row["conversation_id"]),
        payload={"message_id": frame["message_id"]},
    )
    # S1 legacy IDs were per farmer. S2 IDs are globally unique. Serialize
    # collisions and report a generic conflict instead of exposing another account.
    mid = frame["message_id"]
    query(c, "SELECT pg_advisory_xact_lock(hashtextextended(:id, 1))", id=mid)
    if one(c, "SELECT 1 FROM m2_messages WHERE id=:id", id=mid):
        raise HTTPException(409)
    with c.connection.driver_connection.cursor() as cursor:
        result, _ = store_turn(cursor, event, frame)
    return result["seq"]


OPERATIONS = {
    "get_farmer_profile",
    "get_advisor_snapshot",
    "get_farm_details",
    "get_resources",
    "get_risk_assessment",
    "get_weather_forecast",
    "get_incident",
    "get_current_plan",
    "update_resources",
    "propose_plan",
    "schedule_followup",
    "deliver",
}


def verify(engine, key, authorization, request, operation, delivery=None):
    try:
        claims = jwt.decode(
            authorization.removeprefix("Bearer "),
            key,
            algorithms=["HS256"],
            issuer="crop-agent-v1",
            audience="central",
            options={
                "strict_aud": True,
                "require": ["iat", "exp", "sub", "method", "path", "conversation_id"],
            },
        )
        if (
            any(type(claims[k]) is not int for k in ("iat", "exp"))
            or not 0 < claims["exp"] - claims["iat"] <= 60
        ):
            raise jwt.InvalidTokenError()
        owner, tid = UUID(claims["sub"]), UUID(str(claims["conversation_id"]))
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise HTTPException(401) from exc
    if (
        operation not in OPERATIONS
        or request.method != claims["method"]
        or request.url.path != claims["path"]
        or request.url.query
    ):
        raise HTTPException(403)
    with engine.connect() as c:
        row = one(
            c,
            """SELECT t.incident_id, coalesce(i.farm_id,t.farm_id) farm_id, t.id conversation_id
            FROM conversations t LEFT JOIN incidents i ON i.id=t.incident_id
            JOIN farms f ON f.id=coalesce(i.farm_id,t.farm_id) WHERE t.id=:t AND t.farmer_id=:o
            AND f.farmer_id=:o""",
            t=tid,
            o=owner,
        )
        if not row:
            raise HTTPException(403)
        if row["incident_id"] is None and operation not in {
            "get_farmer_profile",
            "get_resources",
        }:
            raise HTTPException(403)
        if delivery is not None:
            if (
                delivery.farmer_id != owner
                or delivery.frame.conversation_id != tid
                or request.headers.get("Idempotency-Key") != str(delivery.delivery_id)
            ):
                raise HTTPException(403)
            return dict(
                sub="worker",
                operation="deliver",
                farmer=str(owner),
                incident=str(row["incident_id"]),
            )
        event = one(
            c,
            """SELECT body FROM outbox_events WHERE destination='SQS'
            AND event_id::text=:e AND farmer_id=:o""",
            e=str(claims.get("event_id")),
            o=owner,
        )
        if not event or event["body"]["farmer_id"] != str(owner):
            raise HTTPException(403)
        if (
            row["incident_id"] is None
            and event["body"]["event_type"] != "RESOURCE_UPDATED"
        ):
            raise HTTPException(403)
        for field, value in row.items():
            if value is None:
                if (
                    field not in claims
                    or claims[field] is not None
                    or event["body"][field] is not None
                ):
                    raise HTTPException(403)
                continue
            if (
                claims.get(field) != str(value)
                or event["body"][field] != str(value)
                or request.path_params.get(field, str(value)) != str(value)
            ):
                raise HTTPException(403)
        return dict(
            id=owner,
            worker=True,
            incident=row["incident_id"],
            operation=operation,
            event_id=claims["event_id"],
            farm=row["farm_id"],
        )


def grant_worker(engine, password):
    """Provision one login only inside a new disposable integration cluster."""
    from psycopg import sql

    with engine.begin() as c, c.connection.driver_connection.cursor() as cur:
        cur.execute(
            sql.SQL("CREATE ROLE pilot_worker LOGIN PASSWORD {}").format(
                sql.Literal(password)
            )
        )
        cur.execute("""
            GRANT USAGE ON SCHEMA public TO pilot_worker;
            GRANT SELECT ON m2_threads, m2_messages, shared_revision TO pilot_worker;
            GRANT EXECUTE ON FUNCTION append_worker(text,text,jsonb,timestamptz) TO pilot_worker;
            GRANT SELECT, INSERT ON m2_receipts TO pilot_worker;
            GRANT SELECT, INSERT, UPDATE, DELETE ON m2_memory, m2_effects,
                m2_review, m2_approvals, m2_followups, m2_limits, m2_pending_limits,
                m2_publications, m2_outbox TO pilot_worker;
        """)
