"""Contract & data sync checks: shared fixtures must match Python models and catalog output."""

import json
from pathlib import Path

import pytest

from kohracall.catalog import DATA_DIR, get_train_catalog
from kohracall.models import BriefingRequest, BriefingResult, TrainCatalog

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "contract" / "fixtures"
TOP_DATA = REPO_ROOT / "data"


@pytest.mark.parametrize("name", ["briefing-red.json", "briefing-running.json"])
def test_fixture_matches_model(name: str):
    BriefingResult.model_validate(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def test_trains_fixture_matches_catalog():
    fixture_payload = json.loads((FIXTURES / "trains.json").read_text(encoding="utf-8"))
    parsed = TrainCatalog.model_validate(fixture_payload)
    live_catalog = get_train_catalog()
    assert live_catalog.model_dump(by_alias=True) == parsed.model_dump(by_alias=True)


def test_top_level_data_mirrors_bundled_data():
    for rel in [
        "trains.json",
        "corridors.json",
        "scenarios/kanpur-fog-night.json",
        "scenarios/rajdhani-corridor-fog.json",
        "scenarios/shiv-ganga-amber.json",
    ]:
        assert json.loads((TOP_DATA / rel).read_text(encoding="utf-8")) == json.loads(
            (DATA_DIR / rel).read_text(encoding="utf-8")
        ), f"Out of sync: data/{rel} vs backend/kohracall/data/{rel}"


def test_request_round_trip():
    body = {
        "mode": "scenario",
        "scenarioId": "kanpur-fog-night",
        "legs": [{"trainNo": "12417", "from": "PRYJ", "to": "NDLS", "date": "2026-12-18"}],
        "pickup": {"travelMinutes": 40},
    }
    req = BriefingRequest.model_validate(body)
    assert req.legs[0].from_ == "PRYJ"
    assert req.model_dump(by_alias=True, exclude_none=True) == body
