from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid5

from pydantic import AwareDatetime, Field, StrictBool, TypeAdapter

from .constraints import validate_constraints
from .contracts import ID, Quantity, Resources, Revision, Write, now, uid


class Citation(Write):
    decision_id: ID
    release: str = Field(pattern="^[0-9a-f]{64}$")
    passage: str = Field(pattern="^[0-9a-f]{64}$")
    rule: str = Field(pattern="^[a-z0-9_-]{1,48}$")
    version: str = Field(min_length=1, max_length=120)
    environment: Literal["SIMULATION"]


class Evidence(Write):
    grounding: Citation | None = None
    source: str = Field(min_length=1, max_length=300)
    district: str
    state: str
    crop: str
    stage: str
    published: date
    action: str = Field(min_length=1, max_length=500)
    reviewed: StrictBool
    equipment: (
        list[Literal["sprayer", "tractor", "heater", "generator", "irrigation_line", "pump"]] | None
    ) = None


class Task(Write):
    task_id: ID
    plot_id: ID
    priority: Revision
    action: str = Field(min_length=1, max_length=500)
    status: Literal["PENDING"]
    deadline: AwareDatetime
    required_resources: Resources
    reason: str = Field(min_length=1, max_length=500)
    references: list[Evidence] = Field(min_length=1, max_length=10)


class Proposal(Write):
    tasks: list[Task] = Field(min_length=1, max_length=50)
    estimated_cost_inr: Quantity | None
    remaining_risks: list[str]


def validate(raw, snapshot):
    proposed = Proposal.model_validate(raw)
    validate_constraints(proposed, snapshot)
    plots = {p["plot_id"]: p for p in snapshot["plots"]}
    old = snapshot["previous_tasks"]
    finished = [t for t in old if t["status"] != "PENDING"]
    used = {t["task_id"] for t in finished}
    known = {(t["plot_id"], t["action"]): t["task_id"] for t in old}
    prior_ids = set(known.values())
    caps = snapshot["resources"]["resources"]
    total = {}
    priorities = set()
    risk = snapshot["risk"]
    end = TypeAdapter(AwareDatetime).validate_python(risk["expected_end"])
    onset = TypeAdapter(AwareDatetime).validate_python(risk["expected_start"])
    if onset >= end:
        raise ValueError("invalid risk window")
    for task in proposed.tasks:
        plot = plots[task.plot_id]
        if task.priority in priorities:
            raise ValueError("ambiguous task priority")
        priorities.add(task.priority)
        identity = task.plot_id, task.action
        if snapshot.get("publication"):
            binding = task.references[0].grounding
            if not binding or task.task_id != str(
                uuid5(
                    UUID(snapshot["publication"]["incident_id"]), f"{task.plot_id}/{binding.rule}"
                )
            ):
                raise ValueError("Unbound work")
            if task.task_id in used or task.task_id in snapshot["publication"]["retired"]:
                raise ValueError("Retired task")
        elif task.task_id in used or (
            (identity in known or task.task_id in prior_ids) and known.get(identity) != task.task_id
        ):
            raise ValueError("duplicate or reassigned task")
        if task.status != "PENDING" or not now() < task.deadline <= onset:
            raise ValueError("invalid task deadline")
        used.add(task.task_id)
        known[identity] = task.task_id
        for ref in task.references:
            if (
                "SIMULATION" in ref.source.upper()
                and snapshot.get("weather", {}).get("source") != "SIMULATION"
            ):
                raise ValueError("simulation evidence outside test weather")
            if (
                ref.equipment
                and "pump" in ref.equipment
                and not task.required_resources.pump_available
            ):
                raise ValueError("undeclared pump dependency")
            if (
                not ref.reviewed
                or not ref.source.strip()
                or ref.published > now().date()
                or ref.action != task.action
                or ref.crop != plot["crop"]
                or not plot["growth_stage"]
                or ref.stage != plot["growth_stage"]
                or ref.district != snapshot["location"]["district"]
                or ref.state != snapshot["location"]["state"]
            ):
                raise ValueError("unsupported guidance")
        for k, v in task.required_resources.values_dict().items():
            if k == "pump_available":
                if v and caps.get(k) is not True:
                    raise ValueError("no pump")
            else:
                # Match the advisor's decimal quantities even at exact capacity.
                if k == "workers" and snapshot.get("publication"):
                    total[k] = max(total.get(k, 0), Decimal(str(v)))
                else:
                    total[k] = total.get(k, 0) + Decimal(str(v))
                if caps.get(k) is None or total[k] > Decimal(str(caps[k])):
                    raise ValueError("over capacity")
    if proposed.estimated_cost_inr and proposed.estimated_cost_inr > caps.get("budget_inr", -1):
        raise ValueError("over budget")
    if total.get("budget_inr", 0) > Decimal(str(proposed.estimated_cost_inr or 0)):
        raise ValueError("understated cost")
    body = proposed.model_dump(mode="json", exclude_none=True)
    body["estimated_cost_inr"] = proposed.estimated_cost_inr
    for task, record in zip(proposed.tasks, body["tasks"]):
        record["required_resources"] = task.required_resources.values_dict()
    body["tasks"] = finished + sorted(body["tasks"], key=lambda t: t["priority"])
    return body


def select(raw, snapshot):
    """Prefer coverage of higher risks, then lower cost, across reviewed alternatives."""
    candidates = raw.get("options") if isinstance(raw, dict) and set(raw) == {"options"} else [raw]
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= 20:
        raise ValueError("expected up to 20 options")
    levels = {p["plot_id"]: p["risk_level"] for p in snapshot["risk"]["plot_assessments"]}

    def rank(body):
        plots = {t["plot_id"] for t in body["tasks"] if t["status"] == "PENDING"}
        counts = [
            sum(levels[p] == level for p in plots) for level in ("CRITICAL", "HIGH", "MODERATE")
        ]
        price = body["estimated_cost_inr"]
        return (*counts, -price if price is not None else float("-inf"))

    valid = []
    for candidate in candidates:
        try:
            valid.append(validate(candidate, snapshot))
        except (ValueError, KeyError, TypeError):
            continue
    if not valid:
        raise ValueError("no supported option")
    return max(valid, key=rank)


def build(e, snapshot, old, proposal):
    version = old["version"] if old else 0
    return dict(
        proposal,
        plan_id=old["plan_id"] if old else uid(e.incident_id, "plan"),
        incident_id=e.incident_id,
        expected_version=version,
        status="ACTIVE",
        assessment_id=snapshot["risk"]["assessment_id"],
        resource_version=snapshot["resources"]["version"],
    )


def reminder(plan, timestamp):
    deadlines = [
        TypeAdapter(AwareDatetime).validate_python(t["deadline"])
        for t in plan["tasks"]
        if t["status"] == "PENDING"
    ]
    if deadlines:
        due = min(deadlines) - timedelta(minutes=30)
        if due > max(now(), timestamp) + timedelta(minutes=1):
            return dict(due_at=due.isoformat(), reason="TASK_REMINDER")
