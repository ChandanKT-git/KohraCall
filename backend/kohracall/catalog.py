"""Curated train timetable, corridor station, and demo scenario loader."""

from __future__ import annotations

import json
from datetime import date as date_cls
from datetime import datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from kohracall.models import (
    LegInput,
    Model,
    ScenarioSummary,
    StopSummary,
    TrainCatalog,
    TrainSummary,
)

IST = ZoneInfo("Asia/Kolkata")
DATA_DIR = Path(__file__).resolve().parent / "data"


class StationInfo(Model):
    code: str
    name: str
    lat: float
    lon: float


class CorridorInfo(Model):
    id: str
    name: str
    stations: list[str]


class TrainStop(Model):
    code: str
    name: str
    km: float
    arr: str | None = None
    dep: str | None = None
    day_offset: int
    halt: bool = True


class TrainSchedule(Model):
    train_no: str
    name: str
    corridor_id: str
    stops: list[TrainStop]

    def stop_index(self, code: str) -> int:
        upper = code.upper()
        for idx, stop in enumerate(self.stops):
            if stop.code == upper:
                return idx
        raise ValueError(f"Station {code} is not on train {self.train_no}")


class UpstreamReport(Model):
    train_no: str
    station: str
    reported_delay_min: int
    at: str
    note: str = ""


class ScenarioData(Model):
    id: str
    title: str
    default_date: str = "2026-12-18"
    default_pickup_minutes: int = 40
    legs: list[LegInput]
    reports: list[UpstreamReport] = Field(default_factory=list)
    visibility_overrides: dict[str, float] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def _load_corridors_raw() -> tuple[dict[str, StationInfo], list[CorridorInfo]]:
    payload = json.loads((DATA_DIR / "corridors.json").read_text(encoding="utf-8"))
    stations = {
        code: StationInfo.model_validate(info) for code, info in payload["stations"].items()
    }
    corridors = [CorridorInfo.model_validate(item) for item in payload["corridors"]]
    return stations, corridors


@lru_cache(maxsize=1)
def _load_trains_raw() -> dict[str, TrainSchedule]:
    payload = json.loads((DATA_DIR / "trains.json").read_text(encoding="utf-8"))
    return {
        item["trainNo"]: TrainSchedule.model_validate(item) for item in payload["trains"]
    }


@lru_cache(maxsize=1)
def _load_scenarios_raw() -> dict[str, ScenarioData]:
    scenarios_dir = DATA_DIR / "scenarios"
    preferred_order = ["kanpur-fog-night", "rajdhani-corridor-fog", "shiv-ganga-amber"]
    loaded: dict[str, ScenarioData] = {}
    files = sorted(scenarios_dir.glob("*.json"))
    for path in files:
        sc = ScenarioData.model_validate(json.loads(path.read_text(encoding="utf-8")))
        loaded[sc.id] = sc
    ordered: dict[str, ScenarioData] = {}
    for key in preferred_order:
        if key in loaded:
            ordered[key] = loaded[key]
    for key, val in loaded.items():
        if key not in ordered:
            ordered[key] = val
    return ordered


def get_station(code: str) -> StationInfo:
    stations, _ = _load_corridors_raw()
    upper = code.upper()
    if upper not in stations:
        raise ValueError(f"Unknown station code: {code}")
    return stations[upper]


def list_stations() -> dict[str, StationInfo]:
    stations, _ = _load_corridors_raw()
    return dict(stations)


def list_corridors() -> list[CorridorInfo]:
    _, corridors = _load_corridors_raw()
    return list(corridors)


def get_train(train_no: str) -> TrainSchedule:
    trains = _load_trains_raw()
    if train_no not in trains:
        raise ValueError(f"Unknown train number: {train_no}")
    return trains[train_no]


def list_trains() -> list[TrainSchedule]:
    return list(_load_trains_raw().values())


def get_scenario(scenario_id: str) -> ScenarioData:
    scenarios = _load_scenarios_raw()
    if scenario_id not in scenarios:
        raise ValueError(f"Unknown scenario id: {scenario_id}")
    return scenarios[scenario_id]


def list_scenarios() -> list[ScenarioData]:
    return list(_load_scenarios_raw().values())


def get_train_catalog() -> TrainCatalog:
    """Public catalog for GET /trains (only passenger halts are shown as selectable stops)."""
    trains = [
        TrainSummary(
            train_no=t.train_no,
            name=t.name,
            stops=[StopSummary(code=s.code, name=s.name) for s in t.stops if s.halt],
        )
        for t in list_trains()
    ]
    scenarios = [ScenarioSummary(id=s.id, title=s.title) for s in list_scenarios()]
    return TrainCatalog(trains=trains, scenarios=scenarios)


def resolve_stop_datetime(
    boarding_date_str: str,
    boarding_stop: TrainStop,
    target_stop: TrainStop,
    prefer: Literal["arr", "dep"] = "arr",
) -> datetime:
    """Resolve an IST-aware datetime for target_stop relative to passenger's boarding date."""
    base_date = date_cls.fromisoformat(boarding_date_str)
    day_delta = target_stop.day_offset - boarding_stop.day_offset
    clock_str = (
        (target_stop.arr or target_stop.dep)
        if prefer == "arr"
        else (target_stop.dep or target_stop.arr)
    )
    if not clock_str:
        raise ValueError(f"Stop {target_stop.code} has neither arrival nor departure time")
    hh, mm = (int(part) for part in clock_str.split(":"))
    target_date = base_date + timedelta(days=day_delta)
    return datetime.combine(target_date, time(hh, mm), tzinfo=IST)
