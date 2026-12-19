"""API Gateway HTTP API handler: GET /trains, POST /briefings, GET /briefings/{id}.

Routes match contract/api.md. Validation failures return 400 ``{"error": ...}`` and
unknown briefing ids return 404. POST /briefings stores a running briefing, saves an
email watch when requested, and asynchronously invokes the worker Lambda. GET
/briefings/{id} attaches fresh 1-hour presigned Polly audio URLs from stored S3 keys.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import uuid
from datetime import date
from typing import Any
from urllib.parse import unquote

import boto3
from pydantic import ValidationError

from kohracall import store, voice
from kohracall.catalog import get_scenario, get_train, get_train_catalog
from kohracall.models import BriefingAccepted, BriefingRequest, Script

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_CLIENTS: dict[str, Any] = {}


def _client(service: str):
    if service not in _CLIENTS:
        _CLIENTS[service] = boto3.client(service)
    return _CLIENTS[service]


def _lambda():
    return _client("lambda")


def _sns():
    return _client("sns")


def _response(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for err in exc.errors():
            loc = ".".join(str(piece) for piece in err.get("loc", ()))
            msg = str(err.get("msg", "invalid value"))
            parts.append(f"{loc}: {msg}" if loc else msg)
        if parts:
            return "; ".join(parts)
    return str(exc) or exc.__class__.__name__


# ---------------------------------------------------------------------------
# Request parsing / validation
# ---------------------------------------------------------------------------


def _json_body(event: dict[str, Any]) -> dict[str, Any]:
    raw = event.get("body")
    if raw is None or raw == "":
        raise ValueError("Request body is required")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    parsed = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    if not isinstance(parsed, dict):
        raise TypeError("Request body must be a JSON object")
    return parsed


def _normalize_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Fill scenario defaults when a 1-click scenario request omits legs/pickup."""
    payload = dict(raw)
    alert = payload.get("alert")
    if isinstance(alert, dict) and isinstance(alert.get("email"), str):
        cleaned_email = alert["email"].strip()
        payload["alert"] = {**alert, "email": cleaned_email} if cleaned_email else None
        if payload["alert"] is None:
            payload.pop("alert")
    if payload.get("mode") != "scenario":
        return payload

    scenario_id = payload.get("scenarioId")
    if not isinstance(scenario_id, str) or not scenario_id.strip():
        raise ValueError("scenarioId is required when mode is scenario")
    scenario = get_scenario(scenario_id)

    legs = payload.get("legs")
    if not legs:
        payload["legs"] = [leg.model_dump(by_alias=True) for leg in scenario.legs]
    if payload.get("pickup") is None:
        payload["pickup"] = {"travelMinutes": scenario.default_pickup_minutes}
    return payload


def _validate_request(request: BriefingRequest) -> None:
    if request.mode == "scenario":
        if not request.scenario_id:
            raise ValueError("scenarioId is required when mode is scenario")
        get_scenario(request.scenario_id)

    if request.alert and request.alert.email and not EMAIL_RE.match(request.alert.email):
        raise ValueError("Invalid email address")

    for leg in request.legs:
        train = get_train(leg.train_no)
        from_idx = train.stop_index(leg.from_)
        to_idx = train.stop_index(leg.to)
        if from_idx >= to_idx:
            raise ValueError(
                f"Invalid stop order on {train.train_no}: {leg.from_} must precede {leg.to}"
            )
        try:
            date.fromisoformat(leg.date)
        except ValueError as exc:
            raise ValueError(
                f"Invalid date '{leg.date}' for train {leg.train_no}; expected YYYY-MM-DD"
            ) from exc


# ---------------------------------------------------------------------------
# AWS side effects
# ---------------------------------------------------------------------------


def _subscribe_email(email: str) -> Any:
    topic_arn = os.environ.get("ALERTS_TOPIC_ARN", "")
    if not topic_arn:
        raise RuntimeError("ALERTS_TOPIC_ARN environment variable is not set")
    return _sns().subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email)


def _invoke_worker(briefing_id: str) -> None:
    function_name = os.environ.get("WORKER_FUNCTION_NAME", "")
    if not function_name:
        raise RuntimeError("WORKER_FUNCTION_NAME environment variable is not set")
    _lambda().invoke(
        FunctionName=function_name,
        InvocationType="Event",
        Payload=json.dumps({"briefingId": briefing_id}).encode("utf-8"),
    )


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def _request_method_and_path(event: dict[str, Any]) -> tuple[str, str]:
    route_key = str(event.get("routeKey") or "").strip()
    method = ""
    route_path = ""
    if route_key and route_key != "$default" and " " in route_key:
        method, route_path = route_key.split(" ", 1)
    if not method:
        request_context = event.get("requestContext") or {}
        http = request_context.get("http") or {}
        method = str(http.get("method") or "")

    path = str(event.get("rawPath") or event.get("path") or route_path or "/")
    path = path.split("?", 1)[0]
    if len(path) > 1:
        path = path.rstrip("/")
    return method.upper(), path or "/"


