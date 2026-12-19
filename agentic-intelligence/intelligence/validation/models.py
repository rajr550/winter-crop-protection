"""Member 2 snapshot and the local, version-controlled catalogue format."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field,
    StrictBool, StrictInt, model_validator,
)


def canonical(value):
    if str(UUID(value)) != value:
        raise ValueError("canonical UUID required")
    return value


ID = Annotated[str, AfterValidator(canonical)]
Text = Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]
Amount = Annotated[float, Field(strict=True, ge=0, le=1e12)]
Count = Annotated[StrictInt, Field(ge=0, le=10**9)]
Temperature = Annotated[float, Field(strict=True, ge=-100, le=80)]
Equipment = Literal["tractor", "sprayer", "heater", "generator", "irrigation_line", "pump"]
Level = Literal["UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL"]
Topic = Literal["general", "water", "covers", "equipment", "priority", "timing"]


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Plot(Closed):
    plot_id: ID
    crop: Text | None = None
    growth_stage: Text | None = None
    area_acres: Amount | None = None
    variety: Text | None = None
    soil_type: Text | None = None
    sowing_date: date | None = None


class Location(Closed):
    district: str | None = None
    state: str | None = None


class Resources(Closed):
    workers: Count | None = None
    pump_available: StrictBool | None = None
    budget_inr: Amount | None = None
    water_litres: Amount | None = None
    electricity_hours: Amount | None = None
    protective_cover_acres: Amount | None = None


class Stock(BaseModel):
    farm_id: ID
    version: Annotated[StrictInt, Field(gt=0)]
    resources: Resources
    additional_constraints: list = []


class Conditions(BaseModel):
    temperature_c: Temperature | None = None


class Hour(Conditions):
    time: AwareDatetime


class Signals(BaseModel):
    farm_id: ID
    hazards: list[Text] = []
    change_codes: list[Text] = []


class Weather(Signals):
    stale: StrictBool = True
    updated_at: AwareDatetime | None = None
    source: Text | None = None
    current: Conditions | None = None
    hourly_forecast: list[Hour] = Field(default=[], max_length=336)


class Assessment(BaseModel):
    plot_id: ID
    risk_level: Level


class Risk(Signals):
    assessment_id: ID
    severity: Level
    hazard_type: Text = "FROST"
    expected_start: AwareDatetime | None = None
    expected_end: AwareDatetime | None = None
    plot_assessments: list[Assessment]


class Identity(BaseModel):
    task_id: ID
    plot_id: ID
    action: Text


class OldTask(Identity):
    status: Literal["PENDING", "COMPLETED", "INFEASIBLE", "FAILED", "MISSED", "REJECTED", "EXPIRED"]
    deadline: AwareDatetime | None = None


class Block(Identity):
    reason: Literal["failed", "rejected", "infeasible", "missed"]


class Limits(Closed):
    finish_by: AwareDatetime | None = None
    cost_below_inr: Amount | None = None
    exclude_equipment: list[Equipment] = []
    excluded_tasks: list[Block] = []

    @model_validator(mode="after")
    def explicit_limits(self):
        if any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError("omit unset constraints")
        return self


class PowerWindow(Closed):
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end:
            raise ValueError("Empty supply interval")
        return self


class Publication(Closed):
    """Optional v1 extension. S1 rechecks every value against its own records."""
    protocol: Literal["pilot-1"]
    event_id: ID
    incident_id: ID
    expected_version: Count
    power: list[PowerWindow]
    retired: list[ID]


class Snapshot(Closed):
    publication: Publication | None = None
    mode: Literal["guidance", "plan"]
    language: Literal["en", "hi", "mr"]
    preview: StrictBool = False
    topic: Topic = "general"
    constraints: Limits = Field(default_factory=Limits)
    expired_task_ids: list[ID] = []
    change_codes: list[Text] = []
    plots: list[Plot] = Field(max_length=100)
    location: Location
    resources: Stock
    risk: Risk
    weather: Weather | None
    previous_tasks: list[OldTask] = []

    @model_validator(mode="after")
    def unique(self):
        for rows, key in [(self.plots, "plot_id"), (self.risk.plot_assessments, "plot_id"),
                          (self.previous_tasks, "task_id")]:
            if len(rows) != len({getattr(r, key) for r in rows}):
                raise ValueError("duplicate identifier")
        return self


class Translations(Closed):
    en: Text
    hi: Text
    mr: Text


class Rule(Closed):
    """Single self-contained pre-onset operation with all prerequisites declared."""
    code: Annotated[str, Field(pattern="^[a-z0-9_-]{1,48}$")]
    state: Text
    district: Text
    crop: Text
    stage: Text
    variety: Text | None = None
    soil_type: Text | None = None
    min_age_days: Count | None = None
    max_age_days: Count | None = None
    source: Annotated[Text, Field(max_length=300)]
    section: Text
    title: Text
    published: date
    valid_until: date
    decision: Literal["approved", "simulation", "pending", "rejected"]
    reviewer: Text
    reviewed_on: date
    basis: Text
    topics: list[Topic]
    allowed_signals: list[Text]
    required_signals: list[Text] = []
    min_c: Temperature
    max_c: Temperature
    action: Translations
    # Optional in local mode. Cloud retrieval only admits reviewer-pinned excerpts.
    evidence_sha256: list[Annotated[str, Field(pattern="^[0-9a-f]{64}$")]] = Field(
        default=[], max_length=8
    )
    evidence_reason: Translations | None = None
    aliases: list[Text] = []
    equipment: list[Equipment]
    workers: Annotated[Count, Field(gt=0)]
    setup_travel_min: Count
    minutes_per_acre: Annotated[Amount, Field(gt=0)]
    litres_per_acre: Amount
    electricity_hours_per_acre: Amount
    covers_per_acre: Amount
    inr_per_acre: Amount
    prerequisites: list[Text]

    @model_validator(mode="after")
    def coherent(self):
        if self.evidence_reason and any(len(t) > 160 for t in self.evidence_reason.model_dump().values()):
            raise ValueError("reviewed rationale exceeds 160 characters")
        if not self.published <= self.reviewed_on <= self.valid_until or self.min_c > self.max_c:
            raise ValueError("invalid validity or temperature range")
        if not set(self.required_signals) <= set(self.allowed_signals):
            raise ValueError("contradictory applicability")
        if self.decision == "approved" and (
            not self.source.startswith("https://") or "simulat" in self.source.lower()
        ):
            raise ValueError("operational source required")
        return self
