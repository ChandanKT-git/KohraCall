"""Phase 2 tests: DynamoDB single-table store + Open-Meteo fog client.

boto3 is replaced with an in-memory FakeTable (put/get/update/query/scan), and
httpx is monkeypatched, so the suite runs offline and needs no AWS credentials.
"""

from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from botocore.exceptions import ClientError

from kohracall import fog, store
from kohracall.catalog import get_scenario
from kohracall.models import BriefingRequest, Script, Step, VerdictResult

FIXTURES = Path(__file__).resolve().parents[2] / "contract" / "fixtures"
KANPUR_REQUEST = {
    "mode": "scenario",
    "scenarioId": "kanpur-fog-night",
    "legs": [
        {"trainNo": "12417", "from": "PRYJ", "to": "NDLS", "date": "2026-12-18"},
        {"trainNo": "12011", "from": "NDLS", "to": "CDG", "date": "2026-12-19"},
    ],
    "pickup": {"travelMinutes": 40},
}


def _conditional_failure() -> ClientError:
    return ClientError(
        {
            "Error": {
                "Code": "ConditionalCheckFailedException",
                "Message": "The conditional request failed",
            }
        },
        "PutItem",
    )


class FakeTable:
    """Minimal in-memory stand-in for a boto3 DynamoDB Table resource."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}

    @staticmethod
    def _key(item: dict[str, Any]) -> tuple[str, str]:
        return (item["PK"], item["SK"])

    def put_item(
        self,
        Item: dict[str, Any],
        ConditionExpression: str | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
    ) -> None:
        key = self._key(Item)
        if ConditionExpression == "attribute_not_exists(PK)" and key in self.items:
            raise _conditional_failure()
        self.items[key] = copy.deepcopy(Item)

    def get_item(self, Key: dict[str, Any]) -> dict[str, Any]:
        item = self.items.get(self._key(Key))
        return {"Item": copy.deepcopy(item)} if item else {}

    def update_item(
        self,
        Key: dict[str, Any],
        UpdateExpression: str,
        ExpressionAttributeNames: dict[str, str] | None = None,
        ExpressionAttributeValues: dict[str, Any] | None = None,
        ConditionExpression: str | None = None,
    ) -> None:
        key = self._key(Key)
        existing = self.items.get(key)
        if ConditionExpression == "attribute_exists(PK)" and existing is None:
            raise _conditional_failure()

        item = copy.deepcopy(existing) if existing else dict(Key)
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}

        expression = UpdateExpression
        remove_part = ""
        if " REMOVE " in expression:
            expression, remove_part = expression.split(" REMOVE ", 1)
        set_part = expression.strip().removeprefix("SET ")

        for assignment in (part.strip() for part in set_part.split(",") if part.strip()):
            name, value_token = (piece.strip() for piece in assignment.split("=", 1))
            item[names.get(name, name)] = copy.deepcopy(values[value_token])
        for token in (part.strip() for part in remove_part.split(",") if part.strip()):
            item.pop(names.get(token, token), None)
        self.items[key] = item

    def query(
        self,
        KeyConditionExpression: str,
        ExpressionAttributeValues: dict[str, Any],
        ExclusiveStartKey: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pk = ExpressionAttributeValues[":pk"]
        items = [
            copy.deepcopy(item)
            for (item_pk, _), item in sorted(self.items.items())
            if item_pk == pk
        ]
        return {"Items": items}

    def scan(
        self,
        FilterExpression: str,
        ExpressionAttributeValues: dict[str, Any],
        ExclusiveStartKey: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        prefix = ExpressionAttributeValues[":prefix"]
        sk = ExpressionAttributeValues.get(":sk")
        items = [
            copy.deepcopy(item)
            for (item_pk, item_sk), item in sorted(self.items.items())
            if item_pk.startswith(prefix) and (sk is None or item_sk == sk)
        ]
        return {"Items": items}


@pytest.fixture
def fake_table(monkeypatch: pytest.MonkeyPatch) -> FakeTable:
    table = FakeTable()
    monkeypatch.setattr(store, "_table", lambda: table)
    return table


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def test_create_and_get_running_briefing(fake_table: FakeTable) -> None:
    store.create_briefing("abc123", KANPUR_REQUEST)

    meta = store.get_briefing_meta("abc123")
    assert meta is not None
    assert meta["status"] == "running"
    assert meta["id"] == "abc123"
    assert meta["request"] == KANPUR_REQUEST
    assert abs(meta["expiresAt"] - (time.time() + store.BRIEFING_TTL_SECONDS)) < 60

    result = store.get_briefing("abc123")
    assert result is not None
    assert result.id == "abc123"
    assert result.status == "running"
    assert result.steps == []
    assert result.verdict is None
    assert result.script is None
    assert result.audio is None
    assert result.error is None


def test_missing_briefing_returns_none(fake_table: FakeTable) -> None:
    assert store.get_briefing_meta("nope") is None
    assert store.get_briefing("nope") is None


def test_steps_are_zero_padded_and_ordered(fake_table: FakeTable) -> None:
    store.create_briefing("b1", KANPUR_REQUEST)
    later = Step(
        n=2,
        kind="tool",
        title="get_corridor_fog",
        detail="CNB 40m",
        source="scenario",
        ms=210,
        at="2026-12-19T01:45:01+05:30",
    )
    earlier = Step(
        n=1,
        kind="tool",
        title="get_schedule",
        detail="Loaded 12417",
        source="schedule",
        ms=8,
        at="2026-12-19T01:45:00+05:30",
    )
    store.append_step("b1", later)
    store.append_step("b1", earlier)

    assert ("BRIEF#b1", "STEP#01") in fake_table.items
    assert ("BRIEF#b1", "STEP#02") in fake_table.items
    step_item = fake_table.items[("BRIEF#b1", "STEP#01")]
    assert step_item["kind"] == "tool"
    assert step_item["source"] == "schedule"
    assert step_item["expiresAt"] > int(time.time())

    result = store.get_briefing("b1")
    assert result is not None
    assert [step.n for step in result.steps] == [1, 2]
    assert [step.title for step in result.steps] == ["get_schedule", "get_corridor_fog"]


def test_complete_briefing_persists_verdict_script_and_audio(fake_table: FakeTable) -> None:
    fixture = json.loads((FIXTURES / "briefing-red.json").read_text(encoding="utf-8"))
    verdict = VerdictResult.model_validate(fixture["verdict"])
    script = Script.model_validate(fixture["script"])
    audio_keys = {"en": "audio/b1/en.mp3", "hi": "audio/b1/hi.mp3"}

    store.create_briefing("b1", KANPUR_REQUEST)
    store.complete_briefing("b1", verdict, script, audio_keys)

    meta = store.get_briefing_meta("b1")
    assert meta is not None
    assert meta["status"] == "done"
    assert meta["audioKeys"] == audio_keys

    result = store.get_briefing("b1")
    assert result is not None
    assert result.status == "done"
    assert result.verdict is not None
    assert result.verdict.model_dump(by_alias=True) == fixture["verdict"]
    assert result.script is not None
    assert result.script.hi == fixture["script"]["hi"]
    assert result.audio is None  # presigned URLs are attached at GET time
    assert result.error is None


def test_fail_briefing_sets_error_status(fake_table: FakeTable) -> None:
    store.create_briefing("b1", KANPUR_REQUEST)
    store.fail_briefing("b1", "Bedrock timed out")

    result = store.get_briefing("b1")
    assert result is not None
    assert result.status == "error"
    assert result.error == "Bedrock timed out"


def test_fog_cache_round_trip_and_expiry(fake_table: FakeTable) -> None:
    assert store.get_cached_fog("CNB", "2026-12-19T03:00:00+05:30") is None

    store.put_cached_fog("cnb", "2026-12-19T03:45:00+05:30", 40.0)

    key = ("CORRIDOR#CNB", "FOG#2026-12-19T03")
    assert key in fake_table.items
    cached_item = fake_table.items[key]
    assert float(cached_item["visibilityM"]) == 40.0
    assert abs(cached_item["expiresAt"] - (time.time() + store.FOG_CACHE_TTL_SECONDS)) < 60

    assert store.get_cached_fog("CNB", "2026-12-19T03:59:00+05:30") == 40.0

    cached_item["expiresAt"] = int(time.time()) - 5
    assert store.get_cached_fog("CNB", "2026-12-19T03:00:00+05:30") is None


def test_save_list_and_update_watch(fake_table: FakeTable) -> None:
    store.save_watch("b1", KANPUR_REQUEST, last_verdict="AMBER", email="family@example.com")

    watches = store.list_watches()
    assert len(watches) == 1
    assert watches[0]["briefingId"] == "b1"
    assert watches[0]["request"] == KANPUR_REQUEST
    assert watches[0]["email"] == "family@example.com"
    assert store.verdict_level(watches[0]["lastVerdict"]) == "AMBER"

    assert store.update_watch_verdict("b1", "RED") is True
    assert store.verdict_level(store.list_watches()[0]["lastVerdict"]) == "RED"

    assert store.update_watch_verdict("missing", "RED") is False


def test_list_watches_skips_expired_items(fake_table: FakeTable) -> None:
    store.save_watch("b1", KANPUR_REQUEST, email="a@example.com")
    store.save_watch("b2", KANPUR_REQUEST, email="b@example.com")
    fake_table.items[("TRIP#b1", "WATCH")]["expiresAt"] = int(time.time()) - 10

    watches = store.list_watches()
    assert [w["briefingId"] for w in watches] == ["b2"]


def test_try_record_alert_dedup(fake_table: FakeTable) -> None:
    assert store.try_record_alert("b1", "red") is True
    assert store.try_record_alert("b1", "RED") is False
    assert store.try_record_alert("b1", "AMBER") is True
    assert ("ALERT#b1#RED", "SENT") in fake_table.items


# ---------------------------------------------------------------------------
# Fog client
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


def test_scenario_override_short_circuits_cache_and_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("scenario overrides must not touch cache or network")

    monkeypatch.setattr(store, "get_cached_fog", boom)
    monkeypatch.setattr(fog, "fetch_open_meteo_visibility", boom)

    visibility = fog.station_visibility(
        "CNB", "2026-12-19T02:30:00+05:30", scenario_id="kanpur-fog-night"
    )
    assert visibility == 40.0


def test_cache_hit_skips_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: 85.0)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("cache hit must not hit Open-Meteo")

    monkeypatch.setattr(fog, "fetch_open_meteo_visibility", boom)
    assert fog.station_visibility("ETW", "2026-12-19T03:20:00+05:30") == 85.0


def test_cache_miss_fetches_open_meteo_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: None)
    cached: list[tuple[str, str, float]] = []
    monkeypatch.setattr(
        store, "put_cached_fog", lambda code, hour, vis: cached.append((code, hour, vis))
    )

    payload = {
        "hourly": {
            "time": ["2026-12-19T02:00", "2026-12-19T03:00", "2026-12-19T04:00"],
            "visibility": [120.0, 55.0, 240.0],
        }
    }
    calls: list[tuple[str, dict[str, Any], float]] = []

    def fake_get(url: str, params: dict[str, Any], timeout: float) -> FakeResponse:
        calls.append((url, params, timeout))
        return FakeResponse(payload)

    monkeypatch.setattr(fog.httpx, "get", fake_get)

    assert fog.station_visibility("ETW", "2026-12-19T03:20:00+05:30") == 55.0
    assert calls[0][0] == fog.OPEN_METEO_URL
    assert calls[0][1]["hourly"] == "visibility"
    assert calls[0][1]["timezone"] == "Asia/Kolkata"
    assert calls[0][1]["latitude"] == pytest.approx(26.7856)
    assert calls[0][1]["longitude"] == pytest.approx(79.0195)
    assert calls[0][2] == fog.OPEN_METEO_TIMEOUT_SECONDS
    assert cached == [("ETW", "2026-12-19T03:00:00", 55.0)]


def test_open_meteo_failure_falls_back_to_clear_visibility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: None)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise httpx.ConnectTimeout("Open-Meteo unreachable")

    monkeypatch.setattr(fog.httpx, "get", boom)
    cached: list[Any] = []
    monkeypatch.setattr(store, "put_cached_fog", lambda *args: cached.append(args))

    assert fog.station_visibility("TDL", "2026-12-19T05:00:00+05:30") == 2000.0
    assert cached == []


def test_open_meteo_missing_hour_uses_nearest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: None)
    monkeypatch.setattr(store, "put_cached_fog", lambda *args: None)
    payload = {
        "hourly": {
            "time": ["2026-12-19T05:00", "2026-12-19T06:00"],
            "visibility": [80.0, 90.0],
        }
    }
    monkeypatch.setattr(fog.httpx, "get", lambda *a, **k: FakeResponse(payload))

    assert fog.station_visibility("ALJN", "2026-12-19T03:00:00+05:30") == 80.0


def test_open_meteo_out_of_window_falls_back_to_clear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: None)
    cached: list[Any] = []
    monkeypatch.setattr(store, "put_cached_fog", lambda *args: cached.append(args))
    payload = {
        "hourly": {
            "time": ["2026-12-19T05:00", "2026-12-19T06:00"],
            "visibility": [80.0, 90.0],
        }
    }
    monkeypatch.setattr(fog.httpx, "get", lambda *a, **k: FakeResponse(payload))

    # Target hour is >3h away from every forecast hour: clear-air fallback, no cache write.
    assert fog.station_visibility("ALJN", "2026-12-19T18:00:00+05:30") == 2000.0
    assert cached == []


def test_cache_errors_do_not_break_live_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    def cache_boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("DynamoDB unavailable")

    monkeypatch.setattr(store, "get_cached_fog", cache_boom)
    monkeypatch.setattr(store, "put_cached_fog", cache_boom)
    payload = {"hourly": {"time": ["2026-12-19T03:00"], "visibility": [65.0]}}
    monkeypatch.setattr(fog.httpx, "get", lambda *a, **k: FakeResponse(payload))

    assert fog.station_visibility("CNB", "2026-12-19T03:00:00+05:30") == 65.0


def test_stations_for_legs_is_ordered_and_deduplicated() -> None:
    request = BriefingRequest.model_validate(KANPUR_REQUEST)
    codes = fog.stations_for_legs(request.legs)
    assert codes[0] == "PRYJ"
    assert codes[-1] == "CDG"
    assert codes.count("NDLS") == 1
    assert "CNB" in codes and "ETW" in codes


def test_visibility_for_legs_uses_scenario_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("all scenario stations are overridden")

    monkeypatch.setattr(fog, "fetch_open_meteo_visibility", boom)

    scenario = get_scenario("kanpur-fog-night")
    visibility = fog.visibility_for_legs(scenario.legs, scenario_id=scenario.id)
    assert visibility["PRYJ"] == 140.0
    assert visibility["CNB"] == 40.0
    assert visibility["NDLS"] == 420.0
    assert visibility["CDG"] == 900.0


def test_visibility_for_custom_request_uses_cached_live_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(store, "get_cached_fog", lambda code, hour: 500.0)
    request = BriefingRequest.model_validate(
        {
            "mode": "custom",
            "legs": [{"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"}],
            "pickup": {"travelMinutes": 40},
        }
    )
    visibility = fog.visibility_for_request(request)
    assert visibility
    assert set(visibility.values()) == {500.0}


def test_force_refresh_bypasses_cache_and_updates_dynamo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def cache_boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("force_refresh must skip the DynamoDB cache read")

    monkeypatch.setattr(store, "get_cached_fog", cache_boom)
    written: list[tuple[str, str, float]] = []
    monkeypatch.setattr(
        store, "put_cached_fog", lambda code, hour, vis: written.append((code, hour, vis))
    )
    payload = {"hourly": {"time": ["2026-12-19T03:00"], "visibility": [42.0]}}
    monkeypatch.setattr(fog.httpx, "get", lambda *a, **k: FakeResponse(payload))

    assert (
        fog.station_visibility("CNB", "2026-12-19T03:20:00+05:30", force_refresh=True) == 42.0
    )
    assert written == [("CNB", "2026-12-19T03:00:00", 42.0)]


def test_visibility_for_request_propagates_force_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(
        {
            "mode": "custom",
            "legs": [{"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"}],
            "pickup": {"travelMinutes": 40},
        }
    )
    calls: list[tuple[str, bool | None]] = []

    def fake_station_visibility(
        code: str, at_iso: str, scenario_id: str | None = None, **kwargs: Any
    ) -> float:
        calls.append((code, kwargs.get("force_refresh")))
        return 120.0

    monkeypatch.setattr(fog, "station_visibility", fake_station_visibility)
    visibility = fog.visibility_for_request(request, force_refresh=True)
    assert set(visibility.values()) == {120.0}
    assert calls and all(flag is True for _, flag in calls)


def test_intermediate_boarding_fetches_upstream_origin_fog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(
        {
            "mode": "custom",
            "legs": [{"trainNo": "12301", "from": "CNB", "to": "NDLS", "date": "2026-12-19"}],
            "pickup": {"travelMinutes": 40},
        }
    )
    codes = fog.stations_for_legs(request.legs)
    assert codes[0] == "HWH"
    assert "CNB" in codes
    assert codes[-1] == "NDLS"

    seen: dict[str, str] = {}

    def fake_station_visibility(
        code: str, at_iso: str, scenario_id: str | None = None, **kwargs: Any
    ) -> float:
        seen[code] = at_iso
        return 100.0

    monkeypatch.setattr(fog, "station_visibility", fake_station_visibility)
    visibility = fog.visibility_for_legs(request.legs)
    assert "HWH" in visibility and "CNB" in visibility and "NDLS" in visibility
    # Boarding 12301 at CNB on Dec 19 (dayOffset=1) => HWH departure (dayOffset=0) is Dec 18
    assert seen["HWH"].startswith("2026-12-18T16:50")
    assert seen["CNB"].startswith("2026-12-19T04:50")
    assert seen["NDLS"].startswith("2026-12-19T10:05")


def test_store_dump_converts_floats_to_decimal() -> None:
    from decimal import Decimal

    dumped = store._dump({"nested": [{"vis": 42.5, "ok": True}], "ratio": 0.25})
    assert dumped == {"nested": [{"vis": Decimal("42.5"), "ok": True}], "ratio": Decimal("0.25")}
