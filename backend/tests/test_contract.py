"""Contract check: the shared fixtures must parse with the Python models."""

import json
from pathlib import Path

import pytest

from kohracall.models import BriefingRequest, BriefingResult

FIXTURES = Path(__file__).resolve().parents[2] / "contract" / "fixtures"


@pytest.mark.parametrize("name", ["briefing-red.json", "briefing-running.json"])
def test_fixture_matches_model(name):
    BriefingResult.model_validate(json.loads((FIXTURES / name).read_text()))


def test_request_round_trip():
    body = {
        "mode": "scenario",
        "scenarioId": "kanpur-fog-night",
        "legs": [{"trainNo": "12301", "from": "HWH", "to": "NDLS", "date": "2026-12-19"}],
        "pickup": {"travelMinutes": 40},
    }
    req = BriefingRequest.model_validate(body)
    assert req.legs[0].from_ == "HWH"
    assert req.model_dump(by_alias=True, exclude_none=True) == body
