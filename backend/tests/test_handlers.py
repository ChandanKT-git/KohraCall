"""Phase 4 tests: Lambda handlers (API routes, worker pipeline, corridor watch).

boto3 is replaced with an in-memory FakeTable plus fake Lambda/SNS clients so the
suite runs offline. Every API response is parsed with kohracall.models to guard the
wire contract (contract/api.md).
"""

from __future__ import annotations

import base64
import copy
import json
import time
from typing import Any

import pytest
from botocore.exceptions import ClientError

from handlers import api, corridor_check, worker
from kohracall import cascade, fog, store
from kohracall.catalog import get_scenario, get_train_catalog
from kohracall.models import (
    BriefingAccepted,
    BriefingRequest,
    BriefingResult,
    Script,
    Step,
    TrainCatalog,
)

KANPUR_REQUEST = {
    "mode": "scenario",
    "scenarioId": "kanpur-fog-night",
    "legs": [
        {"trainNo": "12417", "from": "PRYJ", "to": "NDLS", "date": "2026-12-18"},
        {"trainNo": "12011", "from": "NDLS", "to": "CDG", "date": "2026-12-19"},
    ],
    "pickup": {"travelMinutes": 40},
}
CUSTOM_REQUEST = {
    "mode": "custom",
    "legs": [{"trainNo": "12451", "from": "CNB", "to": "NDLS", "date": "2026-12-18"}],
    "pickup": {"travelMinutes": 40},
}
WORKER_FN = "kohracall-worker-test"
TOPIC_ARN = "arn:aws:sns:us-east-1:325054522331:kohracall-alerts"


# ---------------------------------------------------------------------------
# Fakes / fixtures
# ---------------------------------------------------------------------------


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
    """In-memory stand-in for a boto3 DynamoDB Table resource."""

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


