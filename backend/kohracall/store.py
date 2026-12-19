"""DynamoDB single-table access for KohraCall.

Key layout (see AGENTS.md):
  BRIEF#<id> / META                         briefing meta + final verdict/script/audioKeys (+24h)
  BRIEF#<id> / STEP#<nn>                    progressive reasoning steps (+24h)
  CORRIDOR#<station> / FOG#<YYYY-MM-DDTHH>  Open-Meteo visibility cache (+3h)
  TRIP#<id> / WATCH                         watched trip for corridor re-checks (+24h)
  ALERT#<id>#<level> / SENT                 conditional-put SNS dedup (+12h)
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import boto3
from botocore.exceptions import ClientError
from pydantic import BaseModel

from kohracall.models import BriefingResult, Script, Step, VerdictResult

IST = ZoneInfo("Asia/Kolkata")

BRIEFING_TTL_SECONDS = 24 * 60 * 60
FOG_CACHE_TTL_SECONDS = 3 * 60 * 60
ALERT_TTL_SECONDS = 12 * 60 * 60

LEVEL_RANK: dict[str, int] = {"GREEN": 0, "AMBER": 1, "RED": 2}

_TABLE_CACHE: dict[str, Any] = {}


def _table():
    """Lazily create (and cache) the DynamoDB table resource for TABLE_NAME."""
    table_name = os.environ.get("TABLE_NAME", "")
    if not table_name:
        raise RuntimeError("TABLE_NAME environment variable is not set")
    if table_name not in _TABLE_CACHE:
        _TABLE_CACHE[table_name] = boto3.resource("dynamodb").Table(table_name)
    return _TABLE_CACHE[table_name]


def _now_ist() -> datetime:
    return datetime.now(IST)


def _now_iso() -> str:
    return _now_ist().isoformat(timespec="seconds")


def _expires_at(ttl_seconds: int) -> int:
    return int(time.time()) + ttl_seconds


def _dump(value: Any) -> Any:
    """Pydantic model -> camelCase dict (None fields dropped); floats -> Decimal for DynamoDB."""
    if isinstance(value, BaseModel):
        return _dump(value.model_dump(by_alias=True, exclude_none=True))
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _dump(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_dump(v) for v in value]
    return value


def _plain(value: Any) -> Any:
    """Recursively convert DynamoDB Decimal values into int/float."""
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _is_conditional_failure(exc: ClientError) -> bool:
    return exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


# ---------------------------------------------------------------------------
# Briefings
# ---------------------------------------------------------------------------


def create_briefing(briefing_id: str, request: dict | BaseModel) -> None:
    """Write BRIEF#<id> / META with status="running" and a 24h TTL."""
    item = {
        "PK": f"BRIEF#{briefing_id}",
        "SK": "META",
        "id": briefing_id,
        "status": "running",
        "request": _dump(request),
        "createdAt": _now_iso(),
        "expiresAt": _expires_at(BRIEFING_TTL_SECONDS),
    }
    _table().put_item(Item=item)


def append_step(briefing_id: str, step: Step | dict) -> Step:
    """Write BRIEF#<id> / STEP#<nn> for one progressive reasoning step."""
    parsed = step if isinstance(step, Step) else Step.model_validate(step)
    item = {
        **parsed.model_dump(by_alias=True, exclude_none=True),
        "PK": f"BRIEF#{briefing_id}",
        "SK": f"STEP#{parsed.n:02d}",
        "expiresAt": _expires_at(BRIEFING_TTL_SECONDS),
    }
    _table().put_item(Item=item)
    return parsed


def complete_briefing(
    briefing_id: str,
    verdict: VerdictResult | dict,
    script: Script | dict,
    audio_keys: dict[str, str] | None = None,
) -> None:
    """Mark BRIEF#<id> / META done with verdict, bilingual script, and S3 audio keys."""
    _table().update_item(
        Key={"PK": f"BRIEF#{briefing_id}", "SK": "META"},
        UpdateExpression=(
            "SET #status = :done, verdict = :verdict, script = :script, "
            "audioKeys = :audio, updatedAt = :now, expiresAt = :exp "
            "REMOVE #error"
        ),
        ExpressionAttributeNames={"#status": "status", "#error": "error"},
        ExpressionAttributeValues={
            ":done": "done",
            ":verdict": _dump(verdict),
            ":script": _dump(script),
            ":audio": dict(audio_keys or {}),
            ":now": _now_iso(),
            ":exp": _expires_at(BRIEFING_TTL_SECONDS),
        },
    )


def fail_briefing(briefing_id: str, error_msg: str) -> None:
    """Mark BRIEF#<id> / META as error with a human-readable message."""
    _table().update_item(
        Key={"PK": f"BRIEF#{briefing_id}", "SK": "META"},
        UpdateExpression=(
            "SET #status = :err, #error = :msg, updatedAt = :now, expiresAt = :exp"
        ),
        ExpressionAttributeNames={"#status": "status", "#error": "error"},
        ExpressionAttributeValues={
            ":err": "error",
            ":msg": str(error_msg)[:1000],
            ":now": _now_iso(),
            ":exp": _expires_at(BRIEFING_TTL_SECONDS),
        },
    )


def get_briefing_meta(briefing_id: str) -> dict | None:
    """Raw META item (includes stored request + audioKeys) or None if missing."""
    resp = _table().get_item(
        Key={"PK": f"BRIEF#{briefing_id}", "SK": "META"},
    )
    item = resp.get("Item")
    return _plain(item) if item else None


