from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import shape

from .mutations import Prompt

Language = Literal["hi", "mr", "en"]
Name = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
Lon = Annotated[float, Field(ge=-180, le=180)]
Lat = Annotated[float, Field(ge=-90, le=90)]
Area = Annotated[float, Field(gt=0)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Location(Model):
    village: Name
    district: Name
    state: Name
    latitude: Lat
    longitude: Lon


class Profile(Model):
    name: Name
    preferred_language: Language
    location: Location


class Polygon(Model):
    type: Literal["Polygon"]
    coordinates: list[list[tuple[Lon, Lat]]]

    @model_validator(mode="after")
    def topology(self):
        # Shapely would silently close an open ring.
        if (
            not self.coordinates
            or any(len(r) < 4 or r[0] != r[-1] for r in self.coordinates)
            or not shape(self.model_dump()).is_valid
        ):
            raise ValueError("Invalid polygon")
        return self


class Plot(Model):
    area_acres: Area
    crop: Name
    variety: Name | None = None
    growth_stage: Name | None = None
    sowing_date: date | None = None
    soil_type: Name | None = None
    boundary: Polygon | None = None


class Farm(Model):
    total_area_acres: Area
    location: Location | None = None
    plots: list[Plot] = Field(min_length=1)


class Turn(Model):
    type: Literal["USER_MESSAGE"]
    message_id: UUID
    conversation_id: UUID
    incident_id: UUID
    language: Language
    content: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    attachments: list = Field(max_length=0)


class Reply(Model):
    type: Literal["AGENT_MESSAGE"]
    conversation_id: UUID
    message_id: UUID
    seq: int = Field(gt=0)
    language: Language
    content: str = Field(min_length=1, max_length=8000)
    suggested_replies: list
    actions: list
    references: list
    plan_id: UUID | None = None
    plan_version: int | None = None


class AgentStatus(Model):
    type: Literal["AGENT_STATUS"]
    conversation_id: UUID
    message_id: UUID
    stage: Literal[
        "CHECKING_WEATHER", "CHECKING_RESOURCES", "PLANNING", "SEARCHING_GUIDANCE"
    ]


class AgentChunk(Model):
    type: Literal["AGENT_CHUNK"]
    conversation_id: UUID
    message_id: UUID
    index: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=2000)


class Callback(Model):
    delivery_id: UUID
    farmer_id: UUID
    frame: Reply | Prompt | AgentStatus | AgentChunk


class Event(Model):
    schema_version: Literal["1.0"]
    event_id: UUID
    event_type: Literal[
        "FROST_DETECTED",
        "USER_MESSAGE",
        "FROST_ESCALATED",
        "FORECAST_UPDATED",
        "FROST_RESOLVED",
        "FOLLOWUP_DUE",
        "RESOURCE_UPDATED",
    ]
    farmer_id: UUID
    farm_id: UUID
    incident_id: UUID | None
    conversation_id: UUID
    assessment_id: UUID | None
    severity: Literal["UNKNOWN", "LOW", "MODERATE", "HIGH", "CRITICAL"] | None
    affected_plots: list[UUID]
    timestamp: str
    sequence: int = Field(gt=0)
    payload: dict


class PushKeys(Model):
    p256dh: Name
    auth: Name


class Subscription(Model):
    endpoint: str = Field(pattern=r"^https://[^/\s]+/\S+$", max_length=2048)
    keys: PushKeys


class Empty(Model):
    pass
