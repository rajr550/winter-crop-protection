"""Approval binding and resource mutations run under the farmer transaction lock."""

from uuid import uuid4

from fastapi import HTTPException

from . import domain as d
from .database import one, query
from .mutations import Change
from .weather import instant


def balances(c, owner, fid):
    d.require(
        one(
            c,
            "SELECT id FROM farms WHERE id=:f AND farmer_id=:o FOR UPDATE",
            f=fid,
            o=owner,
        )
    )
    return d.require(
        one(c, "SELECT * FROM farm_resources WHERE farm_id=:f FOR UPDATE", f=fid)
    )


def confirmation(c, owner, row, frame, now):
    if frame["type"] not in ("CONFIRMATION_REQUEST", "CONFIRMATION_RESPONSE"):
        return
    current = balances(c, owner, row["farm_id"])
    params = dict(
        id=frame["confirmation_id"],
        o=owner,
        i=row["incident_id"],
        t=row["conversation_id"],
        v=current["version"],
    )
    if frame["type"] == "CONFIRMATION_REQUEST":
        if (
            frame["resource_version"] != current["version"]
            or instant(frame["expires_at"]) <= now
        ):
            d.conflict()
        ok = query(
            c,
            """INSERT INTO confirmations(id,farmer_id,incident_id,conversation_id,resource_version,change,expires_at)
            VALUES(:id,:o,:i,:t,:v,:change,:end) ON CONFLICT DO NOTHING""",
            **params,
            change=frame["change"],
            end=frame["expires_at"],
        )
    else:
        ok = query(
            c,
            """UPDATE confirmations SET accepted=:answer WHERE id=:id AND farmer_id=:o
            AND incident_id=:i AND conversation_id=:t AND resource_version=:v AND accepted IS NULL
            AND expires_at>:n AND consumed_at IS NULL""",
            **params,
            answer=frame["accepted"],
            n=now,
        )
    if not ok.rowcount:
        d.conflict()


def edit(c, user, fid, body, now):
    owner = user["id"]
    current = balances(c, owner, fid)
    if current["version"] != body.resource_version:
        d.conflict()
    changes = body.model_dump(include=set(Change.model_fields), exclude_unset=True)
    row = d.incident(
        c, owner, "i.farm_id=:f AND i.status='OPEN' FOR UPDATE OF i", f=fid
    )
    if user.get("worker"):
        if (
            not row
            or row["incident_id"] != user["incident"]
            or not body.source
            or not body.confirmation_id
        ):
            raise HTTPException(403)
        # JSONB equality compares the exact set of changed fields including their types.
        ok = query(
            c,
            """UPDATE confirmations SET consumed_at=:n WHERE id=:id AND farmer_id=:o
            AND incident_id=:i AND conversation_id=:t AND resource_version=:v AND accepted IS TRUE
            AND change=:change AND expires_at>:n AND consumed_at IS NULL""",
            id=body.confirmation_id,
            o=owner,
            i=row["incident_id"],
            t=row["conversation_id"],
            v=current["version"],
            change=changes,
            n=now,
        )
        if not ok.rowcount:
            d.conflict()
    elif body.source or body.confirmation_id:
        raise HTTPException(403)
    diff = {k: v for k, v in changes.items() if current["resources"].get(k) != v}
    if not diff:
        return current
    initial = current["version"] == 1 and not any(
        v is not None for v in current["resources"].values()
    )
    updated = one(
        c,
        "UPDATE farm_resources SET version=version+1,resources=resources || :patch WHERE farm_id=:f RETURNING *",
        patch=diff,
        f=fid,
    )
    if row:
        if c.get_execution_options().get("grounded_pilot"):
            query(
                c,
                "UPDATE followups SET state='CANCELLED' WHERE incident_id=:i AND state='PENDING'",
                i=row["incident_id"],
            )
        query(
            c,
            "UPDATE protection_plans SET status='SUPERSEDED' WHERE incident_id=:i AND status='ACTIVE'",
            i=row["incident_id"],
        )
    elif not initial:
        # Outside an incident keep one genuine farm conversation. Never invent a thread ID.
        thread = query(
            c,
            "SELECT id FROM conversations WHERE farm_id=:f AND incident_id IS NULL",
            f=fid,
        ).scalar()
        if not thread:
            thread = uuid4()
            query(
                c,
                "INSERT INTO conversations(id,farmer_id,farm_id) VALUES(:t,:o,:f)",
                t=thread,
                o=owner,
                f=fid,
            )
        row = dict(
            farm_id=fid, incident_id=None, conversation_id=thread, assessment_id=None
        )
    if row:
        d.enqueue(
            c,
            owner,
            row,
            "RESOURCE_UPDATED",
            dict(resource_version=updated["version"], changed_fields=sorted(diff)),
            now,
        )
    return dict(updated)
