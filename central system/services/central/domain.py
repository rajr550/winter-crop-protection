"""Transactions shared by the HTTP API, replay and socket gateway."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException

from .database import one, query
from .models import Event


def fixture(name):
    return json.loads(Path("fixtures", name + ".json").read_text())


def require(row):
    if row is None:
        raise HTTPException(404, "Record unavailable")
    return dict(row)


def conflict():
    raise HTTPException(409, "Reload current state or use a new operation ID")


def farm(c, owner, fid):
    data = require(
        one(
            c,
            "SELECT id farm_id,farmer_id,total_area_acres,location FROM farms WHERE id=:f AND farmer_id=:o",
            f=fid,
            o=owner,
        )
    )
    data["plots"] = [
        dict(r)
        for r in query(
            c,
            """SELECT p.id plot_id,area_acres,boundary,soil_type,crop,variety,sowing_date,growth_stage
    FROM plots p JOIN crop_cycles a ON a.plot_id=p.id AND a.active WHERE farm_id=:f ORDER BY ordinal""",
            f=fid,
        ).mappings()
    ]
    return data


def register(c, owner, data, profile, *, seed=None):
    loc = data["location"] or (profile or {}).get("location")
    if not loc or sum(Decimal(str(p["area_acres"])) for p in data["plots"]) > Decimal(
        str(data["total_area_acres"])
    ):
        raise HTTPException(422, "Check location and plot areas")
    # Only the fixture locality has agreed shared coverage. Isolate unknown points.
    key = (
        "jaipur-demo"
        if loc == fixture("profile")["location"]
        else json.dumps(loc, sort_keys=True)
    )
    area = query(
        c,
        """INSERT INTO weather_locations(provider,area_key,point) VALUES('SIMULATION',:k,:l)
    ON CONFLICT(provider,area_key) DO UPDATE SET area_key=excluded.area_key RETURNING id""",
        k=key,
        l=loc,
    ).scalar_one()
    fid = uuid4() if not seed else UUID(seed["farm_id"])
    if not seed and c.get_execution_options().get("grounded_pilot"):
        # Never route a real identifier to the isolated evaluation advisor.
        fid = UUID("00000000-0000-4000-8000-" + fid.hex[-12:])
    query(
        c,
        "INSERT INTO farms VALUES(:f,:o,:a,:l,:n,:opt)",
        f=fid,
        o=owner,
        a=area,
        l=loc,
        n=data["total_area_acres"],
        opt=bool(seed),
    )
    for i, p in enumerate(data["plots"]):
        pid = uuid4() if not seed else UUID(seed["plots"][i]["plot_id"])
        query(
            c,
            "INSERT INTO plots VALUES(:id,:f,:i,:area_acres,:boundary,:soil_type)",
            id=pid,
            f=fid,
            i=i,
            **p,
        )
        query(
            c,
            "INSERT INTO crop_cycles(plot_id,crop,variety,sowing_date,growth_stage) VALUES(:id,:crop,:variety,:sowing_date,:growth_stage)",
            id=pid,
            **p,
        )
    empty = dict.fromkeys(
        [
            "water_litres",
            "workers",
            "budget_inr",
            "electricity_hours",
            "pump_available",
            "protective_cover_acres",
        ]
    )
    query(
        c, "INSERT INTO farm_resources(farm_id,resources) VALUES(:f,:r)", f=fid, r=empty
    )
    return farm(c, owner, fid)


def incident(c, owner, where="TRUE", **args):
    # where is always an internal SQL constant. IDs stay bound parameters.
    return one(
        c,
        """SELECT i.id incident_id,i.farm_id,i.status,i.revision,i.assessment_id,t.id conversation_id,
        r.data risk,w.data weather FROM incidents i JOIN conversations t ON t.incident_id=i.id
        JOIN farms f ON f.id=i.farm_id JOIN risk_assessments r ON r.id=i.assessment_id
        JOIN weather_forecasts w ON w.id=r.forecast_id
        WHERE f.farmer_id=:o AND t.farmer_id=:o AND """
        + where,
        o=owner,
        **args,
    )


def summary(row):
    return dict(
        incident_id=row["incident_id"],
        conversation_id=row["conversation_id"],
        assessment_id=row["assessment_id"],
        revision=row["revision"],
        risk=row["risk"]["severity"],
        affected_plots=[
            p["plot_id"]
            for p in row["risk"]["plot_assessments"]
            if p["risk_level"] in ("HIGH", "CRITICAL")
        ],
    )


def enqueue(c, owner, row, kind, payload, now=None):
    # Incrementing the locked farmer row serialises FIFO order across conversations.
    seq = query(
        c,
        "UPDATE farmers SET queue_seq=queue_seq+1 WHERE id=:o RETURNING queue_seq",
        o=owner,
    ).scalar_one()
    eid = uuid4()
    info = summary(row) if row["incident_id"] else dict(risk=None, affected_plots=[])
    event = Event(
        schema_version="1.0",
        event_id=eid,
        event_type=kind,
        farmer_id=owner,
        farm_id=row["farm_id"],
        incident_id=row["incident_id"],
        conversation_id=row["conversation_id"],
        assessment_id=row["assessment_id"],
        severity=info["risk"],
        affected_plots=info["affected_plots"],
        timestamp=(now or datetime.now(UTC)).isoformat(),
        sequence=seq,
        payload=payload,
    )

    def add(dest, target, body, sequence=None):
        query(
            c,
            "INSERT INTO outbox_events(event_id,destination,target,farmer_id,sequence,body) VALUES(:e,:d,:t,:o,:s,:b)",
            e=eid,
            d=dest,
            t=str(target),
            o=owner,
            s=sequence,
            b=body,
        )

    add("SQS", owner, event.model_dump(mode="json"), seq)
    return add


def open_high(c, owner, fid, risk, weather, iid=None, thread=None):
    # Phase 1 accepts a synthetic HIGH snapshot from the local runner only.
    query(c, "SELECT id FROM farmers WHERE id=:o FOR UPDATE", o=owner)
    area = require(
        one(
            c,
            "SELECT location_id FROM farms WHERE farmer_id=:o AND id=:f AND monitoring FOR UPDATE",
            o=owner,
            f=fid,
        )
    )
    if incident(c, owner, "i.farm_id=:f AND i.status='OPEN'", f=fid):
        return
    if (
        risk["severity"] != "HIGH"
        or str(fid) != risk["farm_id"]
        or weather["source"] != "SIMULATION"
    ):
        raise ValueError("Expected simulation")
    wid = query(
        c,
        "INSERT INTO weather_forecasts(location_id,source,data) VALUES(:location_id,'SIMULATION',:w) RETURNING id",
        w=weather,
        **area,
    ).scalar_one()
    aid = UUID(risk["assessment_id"])
    iid = iid or uuid4()
    query(
        c,
        "INSERT INTO risk_assessments VALUES(:a,:f,:w,'simulation-v1',:r)",
        a=aid,
        f=fid,
        w=wid,
        r=risk,
    )
    query(
        c,
        "INSERT INTO incidents(id,farm_id,hazard,assessment_id,status,revision) VALUES(:i,:f,'FROST',:a,'OPEN',1)",
        i=iid,
        f=fid,
        a=aid,
    )
    query(
        c,
        "INSERT INTO conversations(id,farmer_id,incident_id) VALUES(:t,:o,:i)",
        t=thread or uuid4(),
        o=owner,
        i=iid,
    )
    row = incident(c, owner, "i.id=:i", i=iid)
    notify(c, owner, row, "FROST_DETECTED", {"revision": 1}, datetime.now(UTC))


def notify(c, owner, row, kind, payload, now):
    # All channels share the committed decision, each with its own pending delivery.
    iid = row["incident_id"]
    fid = row["farm_id"]
    aid = row["assessment_id"]
    revision = row["revision"]
    severity = row["risk"]["severity"]
    add = enqueue(c, owner, row, kind, payload, now)
    nid = uuid4()
    preferred = query(
        c, "SELECT profile->>'preferred_language' FROM farmers WHERE id=:o", o=owner
    ).scalar()
    language = "hi" if preferred in (None, "hi") else "en"
    title = {
        "FROST_DETECTED": "अभ्यास • पाले की चेतावनी",
        "FROST_ESCALATED": "अभ्यास • खतरा बढ़ा",
        "FORECAST_UPDATED": "अभ्यास • पूर्वानुमान बदला",
        "FROST_RESOLVED": "अभ्यास • चेतावनी वापस ली गई",
    }[kind]
    body = (
        "जानकारी अधूरी है। चेतावनी जारी है।" if severity == "UNKNOWN" else "नई जानकारी देखें।"
    )
    if language == "en":
        title = (
            "Simulation | "
            + {
                "FROST_DETECTED": "Frost warning",
                "FROST_ESCALATED": "Risk increased",
                "FORECAST_UPDATED": "Forecast changed",
                "FROST_RESOLVED": "Warning withdrawn",
            }[kind]
        )
        body = (
            "Evidence incomplete. Warning still open."
            if severity == "UNKNOWN"
            else "Open the latest update."
        )
    if preferred == "mr":
        # Explicitly labelled until an agricultural Marathi reviewer signs off.
        title = "[English fallback] " + title
    query(
        c,
        "INSERT INTO notifications(id,farmer_id,incident_id,revision,language,title,body,created_at) VALUES(:n,:o,:i,:rev,:lang,:t,:b,:now)",
        lang=language,
        n=nid,
        rev=revision,
        now=now,
        o=owner,
        i=iid,
        t=title,
        b=body,
    )
    for device in query(
        c, "SELECT id FROM push_subscriptions WHERE farmer_id=:o AND enabled", o=owner
    ).scalars():
        add(
            "PUSH",
            device,
            dict(
                type="FROST_ALERT",
                notification_id=str(nid),
                incident_id=str(iid),
                revision=revision,
                language=language,
                title=title,
                body=body,
                path=f"/incidents/{iid}",
            ),
        )
    add(
        "SOCKET",
        owner,
        dict(
            type="RISK_UPDATED",
            farm_id=str(fid),
            incident_id=str(iid),
            revision=revision,
            severity=severity,
            assessment_id=str(aid),
        ),
    )


def save_turn(c, owner, frame, iid, agent=False, now=None):
    from .resources import confirmation

    now = now or datetime.now(UTC)
    query(c, "SELECT id FROM farmers WHERE id=:o FOR UPDATE", o=owner)
    tid = frame["conversation_id"]
    row = require(incident(c, owner, "i.id=:i AND t.id=:t", i=iid, t=tid))
    old = one(
        c,
        "SELECT seq,payload FROM messages WHERE farmer_id=:o AND id=:m",
        o=owner,
        m=frame["message_id"],
    )
    if old:
        if old["payload"] != frame:
            conflict()
        return old["seq"], False
    if row["status"] != "OPEN":
        conflict()
    if c.get_execution_options().get("shared_threads"):
        from .integration import accept

        if agent:
            conflict()  # Callback may only replay a durable worker frame.
        confirmation(c, owner, row, frame, now)
        seq = accept(c, owner, row, frame)
        enqueue(
            c, owner, row, "USER_MESSAGE", dict(message_id=frame["message_id"]), now
        )
        return seq, True
    seq = query(
        c,
        "UPDATE conversations SET next_seq=next_seq+1 WHERE id=:t RETURNING next_seq-1",
        t=tid,
    ).scalar_one()
    confirmation(c, owner, row, frame, now)
    if agent and frame["seq"] != seq:
        conflict()
    query(
        c,
        "INSERT INTO messages(id,farmer_id,conversation_id,seq,kind,payload) VALUES(:message_id,:o,:conversation_id,:s,:type,:p)",
        o=owner,
        s=seq,
        p=frame,
        **frame,
    )
    if not agent:
        enqueue(
            c, owner, row, "USER_MESSAGE", dict(message_id=frame["message_id"]), now
        )
    return seq, True
