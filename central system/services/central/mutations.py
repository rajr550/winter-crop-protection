"""Strict v1 write shapes. Preserve the difference between absent and zero."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

Amount = Annotated[float, Field(strict=True, ge=0)]
Positive = Annotated[StrictInt, Field(gt=0)]


class Write(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Change(Write):
    water_litres: Amount | None = None
    workers: Annotated[StrictInt, Field(ge=0)] | None = None
    budget_inr: Amount | None = None
    electricity_hours: Amount | None = None
    protective_cover_acres: Amount | None = None
    pump_available: StrictBool | None = None

    @model_validator(mode="after")
    def actual_fields(self):
        keys = self.model_fields_set & Change.model_fields.keys()
        if not keys or any(getattr(self, k) is None for k in keys):
            raise ValueError("Supply known changes")
        return self


class Patch(Change):
    resource_version: Positive
    source: Literal["farmer_confirmed"] | None = None
    confirmation_id: UUID | None = None


class Prompt(Write):
    type: Literal["CONFIRMATION_REQUEST"]
    message_id: UUID
    conversation_id: UUID
    seq: Positive
    confirmation_id: UUID
    content: str = Field(min_length=1, max_length=2000)
    change: Change
    resource_version: Positive
    expires_at: AwareDatetime


class Decision(Write):
    type: Literal["CONFIRMATION_RESPONSE"]
    message_id: UUID
    conversation_id: UUID
    incident_id: UUID
    confirmation_id: UUID
    accepted: StrictBool


class Task(Write):
    task_id: UUID
    plot_id: UUID
    priority: Positive
    action: str
    status: Literal["PENDING", "COMPLETED", "INFEASIBLE"]
    deadline: AwareDatetime
    # Workers must round-trip as an integer for the strict S2A validator.
    required_resources: dict[
        str, Annotated[StrictInt, Field(ge=0)] | Amount | StrictBool
    ]
    reason: str
    references: list


class Proposal(Write):
    plan_id: UUID
    incident_id: UUID
    expected_version: Annotated[StrictInt, Field(ge=0)]
    resource_version: Positive
    assessment_id: UUID
    status: Literal["ACTIVE"]
    tasks: list[Task] = Field(min_length=1, max_length=100)
    estimated_cost_inr: Amount | None
    remaining_risks: list[str]


class Progress(Write):
    plan_version: Positive
    status: Literal["COMPLETED", "INFEASIBLE"]


class Reminder(Write):
    due_at: AwareDatetime
    reason: Literal["NO_REPLY", "CHECK_PROGRESS", "TASK_REMINDER"]