def _path_parts(path: str) -> list[str]:
    return [unquote(part) for part in path.split("/") if part]


def _briefing_id(event: dict[str, Any], parts: list[str]) -> str | None:
    params = event.get("pathParameters") or {}
    if isinstance(params, dict):
        raw_id = params.get("id")
        if raw_id:
            return unquote(str(raw_id))
    if len(parts) >= 2 and parts[0] == "briefings":
        candidate = parts[1]
        if candidate and not (candidate.startswith("{") and candidate.endswith("}")):
            return candidate
    return None


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _create_briefing(event: dict[str, Any]) -> dict[str, Any]:
    payload = _normalize_payload(_json_body(event))
    request = BriefingRequest.model_validate(payload)
    _validate_request(request)

    briefing_id = uuid.uuid4().hex[:12]
    store.create_briefing(briefing_id, request)

    email = (request.alert.email or "").strip() if request.alert else ""
    if email:
        try:
            store.save_watch(briefing_id, request, last_verdict=None, email=email)
        except Exception:
            logger.warning("Could not save watch for %s", briefing_id, exc_info=True)
        try:
            _subscribe_email(email)
        except Exception:
            logger.warning("Could not subscribe %s to alerts", email, exc_info=True)

    try:
        _invoke_worker(briefing_id)
    except Exception as exc:
        logger.exception("Failed to invoke worker for %s", briefing_id)
        store.fail_briefing(briefing_id, f"Could not start worker: {exc}")
        return _response(500, {"error": "Could not start briefing worker"})

    accepted = BriefingAccepted(briefing_id=briefing_id)
    return _response(202, accepted.model_dump(by_alias=True))


def _get_briefing(event: dict[str, Any], parts: list[str]) -> dict[str, Any]:
    briefing_id = _briefing_id(event, parts)
    if not briefing_id:
        return _response(404, {"error": "Briefing id is required"})

    result = store.get_briefing(briefing_id)
    if result is None:
        return _response(404, {"error": f"Briefing {briefing_id} not found"})

    if result.status == "done":
        meta = store.get_briefing_meta(briefing_id) or {}
        audio_keys = meta.get("audioKeys") or {}
        urls: dict[str, str] = {}
        if isinstance(audio_keys, dict) and audio_keys:
            try:
                urls = voice.presign_audio_urls(audio_keys)
            except Exception:
                logger.warning("Could not presign audio for %s", briefing_id, exc_info=True)
        result.audio = Script(
            en=urls.get("en") or "",
            hi=urls.get("hi") or "",
        )

    return _response(200, result.model_dump(by_alias=True, exclude_none=True))


def _watch_briefing(event: dict[str, Any], parts: list[str]) -> dict[str, Any]:
    briefing_id = _briefing_id(event, parts)
    if not briefing_id:
        return _response(404, {"error": "Briefing id is required"})

    body = _json_body(event)
    email_raw = body.get("email")
    if not isinstance(email_raw, str) or not email_raw.strip():
        return _response(400, {"error": "email is required"})
    email = email_raw.strip()
    if not EMAIL_RE.match(email):
        return _response(400, {"error": "Invalid email address"})

    meta = store.get_briefing_meta(briefing_id)
    if meta is None:
        return _response(404, {"error": f"Briefing {briefing_id} not found"})

    store.save_watch(
        briefing_id,
        meta.get("request") or {},
        last_verdict=meta.get("verdict"),
        email=email,
    )
    try:
        _subscribe_email(email)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not subscribe %s for %s: %s", email, briefing_id, exc)
        return _response(502, {"error": "Could not subscribe email for alerts"})
    return _response(202, {"subscribed": True})


def _dispatch(event: dict[str, Any]) -> dict[str, Any]:
    method, path = _request_method_and_path(event)
    parts = _path_parts(path)

    if method == "GET" and path == "/trains":
        catalog = get_train_catalog()
        return _response(200, catalog.model_dump(by_alias=True))
    if method == "POST" and path == "/briefings":
        return _create_briefing(event)
    if method == "GET" and len(parts) == 2 and parts[0] == "briefings":
        return _get_briefing(event, parts)
    if (
        method == "POST"
        and len(parts) == 3
        and parts[0] == "briefings"
        and parts[2] == "watch"
    ):
        return _watch_briefing(event, parts)
    return _response(404, {"error": f"Not found: {method} {path}"})


def handler(event: dict[str, Any] | None, context: Any = None) -> dict[str, Any]:
    try:
        return _dispatch(event or {})
    except (ValidationError, ValueError, TypeError) as exc:
        return _response(400, {"error": _error_message(exc)})
    except Exception:
        logger.exception("Unhandled API error")
        return _response(500, {"error": "Internal server error"})
