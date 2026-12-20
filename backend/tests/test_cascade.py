"""Unit tests for the deterministic delay cascade engine and curated scenarios."""

import json
from pathlib import Path

import pytest

from kohracall.cascade import (
    connection_risk,
    evaluate_trip,
    predict_arrival,
    segment_penalty,
    verdict,
)
from kohracall.catalog import get_scenario
from kohracall.models import BriefingRequest

FIXTURES = Path(__file__).resolve().parents[2] / "contract" / "fixtures"


def test_segment_penalty_thresholds():
    # Clear (>500 m): no cap
    assert segment_penalty(120.0, 110.0, 800.0) == 0.0
    # Moderate fog (<500 m -> 100 km/h cap): 100 km at 120 km/h normal => 60m vs 50m = +10m
    assert segment_penalty(100.0, 120.0, 350.0) == pytest.approx(10.0)
    # Dense fog (<200 m -> 75 km/h cap): 150 km at 100 km/h normal => 120m vs 90m = +30m
    assert segment_penalty(150.0, 100.0, 120.0) == pytest.approx(30.0)
    # Very dense fog (<50 m -> 60 km/h cap): 120 km at 90 km/h normal => 120m vs 80m = +40m
    assert segment_penalty(120.0, 90.0, 40.0) == pytest.approx(40.0)
    # Normal speed slower than cap: no penalty
    assert segment_penalty(50.0, 55.0, 40.0) == 0.0


def test_clear_corridor_produces_green():
    req = BriefingRequest.model_validate(
        {
            "mode": "custom",
            "legs": [
                {"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"},
                {"trainNo": "12011", "from": "NDLS", "to": "CDG", "date": "2026-12-19"},
            ],
            "pickup": {"travelMinutes": 40},
        }
    )
    clear_fog = {code: 2500.0 for code in ["CNB", "ETW", "TDL", "ALJN", "GZB", "NDLS"]}
    out = evaluate_trip(req, fog_by_station=clear_fog, reports=[])
    assert out.verdict.level == "GREEN"
    assert out.verdict.delay_minutes == 0
    # Clear-corridor readings above the 2000 m fallback must still report the real minimum.
    assert out.primary.worst_visibility_m == 2500.0
    assert out.verdict.scheduled_arrival == "2026-12-19T05:55:00+05:30"
    assert out.verdict.predicted_arrival == "2026-12-19T05:55:00+05:30"
    assert out.verdict.connection is not None
    # 05:55 -> 07:40 is 105 min gap - 20 min transfer = 85 min usable buffer => LOW risk
    assert out.verdict.connection.buffer_minutes == 85
    assert out.verdict.connection.risk == "LOW"


def test_kanpur_fog_night_scenario_matches_red_fixture():
    sc = get_scenario("kanpur-fog-night")
    req = BriefingRequest(
        mode="scenario",
        scenario_id=sc.id,
        legs=sc.legs,
        pickup={"travelMinutes": sc.default_pickup_minutes},
    )
    out = evaluate_trip(req)
    assert out.verdict.level == "RED"
    assert out.verdict.delay_minutes == 135
    assert out.verdict.scheduled_arrival == "2026-12-19T07:00:00+05:30"
    assert out.verdict.predicted_arrival == "2026-12-19T09:15:00+05:30"
    assert out.verdict.connection is not None
    assert out.verdict.connection.risk == "HIGH"
    assert out.verdict.connection.buffer_minutes == -115

    # Ensure deterministic numbers match contract/fixtures/briefing-red.json verbatim
    fixture = json.loads((FIXTURES / "briefing-red.json").read_text(encoding="utf-8"))
    assert out.verdict.model_dump(by_alias=True) == fixture["verdict"]


def test_shiv_ganga_scenario_produces_amber():
    sc = get_scenario("shiv-ganga-amber")
    req = BriefingRequest(
        mode="scenario",
        scenario_id=sc.id,
        legs=sc.legs,
        pickup={"travelMinutes": sc.default_pickup_minutes},
    )
    out = evaluate_trip(req)
    assert out.verdict.level == "AMBER"
    assert 30 <= out.verdict.delay_minutes < 120
    assert out.verdict.connection is None


def test_rajdhani_corridor_fog_scenario_produces_red():
    sc = get_scenario("rajdhani-corridor-fog")
    req = BriefingRequest(
        mode="scenario",
        scenario_id=sc.id,
        legs=sc.legs,
        pickup={"travelMinutes": sc.default_pickup_minutes},
    )
    out = evaluate_trip(req)
    assert out.verdict.level == "RED"
    assert out.verdict.connection is not None
    assert out.verdict.connection.risk == "HIGH"


def test_intermediate_day2_boarding_resolves_same_day_arrival():
    # Boarding 12301 at Kanpur Central (dayOffset=1, dep 04:50) on 2026-12-19
    # should resolve NDLS arrival (dayOffset=1, arr 10:05) on 2026-12-19, not 2026-12-20!
    pred = predict_arrival("12301", "CNB", "NDLS", "2026-12-19")
    assert pred.scheduled_departure == "2026-12-19T04:50:00+05:30"
    assert pred.scheduled_arrival == "2026-12-19T10:05:00+05:30"


def test_connection_risk_and_verdict_bands():
    buf_hi, risk_hi = connection_risk("2026-12-19T07:10:00+05:30", "2026-12-19T07:40:00+05:30")
    assert (buf_hi, risk_hi) == (10, "HIGH")
    assert verdict(10, risk_hi) == "RED"

    buf_med, risk_med = connection_risk("2026-12-19T06:45:00+05:30", "2026-12-19T07:40:00+05:30")
    assert (buf_med, risk_med) == (35, "MEDIUM")
    assert verdict(15, risk_med) == "AMBER"

    buf_lo, risk_lo = connection_risk("2026-12-19T06:00:00+05:30", "2026-12-19T07:40:00+05:30")
    assert (buf_lo, risk_lo) == (80, "LOW")
    assert verdict(15, risk_lo) == "GREEN"


def test_invalid_stop_order_raises():
    with pytest.raises(ValueError, match="must precede"):
        predict_arrival("12417", "NDLS", "CNB", "2026-12-18")
