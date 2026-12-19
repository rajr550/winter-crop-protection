"""One locked decision per farm, with a durable revision and outbox."""

from uuid import uuid4

from . import domain as d
from .database import one, query
from .risk import LEVELS, SEVERE, assess, regional
from .weather import bulletins, instant


def transition(c, owner, fid, aid, risk, now):
    old = d.incident(
        c,
        owner,
        "i.farm_id=:f AND i.status='OPEN' AND i.hazard='FROST' FOR UPDATE OF i",
        f=fid,
    )
    severity = risk["severity"]
    payload = {}
    if not old:
        if severity not in SEVERE:
            return
        iid = uuid4()
        query(
            c,
            """INSERT INTO incidents(id,farm_id,hazard,assessment_id,status,revision,opened_at)
            VALUES(:id,:f,'FROST',:a,'OPEN',1,:n)""",
            id=iid,
            f=fid,
            a=aid,
            n=now,
        )
        query(
            c,
            "INSERT INTO conversations(id,farmer_id,incident_id) VALUES(:t,:o,:i)",
            t=uuid4(),
            o=owner,
            i=iid,
        )
        kind = "FROST_DETECTED"
    else:
        iid = old["incident_id"]
        previous = old["risk"]["severity"]
        closing = (
            severity == "LOW" and not risk["quality"] and not risk["source_references"]
        )
        kind = "FORECAST_UPDATED"
        if closing:
            kind = "FROST_RESOLVED"
            payload["reason"] = "FRESH_SIMULATION_WITHDRAWAL"
        elif (
            severity in SEVERE
            and previous != "UNKNOWN"
            and LEVELS.index(severity) > LEVELS.index(previous)
        ):
            kind = "FROST_ESCALATED"
            payload["previous_severity"] = previous
        query(
            c,
            """UPDATE incidents SET assessment_id=:a,revision=revision+1,status=:status,
            closed_at=:end,reason=:reason WHERE id=:i""",
            a=aid,
            i=iid,
            status="CLOSED" if closing else "OPEN",
            end=now if closing else None,
            reason=payload.get("reason"),
        )
        # Supersede the active revision only. Completed tasks and old versions survive.
        query(
            c,
            """WITH retired AS (UPDATE protection_plans SET status='SUPERSEDED'
            WHERE incident_id=:i AND status='ACTIVE' RETURNING plan_id,version)
            UPDATE plan_tasks t SET status=:s FROM retired r WHERE t.plan_id=r.plan_id
            AND t.version=r.version AND t.status='PENDING'""",
            i=iid,
            s="RETIRED" if closing else "SUSPENDED",
        )
        if closing:
            query(
                c,
                "UPDATE followups SET state='CANCELLED' WHERE incident_id=:i AND state='PENDING'",
                i=iid,
            )
    row = d.incident(c, owner, "i.id=:i", i=iid)
    payload["revision"] = row["revision"]
    d.notify(c, owner, row, kind, payload, now)