class FakeLambda:
    def __init__(self) -> None:
        self.invocations: list[dict[str, Any]] = []

    def invoke(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        return {"StatusCode": 202}


class FakeSns:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.subscriptions: list[dict[str, Any]] = []
        self.publishes: list[dict[str, Any]] = []

    def subscribe(self, **kwargs: Any) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("SNS unavailable")
        self.subscriptions.append(kwargs)
        return {"SubscriptionArn": "pending confirmation"}

    def publish(self, **kwargs: Any) -> dict[str, Any]:
        if self.fail:
            raise RuntimeError("SNS unavailable")
        self.publishes.append(kwargs)
        return {"MessageId": "msg-1"}


@pytest.fixture
def fake_table(monkeypatch: pytest.MonkeyPatch) -> FakeTable:
    table = FakeTable()
    monkeypatch.setattr(store, "_table", lambda: table)
    return table


@pytest.fixture
def api_clients(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeLambda, FakeSns]:
    fake_lambda = FakeLambda()
    fake_sns = FakeSns()
    monkeypatch.setenv("WORKER_FUNCTION_NAME", WORKER_FN)
    monkeypatch.setenv("ALERTS_TOPIC_ARN", TOPIC_ARN)
    monkeypatch.setattr(api, "_lambda", lambda: fake_lambda)
    monkeypatch.setattr(api, "_sns", lambda: fake_sns)
    return fake_lambda, fake_sns


@pytest.fixture
def corridor_sns(monkeypatch: pytest.MonkeyPatch) -> FakeSns:
    fake_sns = FakeSns()
    monkeypatch.setenv("ALERTS_TOPIC_ARN", TOPIC_ARN)
    monkeypatch.setattr(corridor_check, "_sns", lambda: fake_sns)
    return fake_sns


def _api_event(
    method: str,
    path: str,
    *,
    body: Any = None,
    raw_body: str | None = None,
    route_key: str | None = None,
    path_params: dict[str, str] | None = None,
    base64_encoded: bool = False,
) -> dict[str, Any]:
    if raw_body is not None:
        body_str: str | None = raw_body
    elif body is not None:
        body_str = json.dumps(body)
    else:
        body_str = None
    if base64_encoded and body_str is not None:
        body_str = base64.b64encode(body_str.encode("utf-8")).decode("ascii")

    event: dict[str, Any] = {
        "routeKey": route_key or f"{method} {path}",
        "rawPath": path,
        "path": path,
        "requestContext": {"http": {"method": method, "path": path}},
        "headers": {"content-type": "application/json"},
        "body": body_str,
    }
    if path_params is not None:
        event["pathParameters"] = path_params
    if base64_encoded:
        event["isBase64Encoded"] = True
    return event


def _body(response: dict[str, Any]) -> dict[str, Any]:
    return json.loads(response["body"])


def _dense_map(request: BriefingRequest, visibility_m: float = 25.0) -> dict[str, float]:
    return {code: visibility_m for code in fog.stations_for_legs(request.legs)}


def _kanpur_evaluation_request() -> tuple[BriefingRequest, Any]:
    request = BriefingRequest.model_validate(KANPUR_REQUEST)
    return request, cascade.evaluate_trip(request)


def _append_tool_steps(
    briefing_id: str,
    count: int = 5,
    *,
    fallback_reasoning: bool = False,
) -> int:
    at = "2026-12-19T01:45:00+05:30"
    for n in range(1, count + 1):
        store.append_step(
            briefing_id,
            Step(
                n=n,
                kind="tool",
                title=f"tool step {n}",
                detail=f"Tool {n} output",
                source="schedule",
                ms=1,
                at=at,
            ),
        )
    step_n = count
    if fallback_reasoning:
        step_n += 1
        store.append_step(
            briefing_id,
            Step(
                n=step_n,
                kind="reasoning",
                title="Fallback: deterministic cascade briefing",
                detail="Bedrock unavailable (RuntimeError: boom); completed deterministically.",
                source="schedule",
                ms=3,
                at=at,
            ),
        )
    return step_n


def _json_log_lines(output: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in output.splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# API: GET /trains
# ---------------------------------------------------------------------------


def test_get_trains_returns_catalog(api_clients: tuple[FakeLambda, FakeSns]) -> None:
    response = api.handler(_api_event("GET", "/trains"), None)

    assert response["statusCode"] == 200
    assert response["headers"]["Content-Type"] == "application/json"
    payload = _body(response)
    catalog = TrainCatalog.model_validate(payload)
    assert len(catalog.trains) == 6
    assert len(catalog.scenarios) == 3
    assert catalog.scenarios[0].id == "kanpur-fog-night"
    assert payload == get_train_catalog().model_dump(by_alias=True)


def test_get_trains_works_with_path_fallback_and_trailing_slash(
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    event = _api_event("GET", "/trains/", route_key="$default")
    response = api.handler(event, None)
    assert response["statusCode"] == 200
    assert len(TrainCatalog.model_validate(_body(response)).trains) == 6


# ---------------------------------------------------------------------------
# API: POST /briefings
# ---------------------------------------------------------------------------


def test_post_briefings_one_click_scenario_fills_defaults_and_invokes_worker(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    fake_lambda, fake_sns = api_clients
    scenario = get_scenario("kanpur-fog-night")

    response = api.handler(
        _api_event("POST", "/briefings", body={"mode": "scenario", "scenarioId": scenario.id}),
        None,
    )

    assert response["statusCode"] == 202
    accepted = BriefingAccepted.model_validate(_body(response))
    assert len(accepted.briefing_id) == 12
    assert accepted.briefing_id.isalnum()

    meta = store.get_briefing_meta(accepted.briefing_id)
    assert meta is not None
    assert meta["status"] == "running"
    assert meta["request"] == {
        "mode": "scenario",
        "scenarioId": scenario.id,
        "legs": [leg.model_dump(by_alias=True) for leg in scenario.legs],
        "pickup": {"travelMinutes": scenario.default_pickup_minutes},
    }
    assert store.list_watches() == []
    assert fake_sns.subscriptions == []

    assert len(fake_lambda.invocations) == 1
    invocation = fake_lambda.invocations[0]
    assert invocation["FunctionName"] == WORKER_FN
    assert invocation["InvocationType"] == "Event"
    assert json.loads(invocation["Payload"]) == {"briefingId": accepted.briefing_id}

    result = store.get_briefing(accepted.briefing_id)
    assert result is not None
    assert result.status == "running"
    assert result.steps == []


def test_post_briefings_explicit_legs_with_alert_email_saves_watch_and_subscribes(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    fake_lambda, fake_sns = api_clients
    body = {**KANPUR_REQUEST, "alert": {"email": "  family@example.com  "}}

    response = api.handler(_api_event("POST", "/briefings", body=body), None)

    assert response["statusCode"] == 202
    accepted = BriefingAccepted.model_validate(_body(response))
    meta = store.get_briefing_meta(accepted.briefing_id)
    assert meta is not None
    assert meta["request"]["legs"] == KANPUR_REQUEST["legs"]

    watches = store.list_watches()
    assert len(watches) == 1
    assert watches[0]["briefingId"] == accepted.briefing_id
    assert watches[0]["request"] == {
        **KANPUR_REQUEST,
        "alert": {"email": "family@example.com"},
    }
    assert watches[0]["email"] == "family@example.com"
    assert "lastVerdict" not in watches[0]

    assert fake_sns.subscriptions == [
        {
            "TopicArn": TOPIC_ARN,
            "Protocol": "email",
            "Endpoint": "family@example.com",
        }
    ]
    assert len(fake_lambda.invocations) == 1


def test_post_briefings_accepts_base64_body_and_subscribe_failure(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    fake_lambda, fake_sns = api_clients
    fake_sns.fail = True

    event = _api_event(
        "POST",
        "/briefings",
        body={**KANPUR_REQUEST, "alert": {"email": "family@example.com"}},
        base64_encoded=True,
    )
    response = api.handler(event, None)

    assert response["statusCode"] == 202
    accepted = BriefingAccepted.model_validate(_body(response))
    assert store.get_briefing_meta(accepted.briefing_id) is not None
    assert len(store.list_watches()) == 1
    assert len(fake_lambda.invocations) == 1


def test_post_briefings_worker_invoke_failure_marks_error_and_returns_500(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_lambda, _ = api_clients

    def boom(**kwargs: Any) -> None:
        raise RuntimeError("AccessDenied")

    monkeypatch.setattr(fake_lambda, "invoke", boom)

    response = api.handler(_api_event("POST", "/briefings", body=KANPUR_REQUEST), None)

    assert response["statusCode"] == 500
    assert _body(response) == {"error": "Could not start briefing worker"}

    metas = [
        item
        for (pk, sk), item in fake_table.items.items()
        if pk.startswith("BRIEF#") and sk == "META"
    ]
    assert len(metas) == 1
    assert metas[0]["status"] == "error"
    assert "Could not start worker: AccessDenied" in metas[0]["error"]


def test_post_briefings_accepts_scenario_with_provided_legs(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    scenario = get_scenario("kanpur-fog-night")
    body = {
        "mode": "scenario",
        "scenarioId": scenario.id,
        "legs": [leg.model_dump(by_alias=True) for leg in scenario.legs],
        "pickup": {"travelMinutes": 55},
    }
    response = api.handler(_api_event("POST", "/briefings", body=body), None)
    assert response["statusCode"] == 202
    accepted = BriefingAccepted.model_validate(_body(response))
    meta = store.get_briefing_meta(accepted.briefing_id)
    assert meta is not None
    assert meta["request"]["pickup"] == {"travelMinutes": 55}
    assert meta["request"]["legs"] == [leg.model_dump(by_alias=True) for leg in scenario.legs]


def test_post_briefings_custom_trip_accepted(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    fake_lambda, fake_sns = api_clients

    response = api.handler(_api_event("POST", "/briefings", body=CUSTOM_REQUEST), None)

    assert response["statusCode"] == 202
    accepted = BriefingAccepted.model_validate(_body(response))
    meta = store.get_briefing_meta(accepted.briefing_id)
    assert meta is not None
    assert meta["status"] == "running"
    assert meta["request"] == CUSTOM_REQUEST
    assert store.list_watches() == []
    assert fake_sns.subscriptions == []
    assert len(fake_lambda.invocations) == 1


@pytest.mark.parametrize(
    ("event_kwargs", "fragment"),
    [
        ({"raw_body": None}, "Request body is required"),
        ({"raw_body": "{not json"}, "Expecting property name"),
        ({"raw_body": "[1, 2]"}, "JSON object"),
        ({"body": {"mode": "scenario"}}, "scenarioId is required"),
        ({"body": {"mode": "scenario", "scenarioId": "nope"}}, "Unknown scenario id"),
        ({"body": {"mode": "custom"}}, "legs"),
        ({"body": {"mode": "custom", "legs": []}}, "legs"),
        (
            {
                "body": {
                    "mode": "custom",
                    "legs": [
                        {
                            "trainNo": "99999",
                            "from": "CNB",
                            "to": "NDLS",
                            "date": "2026-12-18",
                        }
                    ],
                }
            },
            "Unknown train number",
        ),
        (
            {
                "body": {
                    "mode": "custom",
                    "legs": [
                        {
                            "trainNo": "12451",
                            "from": "NDLS",
                            "to": "CNB",
                            "date": "2026-12-18",
                        }
                    ],
                }
            },
            "Invalid stop order",
        ),
        (
            {
                "body": {
                    "mode": "custom",
                    "legs": [
                        {
                            "trainNo": "12451",
                            "from": "XYZ",
                            "to": "NDLS",
                            "date": "2026-12-18",
                        }
                    ],
                }
            },
            "not on train",
        ),
        (
            {
                "body": {
                    "mode": "custom",
                    "legs": [
                        {
                            "trainNo": "12451",
                            "from": "CNB",
                            "to": "NDLS",
                            "date": "18-12-2026",
                        }
                    ],
                }
            },
            "Invalid date",
        ),
        (
            {
                "body": {
                    "mode": "custom",
                    "legs": [
                        {
                            "trainNo": "12451",
                            "from": "CNB",
                            "to": "NDLS",
                            "date": "2026-12-18",
                        }
                    ],
                    "pickup": {"travelMinutes": 9999},
                }
            },
            "travelMinutes",
        ),
    ],
)
def test_post_briefings_validation_errors_return_400(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
    event_kwargs: dict[str, Any],
    fragment: str,
) -> None:
    fake_lambda, _ = api_clients
    response = api.handler(_api_event("POST", "/briefings", **event_kwargs), None)

    assert response["statusCode"] == 400
    payload = _body(response)
    assert set(payload) == {"error"}
    assert fragment in payload["error"]
    assert fake_lambda.invocations == []
    assert fake_table.items == {}


# ---------------------------------------------------------------------------
# API: GET /briefings/{id}
# ---------------------------------------------------------------------------


def test_get_briefing_unknown_returns_404(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    response = api.handler(_api_event("GET", "/briefings/missing"), None)
    assert response["statusCode"] == 404
    assert _body(response) == {"error": "Briefing missing not found"}

    template_event = _api_event(
        "GET",
        "/briefings/{id}",
        route_key="GET /briefings/{id}",
        path_params={"id": "missing2"},
    )
    response2 = api.handler(template_event, None)
    assert response2["statusCode"] == 404
    assert _body(response2) == {"error": "Briefing missing2 not found"}


def test_get_briefing_running_parses_briefing_result(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    store.create_briefing("abc123", KANPUR_REQUEST)
    store.append_step(
        "abc123",
        Step(
            n=1,
            kind="tool",
            title="get_schedule 12417 & 12011",
            detail="Loaded schedules",
            source="schedule",
            ms=8,
            at="2026-12-19T01:45:00+05:30",
        ),
    )

    response = api.handler(_api_event("GET", "/briefings/abc123"), None)

    assert response["statusCode"] == 200
    payload = _body(response)
    result = BriefingResult.model_validate(payload)
    assert result.id == "abc123"
    assert result.status == "running"
    assert len(result.steps) == 1
    assert result.steps[0].title == "get_schedule 12417 & 12011"
    assert result.steps[0].source == "schedule"
    assert result.verdict is None
    assert result.script is None
    assert "verdict" not in payload
    assert "script" not in payload
    assert "audio" not in payload


def test_get_briefing_done_attaches_presigned_audio_urls(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, evaluation = _kanpur_evaluation_request()
    store.create_briefing("done1", request)
    audio_keys = {"en": "audio/done1/en.mp3", "hi": "audio/done1/hi.mp3"}
    script = Script(en="KohraCall Red alert.", hi="कोहरा-कॉल रेड अलर्ट।")
    store.complete_briefing("done1", evaluation.verdict, script, audio_keys)

    presign_calls: list[dict[str, str]] = []

    def fake_presign(keys: dict[str, str]) -> dict[str, str]:
        presign_calls.append(dict(keys))
        return {
            "en": "https://signed.example/audio/done1/en.mp3?X-Amz-Expires=3600",
            "hi": "https://signed.example/audio/done1/hi.mp3?X-Amz-Expires=3600",
        }

    monkeypatch.setattr(api.voice, "presign_audio_urls", fake_presign)

    response = api.handler(_api_event("GET", "/briefings/done1"), None)

    assert response["statusCode"] == 200
    payload = _body(response)
    result = BriefingResult.model_validate(payload)
    assert result.status == "done"
    assert result.verdict is not None
    assert result.verdict.level == "RED"
    assert result.verdict.delay_minutes == 135
    assert result.script == script
    assert result.audio == Script(
        en="https://signed.example/audio/done1/en.mp3?X-Amz-Expires=3600",
        hi="https://signed.example/audio/done1/hi.mp3?X-Amz-Expires=3600",
    )
    assert payload["audio"] == {
        "en": "https://signed.example/audio/done1/en.mp3?X-Amz-Expires=3600",
        "hi": "https://signed.example/audio/done1/hi.mp3?X-Amz-Expires=3600",
    }
    assert presign_calls == [audio_keys]

    def broken_presign(keys: dict[str, str]) -> dict[str, str]:
        raise RuntimeError("presign failed")

    monkeypatch.setattr(api.voice, "presign_audio_urls", broken_presign)
    response2 = api.handler(_api_event("GET", "/briefings/done1"), None)
    assert response2["statusCode"] == 200
    payload2 = _body(response2)
    assert payload2["audio"] == {"en": "", "hi": ""}
    result2 = BriefingResult.model_validate(payload2)
    assert result2.audio == Script(en="", hi="")


# ---------------------------------------------------------------------------
# API: POST /briefings/{id}/watch
# ---------------------------------------------------------------------------


def test_post_watch_saves_watch_with_existing_verdict_and_subscribes(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    _, fake_sns = api_clients
    request, evaluation = _kanpur_evaluation_request()
    store.create_briefing("abc123", request)
    store.complete_briefing(
        "abc123",
        evaluation.verdict,
        Script(en="en", hi="हिन्दी"),
        {},
    )

    response = api.handler(
        _api_event(
            "POST",
            "/briefings/abc123/watch",
            body={"email": "family@example.com"},
            route_key="POST /briefings/{id}/watch",
            path_params={"id": "abc123"},
        ),
        None,
    )

    assert response["statusCode"] == 202
    assert _body(response) == {"subscribed": True}
    assert fake_sns.subscriptions == [
        {"TopicArn": TOPIC_ARN, "Protocol": "email", "Endpoint": "family@example.com"}
    ]
    watches = store.list_watches()
    assert len(watches) == 1
    assert watches[0]["briefingId"] == "abc123"
    assert watches[0]["email"] == "family@example.com"
    assert watches[0]["request"] == KANPUR_REQUEST
    assert store.verdict_level(watches[0]["lastVerdict"]) == "RED"


def test_post_watch_validation_errors(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    request, _ = _kanpur_evaluation_request()
    store.create_briefing("abc123", request)

    missing_email = api.handler(
        _api_event("POST", "/briefings/abc123/watch", body={}),
        None,
    )
    assert missing_email["statusCode"] == 400
    assert _body(missing_email) == {"error": "email is required"}

    blank_email = api.handler(
        _api_event("POST", "/briefings/abc123/watch", body={"email": "   "}),
        None,
    )
    assert blank_email["statusCode"] == 400

    unknown = api.handler(
        _api_event("POST", "/briefings/missing/watch", body={"email": "a@example.com"}),
        None,
    )
    assert unknown["statusCode"] == 404
    assert _body(unknown) == {"error": "Briefing missing not found"}


def test_post_watch_sns_failure_returns_502_but_keeps_watch(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    _, fake_sns = api_clients
    fake_sns.fail = True
    request, _ = _kanpur_evaluation_request()
    store.create_briefing("abc123", request)

    response = api.handler(
        _api_event("POST", "/briefings/abc123/watch", body={"email": "a@example.com"}),
        None,
    )

    assert response["statusCode"] == 502
    assert _body(response) == {"error": "Could not subscribe email for alerts"}
    assert len(store.list_watches()) == 1


def test_unknown_route_returns_404(api_clients: tuple[FakeLambda, FakeSns]) -> None:
    response = api.handler(_api_event("GET", "/nope"), None)
    assert response["statusCode"] == 404
    assert _body(response) == {"error": "Not found: GET /nope"}


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def test_worker_success_appends_steps_completes_briefing_and_logs(
    fake_table: FakeTable,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request, evaluation = _kanpur_evaluation_request()
    store.create_briefing("b1", request)
    store.save_watch("b1", request, last_verdict="GREEN", email="family@example.com")

    script = Script(
        en="KohraCall Red alert for 12417.",
        hi="कोहरा-कॉल रेड अलर्ट: ट्रेन 12417।",
    )

    def fake_run_briefing(briefing_id: str, req: BriefingRequest) -> dict[str, Any]:
        assert briefing_id == "b1"
        assert req == request
        steps = _append_tool_steps(briefing_id, 5)
        return {
            "verdict": evaluation.verdict,
            "script": script,
            "steps": steps,
            "fallback": False,
        }

    voice_calls: list[tuple[str, str, str]] = []

    def fake_synthesize(briefing_id: str, script_en: str, script_hi: str) -> dict[str, str]:
        voice_calls.append((briefing_id, script_en, script_hi))
        return {"en": f"audio/{briefing_id}/en.mp3", "hi": f"audio/{briefing_id}/hi.mp3"}

    monkeypatch.setattr(worker.agent, "run_briefing", fake_run_briefing)
    monkeypatch.setattr(worker.voice, "synthesize", fake_synthesize)

    outcome = worker.handler({"briefingId": "b1"}, None)

    assert outcome["ok"] is True
    assert outcome["briefingId"] == "b1"
    assert outcome["status"] == "done"
    assert outcome["level"] == "RED"
    assert outcome["steps"] == 8
    assert outcome["fallback"] is False
    assert outcome["audio"] is True
    assert outcome["agentMs"] >= 0
    assert outcome["voiceMs"] >= 0
    assert outcome["totalMs"] >= 0

    assert voice_calls == [("b1", script.en, script.hi)]

    result = store.get_briefing("b1")
    assert result is not None
    assert result.status == "done"
    assert len(result.steps) == 8
    assert [step.n for step in result.steps] == list(range(1, 9))
    assert [step.kind for step in result.steps] == [
        "tool",
        "tool",
        "tool",
        "tool",
        "tool",
        "reasoning",
        "verdict",
        "audio",
    ]
    reasoning_step, verdict_step, audio_step = result.steps[5:]

    assert reasoning_step.title == "Strands + Bedrock cascade synthesis"
    assert reasoning_step.source == "bedrock"
    assert "pickup shift and connection fallback" in reasoning_step.detail
    assert reasoning_step.ms >= 0

    assert verdict_step.title == "Verdict RED"
    assert verdict_step.source is None
    assert "07:00 -> 09:15" in verdict_step.detail
    assert "+135m" in verdict_step.detail
    assert "12011" in verdict_step.detail
    assert "HIGH" in verdict_step.detail

    assert audio_step.title == "Polly Kajal neural briefing (en-IN + hi-IN)"
    assert audio_step.source == "polly"
    assert audio_step.detail == "Generated bilingual audio tracks."
    assert audio_step.ms >= 0

    assert result.verdict == evaluation.verdict
    assert result.script == script
    meta = store.get_briefing_meta("b1")
    assert meta is not None
    assert meta["audioKeys"] == {"en": "audio/b1/en.mp3", "hi": "audio/b1/hi.mp3"}

    watches = store.list_watches()
    assert len(watches) == 1
    assert store.verdict_level(watches[0]["lastVerdict"]) == "RED"

    logs = _json_log_lines(capsys.readouterr().out)
    assert [entry["event"] for entry in logs] == [
        "worker_start",
        "worker_agent_done",
        "worker_complete",
    ]
    assert logs[0]["briefingId"] == "b1"
    assert logs[1]["briefingId"] == "b1"
    assert logs[1]["level"] == "RED"
    assert logs[1]["fallback"] is False
    assert logs[1]["steps"] == 5
    assert logs[2]["briefingId"] == "b1"
    assert logs[2]["steps"] == 8
    assert logs[2]["level"] == "RED"
    assert logs[2]["audio"] is True
    for key in ("agentMs", "voiceMs", "totalMs"):
        assert isinstance(logs[2][key], int)
        assert logs[2][key] >= 0
    for entry in logs:
        assert "timestamp" in entry


def test_worker_fallback_outcome_does_not_duplicate_reasoning_step(
    fake_table: FakeTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, evaluation = _kanpur_evaluation_request()
    store.create_briefing("b1", request)
    script = Script(en="Fallback English.", hi="फ़ॉलबैक हिन्दी।")

    def fake_run_briefing(briefing_id: str, req: BriefingRequest) -> dict[str, Any]:
        steps = _append_tool_steps(briefing_id, 5, fallback_reasoning=True)
        return {
            "verdict": evaluation.verdict,
            "script": script,
            "steps": steps,
            "fallback": True,
        }

    monkeypatch.setattr(worker.agent, "run_briefing", fake_run_briefing)
    monkeypatch.setattr(
        worker.voice,
        "synthesize",
        lambda briefing_id, en, hi: {"en": "audio/b1/en.mp3", "hi": "audio/b1/hi.mp3"},
    )

    outcome = worker.handler({"briefingId": "b1"}, None)

    assert outcome["ok"] is True
    assert outcome["fallback"] is True
    assert outcome["steps"] == 8
    result = store.get_briefing("b1")
    assert result is not None
    assert [step.kind for step in result.steps] == [
        "tool",
        "tool",
        "tool",
        "tool",
        "tool",
        "reasoning",
        "verdict",
        "audio",
    ]
    assert result.steps[5].title == "Fallback: deterministic cascade briefing"
    assert all(step.title != "Strands + Bedrock cascade synthesis" for step in result.steps)
    assert result.steps[6].title == "Verdict RED"
    assert result.steps[7].kind == "audio"


def test_worker_polly_failure_still_completes_with_verdict_and_scripts(
    fake_table: FakeTable,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request, evaluation = _kanpur_evaluation_request()
    store.create_briefing("b1", request)
    script = Script(en="KohraCall Red alert.", hi="कोहरा-कॉल रेड अलर्ट।")

    def fake_run_briefing(briefing_id: str, req: BriefingRequest) -> dict[str, Any]:
        steps = _append_tool_steps(briefing_id, 2)
        return {
            "verdict": evaluation.verdict,
            "script": script,
            "steps": steps,
            "fallback": False,
        }

    def failing_synthesize(briefing_id: str, en: str, hi: str) -> dict[str, str]:
        raise RuntimeError("Polly throttled")

    monkeypatch.setattr(worker.agent, "run_briefing", fake_run_briefing)
    monkeypatch.setattr(worker.voice, "synthesize", failing_synthesize)

    outcome = worker.handler({"briefingId": "b1"}, None)

    assert outcome["ok"] is True
    assert outcome["status"] == "done"
    assert outcome["audio"] is False
    # 2 tool steps + reasoning + verdict + audio = 5
    assert outcome["steps"] == 5

    result = store.get_briefing("b1")
    assert result is not None
    assert result.status == "done"
    assert result.verdict == evaluation.verdict
    assert result.script == script
    meta = store.get_briefing_meta("b1")
    assert meta is not None
    assert meta["audioKeys"] == {}
    assert result.steps[-1].kind == "audio"
    assert result.steps[-1].detail == (
        "Audio unavailable (RuntimeError); verdict and scripts saved."
    )

    logs = _json_log_lines(capsys.readouterr().out)
    events = [entry["event"] for entry in logs]
    assert "worker_audio_error" in events
    assert events[-1] == "worker_complete"
    audio_error = next(entry for entry in logs if entry["event"] == "worker_audio_error")
    assert "Polly throttled" in audio_error["error"]
    assert logs[-1]["audio"] is False


def test_worker_agent_crash_marks_briefing_error(
    fake_table: FakeTable,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request, _ = _kanpur_evaluation_request()
    store.create_briefing("b1", request)

    def crashing_run_briefing(briefing_id: str, req: BriefingRequest) -> dict[str, Any]:
        raise RuntimeError("DynamoDB broke")

    monkeypatch.setattr(worker.agent, "run_briefing", crashing_run_briefing)

    outcome = worker.handler({"briefingId": "b1"}, None)

    assert outcome["ok"] is False
    assert outcome["briefingId"] == "b1"
    assert outcome["status"] == "error"
    assert "DynamoDB broke" in outcome["error"]

    result = store.get_briefing("b1")
    assert result is not None
    assert result.status == "error"
    assert result.error is not None
    assert "RuntimeError: DynamoDB broke" in result.error

    logs = _json_log_lines(capsys.readouterr().out)
    assert logs[-1]["event"] == "worker_error"
    assert logs[-1]["briefingId"] == "b1"
    assert "DynamoDB broke" in logs[-1]["error"]


def test_worker_missing_briefing_id_or_meta_returns_error(
    fake_table: FakeTable,
    capsys: pytest.CaptureFixture[str],
) -> None:
    no_id = worker.handler({}, None)
    assert no_id == {"ok": False, "error": "briefingId is required"}

    missing = worker.handler({"briefingId": "ghost"}, None)
    assert missing == {"ok": False, "briefingId": "ghost", "error": "briefing not found"}

    logs = _json_log_lines(capsys.readouterr().out)
    assert logs[0]["event"] == "worker_error"
    assert logs[1]["briefingId"] == "ghost"


def test_worker_reasoning_and_verdict_details_single_and_two_leg() -> None:
    two_request, two_eval = _kanpur_evaluation_request()
    two_detail = worker._verdict_detail(two_eval.verdict, two_request)
    assert "07:00 -> 09:15" in two_detail
    assert "+135m" in two_detail
    assert "12011" in two_detail
    assert "HIGH" in two_detail
    assert worker._reasoning_detail(two_request) == (
        "Synthesized pickup shift and connection fallback from deterministic corridor numbers."
    )

    scenario = get_scenario("shiv-ganga-amber")
    one_request = BriefingRequest.model_validate(
        {
            "mode": "scenario",
            "scenarioId": scenario.id,
            "legs": [leg.model_dump(by_alias=True) for leg in scenario.legs],
            "pickup": {"travelMinutes": scenario.default_pickup_minutes},
        }
    )
    one_eval = cascade.evaluate_trip(one_request)
    one_detail = worker._verdict_detail(one_eval.verdict, one_request)
    assert "single-leg trip with no onward connection" in one_detail
    assert f"+{one_eval.verdict.delay_minutes}m" in one_detail
    assert worker._reasoning_detail(one_request) == (
        "Synthesized pickup guidance from deterministic corridor numbers."
    )


# ---------------------------------------------------------------------------
# Corridor check
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (None, "RED", False),
        ("GREEN", "AMBER", True),
        ("GREEN", "RED", True),
        ("AMBER", "RED", True),
        ("AMBER", "AMBER", False),
        ("RED", "AMBER", False),
        ("GREEN", "GREEN", False),
        ("UNKNOWN", "RED", False),
    ],
)
def test_is_worsening_rank_logic(previous: str | None, current: str, expected: bool) -> None:
    assert corridor_check._is_worsening(previous, current) is expected


def test_corridor_check_alerts_on_worsening_and_dedups(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request = BriefingRequest.model_validate(CUSTOM_REQUEST)
    store.save_watch("b1", request, last_verdict="GREEN", email="family@example.com")
    monkeypatch.setattr(
        corridor_check.fog,
        "visibility_for_request",
        lambda req, **kwargs: _dense_map(req, 25.0),
    )

    expected_eval = cascade.evaluate_trip(request, fog_by_station=_dense_map(request, 25.0))
    assert expected_eval.verdict.level == "AMBER"
    assert expected_eval.verdict.delay_minutes == 101

    first = corridor_check.handler({}, None)
    assert first == {"checked": 1, "worsened": 1, "alerts": 1, "errors": 0}

    assert len(corridor_sns.publishes) == 1
    publish = corridor_sns.publishes[0]
    assert publish["TopicArn"] == TOPIC_ARN
    assert publish["Subject"] == "KohraCall AMBER: train 12451 fog alert"
    message = json.loads(publish["Message"])
    assert message["briefingId"] == "b1"
    assert message["trainNo"] == "12451"
    assert message["level"] == "AMBER"
    assert message["previousLevel"] == "GREEN"
    assert message["delayMinutes"] == 101
    assert message["simulated"] is False
    assert "pickupAdvice" in message
    assert "predictedArrival" in message
    assert "connection" not in message

    assert ("ALERT#b1#AMBER", "SENT") in fake_table.items
    watches = store.list_watches()
    assert len(watches) == 1
    assert store.verdict_level(watches[0]["lastVerdict"]) == "AMBER"

    # Second sweep: verdict already recorded as AMBER, so no re-alert and no publish.
    second = corridor_check.handler({}, None)
    assert second == {"checked": 1, "worsened": 0, "alerts": 0, "errors": 0}
    assert len(corridor_sns.publishes) == 1

    logs = _json_log_lines(capsys.readouterr().out)
    assert logs[-1] == {
        "event": "corridor_check",
        "checked": 1,
        "worsened": 0,
        "alerts": 0,
        "errors": 0,
    }


def test_corridor_check_dedup_record_blocks_duplicate_alert(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(CUSTOM_REQUEST)
    store.save_watch("b1", request, last_verdict="GREEN", email="family@example.com")
    assert store.try_record_alert("b1", "AMBER") is True
    monkeypatch.setattr(
        corridor_check.fog,
        "visibility_for_request",
        lambda req, **kwargs: _dense_map(req, 25.0),
    )

    summary = corridor_check.handler({}, None)

    assert summary == {"checked": 1, "worsened": 1, "alerts": 0, "errors": 0}
    assert corridor_sns.publishes == []
    watches = store.list_watches()
    assert store.verdict_level(watches[0]["lastVerdict"]) == "AMBER"


def test_corridor_check_improvement_updates_watch_without_alert(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(CUSTOM_REQUEST)
    store.save_watch("b1", request, last_verdict="RED", email="family@example.com")
    monkeypatch.setattr(
        corridor_check.fog,
        "visibility_for_request",
        lambda req, **kwargs: _dense_map(req, 2500.0),
    )

    summary = corridor_check.handler({}, None)

    assert summary == {"checked": 1, "worsened": 0, "alerts": 0, "errors": 0}
    assert corridor_sns.publishes == []
    watches = store.list_watches()
    assert store.verdict_level(watches[0]["lastVerdict"]) == "GREEN"
    assert fake_table.items.keys().isdisjoint({("ALERT#b1#GREEN", "SENT")})


def test_corridor_check_none_baseline_updates_without_alert(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(CUSTOM_REQUEST)
    store.save_watch("b1", request, last_verdict=None, email="family@example.com")
    monkeypatch.setattr(
        corridor_check.fog,
        "visibility_for_request",
        lambda req, **kwargs: _dense_map(req, 25.0),
    )

    summary = corridor_check.handler({}, None)

    assert summary == {"checked": 1, "worsened": 0, "alerts": 0, "errors": 0}
    assert corridor_sns.publishes == []
    watches = store.list_watches()
    assert store.verdict_level(watches[0]["lastVerdict"]) == "AMBER"


def test_corridor_check_skips_invalid_watch_and_counts_errors(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
) -> None:
    fake_table.put_item(
        Item={
            "PK": "TRIP#bad1",
            "SK": "WATCH",
            "briefingId": "bad1",
            "request": {"mode": "custom", "legs": []},
            "lastVerdict": {"level": "GREEN"},
            "expiresAt": int(time.time()) + 3600,
        }
    )

    summary = corridor_check.handler({}, None)

    assert summary == {"checked": 0, "worsened": 0, "alerts": 0, "errors": 1}
    assert corridor_sns.publishes == []


def test_corridor_check_handles_sns_publish_failure(
    fake_table: FakeTable,
    corridor_sns: FakeSns,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = BriefingRequest.model_validate(CUSTOM_REQUEST)
    store.save_watch("b1", request, last_verdict="GREEN", email="family@example.com")
    monkeypatch.setattr(
        corridor_check.fog,
        "visibility_for_request",
        lambda req, **kwargs: _dense_map(req, 25.0),
    )
    corridor_sns.fail = True

    summary = corridor_check.handler({}, None)

    assert summary == {"checked": 1, "worsened": 1, "alerts": 0, "errors": 1}
    assert ("ALERT#b1#AMBER", "SENT") in fake_table.items
    watches = store.list_watches()
    assert store.verdict_level(watches[0]["lastVerdict"]) == "AMBER"


def test_post_briefings_and_watch_reject_malformed_email(
    fake_table: FakeTable,
    api_clients: tuple[FakeLambda, FakeSns],
) -> None:
    fake_lambda, fake_sns = api_clients
    bad_post = api.handler(
        _api_event("POST", "/briefings", body={**KANPUR_REQUEST, "alert": {"email": "not-an-email"}}),
        None,
    )
    assert bad_post["statusCode"] == 400
    assert _body(bad_post) == {"error": "Invalid email address"}
    assert fake_sns.subscriptions == []
    assert fake_lambda.invocations == []
    assert store.list_watches() == []

    store.create_briefing("b-email", KANPUR_REQUEST)
    bad_watch = api.handler(
        _api_event("POST", "/briefings/b-email/watch", body={"email": "not-an-email"}),
        None,
    )
    assert bad_watch["statusCode"] == 400
    assert _body(bad_watch) == {"error": "Invalid email address"}
    assert fake_sns.subscriptions == []
    assert store.list_watches() == []


def test_get_briefing_running_skips_redundant_meta_read(
    fake_table: FakeTable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store.create_briefing("b-run", KANPUR_REQUEST)

    def fail_meta_read(briefing_id: str) -> None:
        raise AssertionError("get_briefing_meta should not be called while running")

    monkeypatch.setattr(store, "get_briefing_meta", fail_meta_read)
    resp = api.handler(_api_event("GET", "/briefings/b-run"), None)
    assert resp["statusCode"] == 200
    assert _body(resp)["status"] == "running"
