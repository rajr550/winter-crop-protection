from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid5

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    TypeAdapter,
    model_validator,
)


def canonical(value):
    if str(UUID(value)) != value:
        raise ValueError("canonical UUID required")
    return value


# Only worker domain decisions use scenario time. JWTs and leases stay real.
scenario_clock = ContextVar("scenario_clock", default=None)


def now():
    clock = scenario_clock.get()
    return clock() if clock else datetime.now(timezone.utc)


def uid(seed, name):
    return str(uuid5(UUID(seed), name))


ID = Annotated[str, AfterValidator(canonical)]
Level = Literal["UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL"]
Lang = Literal["en", "hi", "mr"]
Quantity = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
Resource = Literal[
    "pump_available",
    "water_litres",
    "workers",
    "budget_inr",
    "electricity_hours",
    "protective_cover_acres",
]
Revision = Annotated[StrictInt, Field(ge=1)]


class Write(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Resources(Write):
    pump_available: StrictBool | None = None
    water_litres: Quantity | None = None
    workers: Annotated[StrictInt, Field(ge=0)] | None = None
    budget_inr: Quantity | None = None
    electricity_hours: Quantity | None = None
    protective_cover_acres: Quantity | None = None

    @model_validator(mode="after")
    def supplied(self):
        if any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("null resource")
        return self

    def values_dict(self):
        return self.model_dump(exclude_none=True)


class Event(BaseModel):
    schema_version: Literal["1.0"]
    event_id: ID
    event_type: Literal[
        "FROST_DETECTED",
        "FROST_ESCALATED",
        "FORECAST_UPDATED",
        "FROST_RESOLVED",
        "USER_MESSAGE",
        "RESOURCE_UPDATED",
        "FOLLOWUP_DUE",
    ]
    farmer_id: ID
    farm_id: ID
    incident_id: ID | None
    conversation_id: ID
    assessment_id: ID | None
    severity: Level | None
    affected_plots: list[ID]
    timestamp: AwareDatetime
    sequence: Revision
    payload: dict

    @model_validator(mode="after")
    def valid_payload(self):
        if self.event_type not in ("USER_MESSAGE", "RESOURCE_UPDATED") and not self.incident_id:
            raise ValueError("missing incident")
        required = {
            "USER_MESSAGE": {"message_id": ID},
            "FROST_ESCALATED": {"revision": Revision, "previous_severity": Level},
            "FROST_RESOLVED": {"revision": Revision, "reason": str},
            "RESOURCE_UPDATED": {"resource_version": Revision, "changed_fields": list[str]},
            "FOLLOWUP_DUE": {"followup_id": ID, "due_at": AwareDatetime},
        }.get(self.event_type, {"revision": Revision})
        for field, kind in required.items():
            TypeAdapter(kind).validate_python(self.payload.get(field))
        if self.event_type == "FORECAST_UPDATED" and not self.assessment_id:
            raise ValueError("missing assessment")
        return self


class Incoming(Write):
    type: Literal["USER_MESSAGE", "CONFIRMATION_RESPONSE"]
    message_id: ID
    conversation_id: ID
    incident_id: ID | None
    content: Annotated[str, Field(min_length=1, max_length=2000)] | None = None
    language: Lang | None = None
    attachments: list = Field(default_factory=list, max_length=0)
    confirmation_id: ID | None = None
    accepted: StrictBool | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.type == "USER_MESSAGE":
            if (
                not self.language
                or not (self.content or "").strip()
                or self.confirmation_id
                or self.accepted is not None
            ):
                raise ValueError("invalid turn")
        elif not self.confirmation_id or self.accepted is None or self.content is not None:
            raise ValueError("invalid response")
        return self


class Decision(Write):
    intent: Literal[
        "weather",
        "risk",
        "resources",
        "change",
        "plan",
        "guidance",
        "help",
        "replan",
        "preview",
        "explain",
        "clarify",
        "reset",
        "answer",
    ]
    style: Literal["en", "hi", "mr", "hinglish"] | None = None
    topic: Literal["general", "water", "covers", "equipment", "timing", "priority"] = "general"
    change: Resources = Field(default_factory=Resources)
    workers_delta: Annotated[StrictInt, Field(ge=-100000, le=100000)] = 0
    available_minutes: Annotated[StrictInt, Field(ge=1, le=10080)] | None = None
    cheaper: StrictBool = False
    feedback: Literal["failed", "rejected", "infeasible", "missed"] | None = None
    task_number: Revision | None = None
    equipment_down: (
        Literal["sprayer", "tractor", "heater", "generator", "irrigation_line", "pump"] | None
    ) = None

    @model_validator(mode="after")
    def consistent(self):
        has_values = bool(self.change.model_fields_set or self.workers_delta)
        if self.workers_delta and self.change.workers is not None:
            raise ValueError("conflicting worker counts")
        if (has_values and self.intent not in ("change", "preview")) or (
            self.intent == "change" and not has_values
        ):
            raise ValueError("values require an explicit report or preview")
        if (
            self.available_minutes or self.cheaper or self.feedback or self.equipment_down
        ) and self.intent not in ("change", "preview", "replan"):
            raise ValueError("limits require a planning intent")
        if self.task_number and not (self.feedback or self.intent == "explain"):
            raise ValueError("task number needs a reason")
        return self