def get_briefing(briefing_id: str) -> BriefingResult | None:
    """Single Query on PK = BRIEF#<id>, assembling META + sorted STEP#* items."""
    items: list[dict] = []
    query_kwargs: dict[str, Any] = {
        "KeyConditionExpression": "PK = :pk",
        "ExpressionAttributeValues": {":pk": f"BRIEF#{briefing_id}"},
    }
    while True:
        resp = _table().query(**query_kwargs)
        items.extend(_plain(item) for item in resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        query_kwargs["ExclusiveStartKey"] = last_key

    meta = next((i for i in items if i.get("SK") == "META"), None)
    if meta is None:
        return None

    steps = [i for i in items if str(i.get("SK", "")).startswith("STEP#")]
    steps.sort(key=lambda i: str(i.get("SK", "")))

    return BriefingResult.model_validate(
        {
            "id": meta.get("id", briefing_id),
            "status": meta.get("status", "running"),
            "steps": steps,
            "verdict": meta.get("verdict"),
            "script": meta.get("script"),
            "audio": None,
            "error": meta.get("error"),
        }
    )


# ---------------------------------------------------------------------------
# Open-Meteo visibility cache
# ---------------------------------------------------------------------------


def hour_key(hour_iso: str) -> str:
    """Normalize any ISO timestamp to YYYY-MM-DDTHH (local hours, no minutes)."""
    parsed = datetime.fromisoformat(hour_iso)
    return parsed.strftime("%Y-%m-%dT%H")


def get_cached_fog(station_code: str, hour_iso: str) -> float | None:
    """Return cached visibility (metres) for CORRIDOR#<station> / FOG#<hour>."""
    resp = _table().get_item(
        Key={
            "PK": f"CORRIDOR#{station_code.upper()}",
            "SK": f"FOG#{hour_key(hour_iso)}",
        }
    )
    item = resp.get("Item")
    if not item:
        return None
    if int(item.get("expiresAt", 0)) <= int(time.time()):
        return None
    visibility = item.get("visibilityM")
    if visibility is None:
        return None
    return float(visibility)


def put_cached_fog(station_code: str, hour_iso: str, visibility_m: float) -> None:
    """Cache visibility (metres) with a 3h TTL."""
    _table().put_item(
        Item={
            "PK": f"CORRIDOR#{station_code.upper()}",
            "SK": f"FOG#{hour_key(hour_iso)}",
            "visibilityM": Decimal(str(round(float(visibility_m), 1))),
            "fetchedAt": _now_iso(),
            "expiresAt": _expires_at(FOG_CACHE_TTL_SECONDS),
        }
    )


# ---------------------------------------------------------------------------
# Watched trips + alert dedup
# ---------------------------------------------------------------------------


def _verdict_storage(verdict: Any) -> Any:
    if verdict is None:
        return None
    if isinstance(verdict, str):
        return {"level": verdict.upper()}
    return _dump(verdict)


def verdict_level(value: Any) -> str | None:
    """Extract GREEN/AMBER/RED from a stored lastVerdict (dict, model, or string)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.upper() or None
    if isinstance(value, dict):
        level = value.get("level")
        return str(level).upper() if level else None
    level = getattr(value, "level", None)
    return str(level).upper() if level else None


def save_watch(
    briefing_id: str,
    request: dict | BaseModel,
    last_verdict: Any = None,
    email: str | None = None,
) -> None:
    """Write TRIP#<id> / WATCH (+24h TTL) for periodic corridor re-checks."""
    item: dict[str, Any] = {
        "PK": f"TRIP#{briefing_id}",
        "SK": "WATCH",
        "briefingId": briefing_id,
        "request": _dump(request),
        "createdAt": _now_iso(),
        "expiresAt": _expires_at(BRIEFING_TTL_SECONDS),
    }
    stored_verdict = _verdict_storage(last_verdict)
    if stored_verdict is not None:
        item["lastVerdict"] = stored_verdict
    if email:
        item["email"] = email
    _table().put_item(Item=item)


def update_watch_verdict(briefing_id: str, verdict: Any) -> bool:
    """Refresh lastVerdict on an existing watch; returns False if no watch exists."""
    try:
        _table().update_item(
            Key={"PK": f"TRIP#{briefing_id}", "SK": "WATCH"},
            UpdateExpression="SET lastVerdict = :verdict, updatedAt = :now",
            ConditionExpression="attribute_exists(PK)",
            ExpressionAttributeValues={
                ":verdict": _verdict_storage(verdict),
                ":now": _now_iso(),
            },
        )
        return True
    except ClientError as exc:
        if _is_conditional_failure(exc):
            return False
        raise


def list_watches() -> list[dict]:
    """Scan active (non-expired) TRIP#* / WATCH items with pagination."""
    items: list[dict] = []
    scan_kwargs: dict[str, Any] = {
        "FilterExpression": "begins_with(PK, :prefix) AND SK = :sk",
        "ExpressionAttributeValues": {":prefix": "TRIP#", ":sk": "WATCH"},
    }
    while True:
        resp = _table().scan(**scan_kwargs)
        items.extend(_plain(item) for item in resp.get("Items", []))
        last_key = resp.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    now = int(time.time())
    return [i for i in items if int(i.get("expiresAt", now + 1)) > now]


def try_record_alert(briefing_id: str, level: str) -> bool:
    """Conditional-put ALERT#<id>#<level> / SENT. True only on the first insert."""
    normalized = level.upper()
    item = {
        "PK": f"ALERT#{briefing_id}#{normalized}",
        "SK": "SENT",
        "briefingId": briefing_id,
        "level": normalized,
        "createdAt": _now_iso(),
        "expiresAt": _expires_at(ALERT_TTL_SECONDS),
    }
    try:
        _table().put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
        return True
    except ClientError as exc:
        if _is_conditional_failure(exc):
            return False
        raise
