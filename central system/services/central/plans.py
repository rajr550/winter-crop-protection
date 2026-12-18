"""Trusted simulation catalogue. Production actions require separately reviewed evidence."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from . import domain as d
from .database import one, query
from .resources import balances
from .weather import instant


def alias(n):
    return f"00000000-0000-4000-8000-{int(n):012}"


CATALOG = {alias(k): v for k, v in d.fixture("tasks").items()}
CONSUMED = ("water_litres", "budget_inr", "electricity_hours")


def check(condition):
    if not condition:
        raise HTTPException(422, "Unverified or infeasible simulation task")


def amount(v):
    return Decimal(str(v))


def latest(c, iid):
    row = one(
        c,
        "SELECT data,status FROM protection_plans WHERE incident_id=:i ORDER BY version DESC LIMIT 1",
        i=iid,
    )
    return dict(row["data"], status=row["status"]) if row else None


def active(c, row):
    if not row or not row["incident_id"]:
        return None
    plan = latest(c, row["incident_id"])
    if (
        not plan
        or plan["status"] != "ACTIVE"
        or plan["assessment_id"] != str(row["assessment_id"])
    ):
        return None
    version = query(
        c,
        "SELECT version FROM farm_resources WHERE farm_id=(SELECT farm_id FROM incidents WHERE id=:i)",
        i=row["incident_id"],
    ).scalar()
    if version != plan["resource_version"]:
        return None
    return dict(
        plan_id=plan["plan_id"],
        version=plan["version"],
        pending_tasks=sum(t["status"] == "PENDING" for t in plan["tasks"]),
        completed_tasks=sum(t["status"] == "COMPLETED" for t in plan["tasks"]),
    )


def validate(c, row, plan, stock, old, now):
    check(
        row["weather"]["source"] == "SIMULATION"
        and row["risk"]["severity"] in ("HIGH", "CRITICAL")
    )
    plots = {
        str(x)
        for x in query(
            c, "SELECT id FROM plots WHERE farm_id=:f", f=row["farm_id"]
        ).scalars()
    }
    tasks = {t["task_id"]: t for t in plan["tasks"]}
    check(len(tasks) == len(plan["tasks"]))
    prior = {t["task_id"]: t for t in old["tasks"]} if old else {}
    for key, t in prior.items():
        if t["status"] != "PENDING":
            check(tasks.get(key) == t)
    usage = []
    totals = {k: Decimal(0) for k in CONSUMED}
    for key, t in tasks.items():
        spec = CATALOG.get(key)
        check(
            spec
            and spec["action"] == t["action"]
            and not t["references"]
            and t["plot_id"] in plots
        )
        check(
            t["required_resources"] == spec["resources"]
            and all(
                isinstance(v, bool) == isinstance(spec["resources"][k], bool)
                for k, v in t["required_resources"].items()
            )
        )
        if key in prior:
            check(t["plot_id"] == prior[key]["plot_id"])
        if t["status"] != "PENDING":
            check(t == prior.get(key))
            continue
        end = instant(t["deadline"])
        start = end - timedelta(minutes=spec["minutes"])
        check(now <= start and end <= instant(row["risk"]["expected_start"]))
        if "requires" in spec:
            dep = tasks.get(alias(spec["requires"]))
            check(
                dep
                and (
                    dep["status"] == "COMPLETED"
                    or (
                        dep["status"] == "PENDING" and instant(dep["deadline"]) <= start
                    )
                )
            )
        if "excludes" in spec:
            check(alias(spec["excludes"]) not in tasks)
        need = spec["resources"]
        if need.get("pump_available"):
            check(stock.get("pump_available") is True)
        for k in CONSUMED:
            totals[k] += amount(need.get(k, 0))
        usage.extend([(start, 1, key), (end, -1, key)])
    for k, v in totals.items():
        if v:
            check(stock.get(k) is not None and amount(stock[k]) >= v)
    estimate = plan["estimated_cost_inr"]
    check(
        (estimate is None and not totals["budget_inr"])
        or (estimate is not None and amount(estimate) == totals["budget_inr"])
    )
    # At equal instants release capacity before assigning it to the next task.
    running = {"workers": 0, "protective_cover_acres": 0, "pump_available": 0}
    for _, direction, key in sorted(usage):
        for k in running:
            running[k] += direction * CATALOG[key]["resources"].get(k, 0)
            if running[k]:
                check(stock.get(k) is not None and running[k] <= stock[k])


def append(c, owner, plan):
    iid = plan["incident_id"]
    query(
        c,
        "UPDATE protection_plans SET status='SUPERSEDED' WHERE incident_id=:i AND status='ACTIVE'",
        i=iid,
    )
    query(
        c,
        """INSERT INTO protection_plans VALUES(:plan_id,:incident_id,:version,:resource_version,:assessment_id,:status,:body)""",
        body=plan,
        **plan,
    )
    for t in plan["tasks"]:
        query(
            c,
            "INSERT INTO plan_tasks VALUES(:pid,:v,:task_id,:plot_id,:status,:body)",
            pid=plan["plan_id"],
            v=plan["version"],
            body=t,
            **t,
        )
    event = dict(
        type="PLAN_UPDATED",
        incident_id=iid,
        plan_id=plan["plan_id"],
        version=plan["version"],
    )
    query(
        c,
        """INSERT INTO outbox_events(event_id,destination,target,farmer_id,body)
        VALUES(:id,'SOCKET',:target,:o,:b)""",
        id=uuid4(),
        target=str(owner),
        o=owner,
        b=event,
    )
    return plan


def context(c, owner, iid):
    row = d.require(d.incident(c, owner, "i.id=:i FOR UPDATE OF i", i=iid))
    if row["status"] != "OPEN":
        d.conflict()
    stock = balances(c, owner, row["farm_id"])
    return row, stock, latest(c, iid)


def publish(c, owner, iid, body, now):
    row, stock, old = context(c, owner, iid)
    if (
        body.incident_id != iid
        or body.assessment_id != row["assessment_id"]
        or body.resource_version != stock["version"]
        or body.expected_version != (old["version"] if old else 0)
        or (old and old["plan_id"] != str(body.plan_id))
    ):
        d.conflict()
    if not old and one(
        c, "SELECT 1 FROM protection_plans WHERE plan_id=:p", p=body.plan_id
    ):
        d.conflict()
    plan = body.model_dump(mode="json")
    plan["version"] = plan.pop("expected_version") + 1
    validate(c, row, plan, stock["resources"], old, now)
    return append(c, owner, plan)


def progress(c, owner, tid, body, now):
    matches = (
        query(
            c,
            """SELECT DISTINCT i.id FROM plan_tasks t JOIN protection_plans p USING(plan_id,version)
        JOIN incidents i ON i.id=p.incident_id JOIN farms f ON i.farm_id=f.id
        WHERE t.task_id=:t AND f.farmer_id=:o AND p.status='ACTIVE' AND i.status='OPEN'""",
            t=tid,
            o=owner,
        )
        .scalars()
        .all()
    )
    if not matches:
        if one(
            c,
            """SELECT 1 FROM plan_tasks t JOIN protection_plans p USING(plan_id,version) JOIN incidents i ON i.id=p.incident_id JOIN farms f ON f.id=i.farm_id WHERE task_id=:t AND farmer_id=:o""",
            t=tid,
            o=owner,
        ):
            d.conflict()
        raise HTTPException(404)
    if len(matches) != 1:
        d.conflict()
    row, stock, plan = context(c, owner, matches[0])
    if not active(c, row) or plan["version"] != body.plan_version:
        d.conflict()
    task = next(t for t in plan["tasks"] if t["task_id"] == str(tid))
    if task["status"] != "PENDING":
        d.conflict()
    task["status"] = body.status
    plan["version"] += 1
    if body.status == "COMPLETED":
        spec = CATALOG[str(tid)]
        if "requires" in spec:
            check(
                any(
                    t["task_id"] == alias(spec["requires"])
                    and t["status"] == "COMPLETED"
                    for t in plan["tasks"]
                )
            )
        charges = {k: v for k, v in spec["resources"].items() if k in CONSUMED}
        query(
            c,
            "INSERT INTO consumption VALUES(:i,:t,:cost,:o,:v)",
            i=matches[0],
            t=tid,
            cost=charges,
            o=owner,
            v=plan["version"],
        )
        if charges:
            for k, v in charges.items():
                remaining = amount(stock["resources"][k]) - amount(v)
                check(remaining >= 0)
                stock["resources"][k] = float(remaining)
            plan["resource_version"] = query(
                c,
                "UPDATE farm_resources SET resources=:r,version=version+1 WHERE farm_id=:f RETURNING version",
                r=stock["resources"],
                f=row["farm_id"],
            ).scalar_one()
    plan["estimated_cost_inr"] = sum(
        t["required_resources"].get("budget_inr", 0)
        for t in plan["tasks"]
        if t["status"] == "PENDING"
    )
    try:
        validate(c, row, plan, stock["resources"], plan, now)
    except HTTPException:
        # Record the farmer's work even when remaining tasks need a replacement.
        plan["status"] = "SUPERSEDED"
    return append(c, owner, plan)


def schedule(c, owner, iid, body, now):
    row = d.require(d.incident(c, owner, "i.id=:i FOR UPDATE OF i", i=iid))
    if row["status"] != "OPEN":
        d.conflict()
    if body.due_at <= now:
        raise HTTPException(422, "Choose a future time")
    jid = query(
        c,
        """INSERT INTO followups(incident_id,due_at,reason,expected_seq)
        SELECT :i,:due,:reason,next_seq FROM conversations WHERE incident_id=:i
        ON CONFLICT DO NOTHING RETURNING id""",
        i=iid,
        due=body.due_at,
        reason=body.reason,
    ).scalar()
    if not jid:
        d.conflict()
    return dict(followup_id=jid)
