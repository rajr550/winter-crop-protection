from datetime import date, timedelta
from typing import Literal

from pydantic import AwareDatetime, Field, StrictBool, TypeAdapter

from .contracts import ID, Quantity, Resources, Revision, Write, now, uid


class Evidence(Write):
    source: str = Field(min_length=1, max_length=300)
    district: str
    state: str
    crop: str
    stage: str
    published: date
    action: str = Field(min_length=1, max_length=500)
    reviewed: StrictBool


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
    plots = {p["plot_id"]: p for p in snapshot["plots"]}
    old = snapshot["previous_tasks"]
    finished = [t for t in old if t["status"] != "PENDING"]
    used = {t["task_id"] for t in finished}
    known = {(t["plot_id"], t["action"]): t["task_id"] for t in old}
    prior_ids = set(known.values())
    caps = snapshot["resources"]["resources"]
    total = {}
    end = TypeAdapter(AwareDatetime).validate_python(snapshot["risk"]["expected_end"])
    for task in proposed.tasks:
        plot = plots[task.plot_id]
        identity = task.plot_id, task.action
        if task.task_id in used or (
            (identity in known or task.task_id in prior_ids) and known.get(identity) != task.task_id
        ):
            raise ValueError("duplicate or reassigned task")
        if task.status != "PENDING" or not now() < task.deadline <= end:
            raise ValueError("invalid task deadline")
        used.add(task.task_id)
        known[identity] = task.task_id
        for ref in task.references:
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
                total[k] = total.get(k, 0) + v
                if total[k] > caps.get(k, -1):
                    raise ValueError("over capacity")
    if proposed.estimated_cost_inr and proposed.estimated_cost_inr > caps.get("budget_inr", -1):
        raise ValueError("over budget")
    body = proposed.model_dump(mode="json")
    for task, record in zip(proposed.tasks, body["tasks"]):
        record["required_resources"] = task.required_resources.values_dict()
    body["tasks"] = finished + sorted(body["tasks"], key=lambda t: t["priority"])
    return body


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
            return dict(due_at=due.isoformat(), reason="CHECK_PENDING_TASKS")
