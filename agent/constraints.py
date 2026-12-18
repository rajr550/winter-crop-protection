"""Transform farmer reports into scoped limits. Only S1 owns durable farm records."""

from copy import deepcopy
from datetime import timedelta

from pydantic import AwareDatetime, TypeAdapter

from .contracts import Resources, now

timestamp = TypeAdapter(AwareDatetime).validate_python


class Clarify(ValueError):
    pass


def proposed_values(choice, record):
    values = choice.change.values_dict()
    if choice.workers_delta:
        if "workers" not in record:
            raise Clarify("clarify")
        values["workers"] = record["workers"] + choice.workers_delta
        if values["workers"] < 0:
            raise Clarify("clarify")
    return Resources.model_validate(values).values_dict()


def pending(plan):
    return sorted(
        [t for t in (plan or {}).get("tasks", []) if t["status"] == "PENDING"],
        key=lambda t: t["priority"],
    )


def limits_for(choice, plan, prior, at):
    limits = deepcopy(prior)
    if choice.intent == "reset":
        return {}
    if choice.available_minutes:
        limits["finish_by"] = (at + timedelta(minutes=choice.available_minutes)).isoformat()
    if choice.equipment_down:
        limits["exclude_equipment"] = sorted(
            set(limits.get("exclude_equipment", [])) | {choice.equipment_down}
        )
    if choice.cheaper:
        cost = (plan or {}).get("estimated_cost_inr")
        if cost is None or cost <= 0:
            raise Clarify("price_unknown")
        limits["cost_below_inr"] = cost
    if choice.feedback:
        tasks = [
            t
            for t in pending(plan)
            if not choice.task_number or t["priority"] == choice.task_number
        ]
        if len(tasks) != 1:
            raise Clarify("which_task")
        task = tasks[0]
        exclusions = limits.setdefault("excluded_tasks", [])
        if not any(x["task_id"] == task["task_id"] for x in exclusions):
            exclusions.append(
                dict(
                    task_id=task["task_id"],
                    plot_id=task["plot_id"],
                    action=task["action"],
                    reason=choice.feedback,
                )
            )
    return limits


def expired(plan):
    return [t["task_id"] for t in pending(plan) if timestamp(t["deadline"]) <= now()]


def affected_plots(farm, risk):
    levels = {p["plot_id"]: p["risk_level"] for p in risk["plot_assessments"]}
    result = []
    for p in farm["plots"]:
        if levels.get(p["plot_id"]) in ("MODERATE", "HIGH", "CRITICAL"):
            result.append(
                {
                    k: p.get(k)
                    for k in (
                        "plot_id",
                        "area_acres",
                        "crop",
                        "variety",
                        "growth_stage",
                        "sowing_date",
                        "soil_type",
                    )
                }
            )
    if {pid for pid, lvl in levels.items() if lvl in ("MODERATE", "HIGH", "CRITICAL")} != {
        p["plot_id"] for p in result
    }:
        raise Clarify("changed")
    return result


def validate_constraints(proposed, snapshot):
    limits = snapshot.get("constraints", {})
    deadline = timestamp(limits["finish_by"]) if "finish_by" in limits else None
    rejected = limits.get("excluded_tasks", [])
    excluded = set(limits.get("exclude_equipment", []))
    missed = set(snapshot.get("expired_task_ids", []))
    price = proposed.estimated_cost_inr
    if "cost_below_inr" in limits and (price is None or price >= limits["cost_below_inr"]):
        raise ValueError("no saving")
    if price is None and "budget_inr" in snapshot["resources"]["resources"]:
        raise ValueError("cannot verify the budget without a price")
    for t in proposed.tasks:
        if deadline and t.deadline > deadline:
            raise ValueError("outside availability")
        if t.task_id in missed:
            raise ValueError("expired task reused")
        if any(
            t.task_id == x["task_id"]
            or (
                t.plot_id == x["plot_id"]
                and t.action.strip().casefold() == x["action"].strip().casefold()
            )
            for x in rejected
        ):
            raise ValueError("blocked task")
        if excluded and any(
            r.equipment is None or excluded.intersection(r.equipment) for r in t.references
        ):
            raise ValueError("equipment conflict or unknown dependency")


def changes(risk, weather):
    # Only forward signals supplied by S1. No local weather thresholds or event production.
    allowed = {
        "EARLIER_ONSET",
        "TEMPERATURE_DROP",
        "COLD_WAVE",
        "EXTENDED_FROST",
        "RAIN",
        "HEAVY_RAIN",
        "FROST_ESCALATED",
        "FROST",
    }
    items = [risk.get("hazard_type", "FROST")]
    for source in (risk, weather):
        for field in ("change_codes", "hazards"):
            if isinstance(source.get(field), list):
                items.extend(source[field])
    return list(dict.fromkeys(x for x in items if isinstance(x, str) and x in allowed))
