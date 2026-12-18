"""Pydantic mirror of contract/types.ts. Change both together."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Verdict = Literal["GREEN", "AMBER", "RED"]
ConnectionRisk = Literal["LOW", "MEDIUM", "HIGH"]
StepSource = Literal["open-meteo", "scenario", "schedule", "bedrock", "polly"]


class Model(BaseModel):
    """camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class LegInput(Model):
    train_no: str
    from_: str = Field(alias="from")
    to: str
    date: str


class Pickup(Model):
    travel_minutes: int = Field(ge=0, le=600)


class Alert(Model):
    email: str | None = None


class BriefingRequest(Model):
    mode: Literal["scenario", "custom"]
    scenario_id: str | None = None
    legs: list[LegInput] = Field(min_length=1, max_length=2)
    pickup: Pickup | None = None
    alert: Alert | None = None


class BriefingAccepted(Model):
    briefing_id: str


class Step(Model):
    n: int
    kind: Literal["tool", "reasoning", "verdict", "audio"]
    title: str
    detail: str
    source: StepSource | None = None
    ms: int
    at: str


class Connection(Model):
    train_no: str
    buffer_minutes: int
    risk: ConnectionRisk


class VerdictResult(Model):
    level: Verdict
    headline: str
    scheduled_arrival: str
    predicted_arrival: str
    delay_minutes: int
    connection: Connection | None = None
    pickup_advice: str
    confidence: Literal["low", "medium", "high"]


class Script(Model):
    en: str
    hi: str


class BriefingResult(Model):
    id: str
    status: Literal["running", "done", "error"]
    steps: list[Step] = []
    verdict: VerdictResult | None = None
    script: Script | None = None
    audio: Script | None = None
    error: str | None = None


class StopSummary(Model):
    code: str
    name: str


class TrainSummary(Model):
    train_no: str
    name: str
    stops: list[StopSummary]


class ScenarioSummary(Model):
    id: str
    title: str


class TrainCatalog(Model):
    trains: list[TrainSummary]
    scenarios: list[ScenarioSummary]
