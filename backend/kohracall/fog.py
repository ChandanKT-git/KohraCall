"""Station visibility from Open-Meteo, cached in DynamoDB, with scenario overrides.

TODO(backend): implement fetch + cache + fallback.
"""

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"


def station_visibility(station_code: str, at_iso: str, scenario_id: str | None = None) -> float:
    """Visibility in metres at a station for the hour containing at_iso."""
    raise NotImplementedError
