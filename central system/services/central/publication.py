"""Independent central authorization of fictional RAG decisions in a single database."""

import json
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid5

from fastapi import HTTPException

from . import domain as d
from .database import one, query
from .weather import instant


def install(engine):
    if not engine.get_execution_options().get("shared_threads"):
        raise RuntimeError("Apply the shared thread migration first")
    with engine.begin() as c:
        query(c, "SELECT pg_advisory_xact_lock(8872026)")
        if not query(c, "SELECT to_regclass('public.pilot_revision')").scalar():
            c.exec_driver_sql(
                Path(__file__).with_name("publication.sql").read_text(encoding="utf8")
            )
        if query(c, "SELECT version FROM pilot_revision").scalar_one() != "pilot-1":
            raise RuntimeError("Unexpected pilot revision")
    engine.update_execution_options(grounded_pilot=True)


def enabled(c):
    return c.get_execution_options().get("grounded_pilot", False)


def check(value):
    if not value:
        raise HTTPException(422, "Unsupported or infeasible grounded task")


def hash_text(text):
    return sha256(text.encode("utf8")).hexdigest()


def fingerprint(value):
    return hash_text(
        json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
    )


def binding(c, row, latest, now):
    windows = [
        dict(start=r.starts.isoformat(), end=r.ends.isoformat())
        for r in query(
            c,
            "SELECT starts,ends FROM pilot_power WHERE farm_id=:f ORDER BY starts",
            f=row["farm_id"],
        )
    ]
    # A discarded task may no longer be present in the latest plan. Use the
    # last scheduled finish for each work ID across the entire incident.
    retired = query(
        c,
        """WITH last_work AS (
      SELECT DISTINCT ON (task->>'task_id') (task->>'task_id')::uuid tid, task
      FROM protection_plans CROSS JOIN LATERAL jsonb_array_elements(data->'tasks') task
      WHERE incident_id=:i ORDER BY task->>'task_id',version DESC)
      SELECT task_id FROM pilot_progress WHERE incident_id=:i UNION
      SELECT tid FROM last_work WHERE (task->>'deadline')::timestamptz<=:now ORDER BY 1""",
        i=row["incident_id"],
        now=now,
    ).scalars()
    return dict(
        protocol="pilot-1",
        incident_id=str(row["incident_id"]),
        expected_version=latest["version"] if latest else 0,
        power=windows,
        retired=[str(x) for x in retired],
    )


def requirements(rule, area):
    # Independent recomputation. Decimal units round upward before budgeting.
    def scaled(field, step="0.001"):
        return (Decimal(str(area)) * Decimal(str(rule[field]))).quantize(
            Decimal(step), rounding=ROUND_CEILING
        )

    need = dict(
        workers=rule["workers"],
        water_litres=scaled("litres_per_acre"),
        electricity_hours=scaled("electricity_hours_per_acre"),
        protective_cover_acres=scaled("covers_per_acre"),
        budget_inr=scaled("inr_per_acre", "0.01"),
    )
    minutes = rule["setup_travel_min"] + int(
        max(
            scaled("minutes_per_acre", "1"),
            (need["electricity_hours"] * 60).to_integral_value(rounding=ROUND_CEILING),
        )
    )
    if "pump" in rule["equipment"]:
        need["pump_available"] = True
    return {k: v for k, v in need.items() if v}, minutes


def check_task(task, actual):
    # Compare exact content except for equivalent ISO offsets and numeric JSON encodings.
    check(instant(task["deadline"]) == instant(actual["deadline"]))
    check({**task, "deadline": None} == {**actual, "deadline": None})
    for k, v in actual["required_resources"].items():
        check(isinstance(task["required_resources"][k], bool) == isinstance(v, bool))


