"""Station visibility from Open-Meteo, cached in DynamoDB, with scenario overrides.

Resolution order for a station-hour:
  1. Demo scenario override (``visibilityOverrides``) when ``scenario_id`` is set.
  2. DynamoDB cache (``CORRIDOR#<station> / FOG#<YYYY-MM-DDTHH>``).
  3. Live Open-Meteo hourly ``visibility`` (3.0 s timeout), cached on success.
  4. Clear-air fallback of 2000 m so custom requests never crash.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from kohracall import store
from kohracall.cascade import DEFAULT_CLEAR_VISIBILITY_M
from kohracall.catalog import IST, get_scenario, get_station, get_train, resolve_stop_datetime
from kohracall.models import BriefingRequest, LegInput

logger = logging.getLogger(__name__)

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_TIMEOUT_SECONDS = 3.0
NEAREST_HOUR_TOLERANCE_SECONDS = 3 * 60 * 60


def _parse_ist(at_iso: str) -> datetime:
    """Parse an ISO timestamp; naive values are treated as IST."""
    parsed = datetime.fromisoformat(at_iso)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=IST)
    return parsed.astimezone(IST)


def _scenario_override(station_code: str, scenario_id: str | None) -> float | None:
    if not scenario_id:
        return None
    overrides = {
        code.upper(): float(value)
        for code, value in get_scenario(scenario_id).visibility_overrides.items()
    }
    return overrides.get(station_code.upper())


def _visibility_from_payload(payload: dict[str, Any], at_ist: datetime) -> float | None:
    """Pick the hourly visibility value matching (or nearest to) the target hour."""
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    values = hourly.get("visibility") or []
    if not times or len(times) != len(values):
        return None

    target = at_ist.strftime("%Y-%m-%dT%H:00")
    for time_str, value in zip(times, values):
        if value is None:
            continue
        if str(time_str)[:13] == target[:13]:
            return float(value)

    # Hour not present (e.g. outside the forecast window): use the nearest hour.
    target_naive = at_ist.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    best_value: float | None = None
    best_delta: float | None = None
    for time_str, value in zip(times, values):
        if value is None:
            continue
        try:
            parsed = datetime.fromisoformat(str(time_str))
        except ValueError:
            continue
        delta = abs((parsed - target_naive).total_seconds())
        if best_delta is None or delta < best_delta:
            best_delta = delta
            best_value = float(value)
    if best_delta is None or best_delta > NEAREST_HOUR_TOLERANCE_SECONDS:
        return None
    return best_value


def fetch_open_meteo_visibility(station_code: str, at_ist: datetime) -> float | None:
    """Fetch hourly visibility (metres) for one station from Open-Meteo."""
    station = get_station(station_code)
    response = httpx.get(
        OPEN_METEO_URL,
        params={
            "latitude": station.lat,
            "longitude": station.lon,
            "hourly": "visibility",
            "timezone": "Asia/Kolkata",
        },
        timeout=OPEN_METEO_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return _visibility_from_payload(response.json(), at_ist)


def station_visibility(
    station_code: str,
    at_iso: str,
    scenario_id: str | None = None,
    *,
    force_refresh: bool = False,
) -> float:
    """Visibility in metres at a station for the hour containing at_iso."""
    code = station_code.upper()
    override = _scenario_override(code, scenario_id)
    if override is not None:
        return override

    at_ist = _parse_ist(at_iso)
    hour_iso = at_ist.strftime("%Y-%m-%dT%H:00:00")

    if not force_refresh:
        cached: float | None = None
        try:
            cached = store.get_cached_fog(code, hour_iso)
        except Exception:  # cache is best-effort; never fail a briefing on it
            logger.warning("Fog cache read failed for %s; trying Open-Meteo", code, exc_info=True)
        if cached is not None:
            return float(cached)

    try:
        live = fetch_open_meteo_visibility(code, at_ist)
    except Exception:  # network/parse errors must not break custom trips
        logger.warning(
            "Open-Meteo visibility fetch failed for %s; using clear-air fallback", code,
            exc_info=True,
        )
        return DEFAULT_CLEAR_VISIBILITY_M

    if live is None:
        logger.warning(
            "Open-Meteo returned no visibility for %s at %s; using clear-air fallback",
            code,
            at_ist.isoformat(),
        )
        return DEFAULT_CLEAR_VISIBILITY_M

    try:
        store.put_cached_fog(code, hour_iso, live)
    except Exception:  # cache write is best-effort
        logger.warning("Fog cache write failed for %s", code, exc_info=True)
    return float(live)


def corridor_visibility(
    stations: list[str],
    at_iso: str,
    scenario_id: str | None = None,
) -> dict[str, float]:
    """Visibility for each station code at one reference hour."""
    return {code.upper(): station_visibility(code, at_iso, scenario_id) for code in stations}


def stations_for_legs(legs: list[LegInput]) -> list[str]:
    """Ordered, de-duplicated station codes traversed by the requested legs."""
    codes: list[str] = []
    for leg in legs:
        train = get_train(leg.train_no)
        start = train.stop_index(leg.from_)
        end = train.stop_index(leg.to)
        for stop in train.stops[start : end + 1]:
            if stop.code not in codes:
                codes.append(stop.code)
    return codes


def visibility_for_legs(
    legs: list[LegInput],
    scenario_id: str | None = None,
    *,
    force_refresh: bool = False,
) -> dict[str, float]:
    """Visibility per station at the hour the train is scheduled to pass it."""
    result: dict[str, float] = {}
    for leg in legs:
        train = get_train(leg.train_no)
        start = train.stop_index(leg.from_)
        end = train.stop_index(leg.to)
        boarding = train.stops[start]
        for idx in range(start, end + 1):
            stop = train.stops[idx]
            if stop.code in result:
                continue
            prefer = "arr" if idx == end else "dep"
            when = resolve_stop_datetime(leg.date, boarding, stop, prefer=prefer)
            result[stop.code] = station_visibility(
                stop.code,
                when.isoformat(),
                scenario_id,
                force_refresh=force_refresh,
            )
    return result


def visibility_for_request(
    request: BriefingRequest,
    *,
    force_refresh: bool = False,
) -> dict[str, float]:
    """Visibility map for a briefing request (scenario overrides only in scenario mode)."""
    scenario_id = request.scenario_id if request.mode == "scenario" else None
    return visibility_for_legs(
        request.legs,
        scenario_id=scenario_id,
        force_refresh=force_refresh,
    )