def review(c, owner, fid, now):
    # Re-read current evidence after locking, including consent and any prior decision.
    query(c, "SELECT id FROM farmers WHERE id=:o FOR UPDATE", o=owner)
    farm = one(
        c,
        """SELECT f.location_id,f.current_assessment,r.data prior FROM farms f LEFT JOIN risk_assessments r
        ON f.current_assessment=r.id WHERE f.id=:f AND f.farmer_id=:o AND monitoring
        AND review_at<=:n FOR UPDATE OF f""",
        f=fid,
        o=owner,
        n=now,
    )
    if not farm:
        return
    area = farm["location_id"]
    loc = one(
        c,
        """SELECT l.area_key,l.forecast_id,w.data,w.fetched_at FROM weather_locations l
        LEFT JOIN weather_forecasts w ON w.id=l.forecast_id WHERE l.id=:a""",
        a=area,
    )
    wid = loc["forecast_id"]
    region = regional(loc["data"], bulletins(c, area, now), now, loc["area_key"])
    due = instant(region["next_review"])
    # Private aggregate for operations. Never attach farm IDs or coordinates.
    metrics = dict(
        region,
        source_age_seconds=(now - loc["fetched_at"]).total_seconds() if wid else None,
        monitored_farms=query(
            c, "SELECT count(*) FROM farms WHERE location_id=:a AND monitoring", a=area
        ).scalar_one(),
    )
    query(
        c,
        """INSERT INTO regional_snapshots(location_id,forecast_id,evaluated_at,next_review,data)
        SELECT :a,:w,:n,:due,:metrics WHERE NOT EXISTS(SELECT 1 FROM regional_snapshots
        WHERE location_id=:a AND evaluated_at=:n AND data=:metrics)""",
        a=area,
        w=wid,
        n=now,
        due=due,
        metrics=metrics,
    )
    risk = assess(region, d.farm(c, owner, fid))
    prior = dict(farm["prior"] or {})
    prior.pop("assessment_id", None)
    aid = farm["current_assessment"]
    # IDs, fetch times and polling deadlines are deliberately absent from comparison.
    if prior != risk:
        aid = uuid4()
        risk["assessment_id"] = str(aid)
        query(
            c,
            "INSERT INTO risk_assessments VALUES(:id,:f,:w,:rule,:data)",
            id=aid,
            f=fid,
            w=wid,
            rule=risk["rule_version"],
            data=risk,
        )
        transition(c, owner, fid, aid, risk, now)
    query(
        c,
        "UPDATE farms SET current_assessment=:id,current_forecast=:w,review_at=:due WHERE id=:f",
        id=aid,
        w=wid,
        due=due,
        f=fid,
    )


def reminders(engine, now, limit=50):
    with engine.connect() as c:
        jobs = query(
            c,
            """SELECT j.id,t.farmer_id FROM followups j JOIN conversations t ON t.incident_id=j.incident_id
            WHERE j.state='PENDING' AND j.due_at<=:n ORDER BY j.due_at LIMIT :limit""",
            n=now,
            limit=limit,
        ).all()
    for jid, owner in jobs:
        with engine.begin() as c:
            query(c, "SELECT id FROM farmers WHERE id=:o FOR UPDATE", o=owner)
            job = one(
                c,
                """SELECT j.*,f.monitoring,t.next_seq,f.review_at<=:n AS pending_review FROM followups j JOIN incidents i ON i.id=j.incident_id
                JOIN farms f ON f.id=i.farm_id JOIN conversations t ON t.incident_id=i.id
                WHERE j.id=:j AND j.state='PENDING' AND j.due_at<=:n FOR UPDATE OF j""",
                j=jid,
                n=now,
            )
            if not job or (job["monitoring"] and job["pending_review"]):
                continue
            row = d.incident(c, owner, "i.id=:i", i=job["incident_id"])
            valid = (
                job["monitoring"]
                and row["status"] == "OPEN"
                and row["risk"]["severity"] in SEVERE
                and job["expected_seq"] in (None, job["next_seq"])
            )
            if job.get("pilot_version") is not None:
                valid = valid and bool(
                    one(
                        c,
                        "SELECT 1 FROM protection_plans WHERE incident_id=:i AND status='ACTIVE' AND version=:v",
                        i=job["incident_id"],
                        v=job["pilot_version"],
                    )
                )
            if job["task_id"]:
                valid = valid and bool(
                    one(
                        c,
                        """SELECT 1 FROM plan_tasks JOIN protection_plans USING(plan_id,version)
                    WHERE incident_id=:i AND task_id=:t AND plan_tasks.status='PENDING' AND protection_plans.status='ACTIVE'""",
                        i=job["incident_id"],
                        t=job["task_id"],
                    )
                )
            if valid:
                d.enqueue(
                    c,
                    owner,
                    row,
                    "FOLLOWUP_DUE",
                    dict(
                        followup_id=str(jid),
                        due_at=job["due_at"].isoformat(),
                        **(
                            dict(
                                plan_version=job["pilot_version"],
                                task_id=str(job["task_id"]),
                            )
                            if job.get("pilot_version") is not None
                            else {}
                        ),
                    ),
                    now,
                )
            query(
                c,
                "UPDATE followups SET state=:s WHERE id=:j",
                s="DISPATCHED" if valid else "CANCELLED",
                j=jid,
            )