def validate(c, owner, row, plan, stock, old, now, event):
    from .mutations import Task

    # Same transaction as PUT. No call to the advisor or model while holding locks.
    query(c, "SELECT pg_advisory_xact_lock_shared(932615)")
    iid, fid = row["incident_id"], row["farm_id"]
    pending = [t for t in plan["tasks"] if t["status"] == "PENDING"]
    previous = [t for t in old["tasks"] if t["status"] != "PENDING"] if old else []
    check(pending and plan["tasks"] == previous + pending)
    check(len({t["task_id"] for t in plan["tasks"]}) == len(plan["tasks"]))
    check(plan["plan_id"] == str(uuid5(iid, "plan")))
    try:
        decision = UUID(pending[0]["references"][0]["grounding"]["decision_id"])
    except (IndexError, ValueError, KeyError, TypeError, AttributeError):
        check(False)
    result = one(
        c,
        """SELECT d.record,d.release,r.manifest FROM rag_eval.decisions d
        JOIN rag_eval.active a USING(release) JOIN rag_eval.releases r ON r.id=d.release WHERE d.id=:id""",
        id=decision,
    )
    if not result:
        d.conflict()
    record, m = result["record"], result["manifest"]
    check(fingerprint(m) == result["release"] and m["catalogue"] == "SIMULATION-v1")
    check(
        record["environment"] == "SIMULATION" and record["farm"] == hash_text(str(fid))
    )
    check(record["outcome"] == "supported" and record["release"] == result["release"])
    if not instant(record["evaluated_at"]) <= now < instant(record["expires"]):
        d.conflict()
    source = record.get("publication_input")
    check(
        source
        and source["mode"] == "plan"
        and not source["preview"]
        and fingerprint(source) == record["input"]
    )
    bound = source["publication"]
    check(bound["event_id"] == event)
    live = binding(c, row, old, now)
    for key in ("incident_id", "expected_version", "retired", "protocol"):
        check(live[key] == bound[key])
    if one(
        c,
        "SELECT 1 FROM pilot_publications WHERE event_id=:e OR decision=:d",
        e=event,
        d=decision,
    ):
        d.conflict()
    check(
        record["assessment"] == str(row["assessment_id"])
        and record["resource_version"] == plan["resource_version"]
    )
    check(source["resources"]["resources"] == stock)
    risk = row["risk"]
    weather = row["weather"]
    check(
        weather["source"] == "SIMULATION"
        and not risk.get("stale")
        and not weather.get("stale")
    )
    check(timedelta(0) <= now - instant(weather["updated_at"]) <= timedelta(hours=2))
    check(risk["severity"] in ("HIGH", "CRITICAL") and risk["hazard_type"] == "FROST")
    check(instant(source["risk"]["expected_start"]) == instant(risk["expected_start"]))
    check(instant(source["risk"]["expected_end"]) == instant(risk["expected_end"]))
    check(source["risk"]["plot_assessments"] == risk["plot_assessments"])
    check(
        source["weather"]["current"]["temperature_c"]
        == weather["current"]["temperature_c"]
    )
    check(
        [
            (instant(t["time"]), t["temperature_c"])
            for t in source["weather"]["hourly_forecast"]
        ]
        == [
            (instant(t["time"]), t["temperature_c"]) for t in weather["hourly_forecast"]
        ]
    )
    # Recheck eligibility from central weather and plot records, including
    # the whole frost interval. A decision hash alone cannot establish scope.
    onset, until = instant(risk["expected_start"]), instant(risk["expected_end"])
    hourly = sorted(
        (instant(t["time"]), t["temperature_c"])
        for t in weather["hourly_forecast"]
        if onset - timedelta(hours=1) <= instant(t["time"]) <= until
    )
    check(hourly and hourly[0][0] <= onset and onset < until)
    times = [t for t, _ in hourly] + [until]
    check(
        all(
            timedelta(0) <= b - a <= timedelta(hours=1)
            for a, b in zip(times[:-1], times[1:], strict=True)
        )
    )
    temperatures = [weather["current"]["temperature_c"], *(v for _, v in hourly)]
    check(None not in temperatures)
    signals = {"FROST", *source["change_codes"]}
    for data in (risk, weather):
        for field in ("hazards", "change_codes"):
            signals.update(data.get(field) or [])
    farm = d.farm(c, owner, fid)
    location = (
        farm.get("location")
        or query(c, "SELECT profile FROM farmers WHERE id=:o", o=owner).scalar_one()[
            "location"
        ]
    )
    plots = {str(p["plot_id"]): p for p in farm["plots"]}
    levels = {p["plot_id"]: p["risk_level"] for p in risk["plot_assessments"]}
    limits = source["constraints"]
    cutoff = instant(risk["expected_start"])
    if limits["finish_by"]:
        cutoff = min(cutoff, instant(limits["finish_by"]))
    issued = record["result"]
    check(
        len(issued["tasks"]) == len(pending)
        and plan["remaining_risks"] == issued["remaining_risks"]
    )
    totals = {}
    seen = set()
    cursor = now + timedelta(minutes=1)
    for n, (task, issued_task) in enumerate(
        zip(pending, issued["tasks"], strict=True), 1
    ):
        check_task(task, Task.model_validate(issued_task).model_dump(mode="json"))
        check(task["priority"] == n and task["plot_id"] not in seen)
        seen.add(task["plot_id"])
        ref = task["references"][0]["grounding"]
        code, h = ref["rule"], ref["passage"]
        check(ref["decision_id"] == str(decision) and record["selected"].get(code) == h)
        check(ref["release"] == result["release"] and m["docs"][h]["code"] == code)
        passage = one(
            c,
            """SELECT passage,version,model FROM rag_eval.passages
            WHERE release=:r AND hash=:h AND NOT EXISTS(SELECT FROM rag_eval.revocations WHERE hash=:h)""",
            r=result["release"],
            h=h,
        )
        if not passage:
            d.conflict()
        check(
            hash_text(passage["passage"]) == h
            and passage["model"] == m["model"]
            and passage["version"] == ref["version"] == m["docs"][h]["version"]
        )
        rule = m["rules"][code]
        pid = task["plot_id"]
        check(pid in plots and levels.get(pid) in ("CRITICAL", "HIGH", "MODERATE"))
        plot = plots[pid]
        check(
            rule["decision"] == "simulation"
            and not rule["prerequisites"]
            and h in rule["evidence_sha256"]
        )
        check(rule["reviewed_on"] <= now.date().isoformat() <= rule["valid_until"])
        check(rule["crop"] == plot["crop"] and rule["stage"] == plot["growth_stage"])
        check(all(rule[k] == location[k] for k in ("state", "district")))
        check(set(rule["required_signals"]) <= signals <= set(rule["allowed_signals"]))
        check(rule["min_c"] <= min(temperatures) and max(temperatures) <= rule["max_c"])
        for field in ("variety", "soil_type"):
            check(not rule.get(field) or rule[field] == plot.get(field))
        age = (
            (now.date() - date.fromisoformat(str(plot["sowing_date"]))).days
            if plot.get("sowing_date")
            else None
        )
        check(age is None or age >= 0)
        check(
            rule.get("min_age_days") is None
            or age is not None
            and age >= rule["min_age_days"]
        )
        check(
            rule.get("max_age_days") is None
            or age is not None
            and age <= rule["max_age_days"]
        )
        check(task["action"] == rule["action"][source["language"]])
        check(
            task["task_id"] == str(uuid5(iid, f"{pid}/{code}"))
            and task["task_id"] not in live["retired"]
        )
        check(not set(rule["equipment"]).intersection(limits["exclude_equipment"]))
        check(task["task_id"] not in {t["task_id"] for t in limits["excluded_tasks"]})
        check(task["task_id"] not in source["expired_task_ids"])
        need, minutes = requirements(rule, plot["area_acres"])
        check(set(need) == set(task["required_resources"]))
        end = instant(task["deadline"])
        start = end - timedelta(minutes=minutes)
        check(cursor <= start < end <= cutoff)
        cursor = end
        for k, v in need.items():
            if k == "pump_available":
                check(stock.get(k) is True and task["required_resources"][k] is True)
                continue
            check(
                Decimal(str(task["required_resources"][k])) == v
                and stock.get(k) is not None
            )
            if k == "electricity_hours":
                check(
                    any(
                        instant(w["start"]) <= start and instant(w["end"]) >= end
                        for w in live["power"]
                    )
                )
            totals[k] = (
                max(totals.get(k, 0), v) if k == "workers" else totals.get(k, 0) + v
            )
            check(totals[k] <= Decimal(str(stock[k])))
    cost = totals.get("budget_inr", 0)
    check(
        plan["estimated_cost_inr"] is not None
        and Decimal(str(plan["estimated_cost_inr"])) == cost
    )
    check(
        limits["cost_below_inr"] is None
        or cost < Decimal(str(limits["cost_below_inr"]))
    )
    query(
        c,
        "INSERT INTO pilot_publications VALUES(:i,:v,:d,:e)",
        i=iid,
        v=plan["version"],
        d=decision,
        e=event,
    )
