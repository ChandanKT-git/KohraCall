"""EventBridge Scheduler target: refresh corridor fog, re-check watched trips, SNS on worsening.

Runs every 15 minutes with no LLM cost. Each active TRIP#* / WATCH item has its visibility
re-resolved (scenario overrides or cached/live Open-Meteo) and the deterministic cascade
re-evaluated. If the verdict rank worsens (GREEN -> AMBER/RED or AMBER -> RED), a
conditional-put ALERT#<id>#<level> deduplicates SNS publishes to ALERTS_TOPIC_ARN.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import boto3

from kohracall import cascade, fog, store
from kohracall.models import BriefingRequest, VerdictResult

logger = logging.getLogger(__name__)

_CLIENTS: dict[str, Any] = {}


def _sns():
    if "sns" not in _CLIENTS:
        _CLIENTS["sns"] = boto3.client("sns")
    return _CLIENTS["sns"]


def _watch_briefing_id(watch: dict[str, Any]) -> str:
    briefing_id = watch.get("briefingId")
    if briefing_id:
        return str(briefing_id)
    pk = str(watch.get("PK") or "")
    return pk.removeprefix("TRIP#")


def _is_worsening(previous: str | None, current: str) -> bool:
    if previous is None:
        return False
    previous_rank = store.LEVEL_RANK.get(previous.upper())
    current_rank = store.LEVEL_RANK.get(current.upper())
    if previous_rank is None or current_rank is None:
        return False
    return current_rank > previous_rank


def _alert_payload(
    briefing_id: str,
    request: BriefingRequest,
    verdict: VerdictResult,
    previous_level: str | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "briefingId": briefing_id,
        "trainNo": request.legs[0].train_no,
        "level": verdict.level,
        "previousLevel": previous_level,
        "headline": verdict.headline,
        "scheduledArrival": verdict.scheduled_arrival,
        "predictedArrival": verdict.predicted_arrival,
        "delayMinutes": verdict.delay_minutes,
        "pickupAdvice": verdict.pickup_advice,
        "confidence": verdict.confidence,
        "simulated": request.mode == "scenario",
    }
    if verdict.connection is not None:
        payload["connection"] = verdict.connection.model_dump(by_alias=True)
    return payload


def _publish_alert(subject: str, payload: dict[str, Any]) -> None:
    topic_arn = os.environ.get("ALERTS_TOPIC_ARN", "")
    if not topic_arn:
        raise RuntimeError("ALERTS_TOPIC_ARN environment variable is not set")
    _sns().publish(
        TopicArn=topic_arn,
        Subject=subject[:100],
        Message=json.dumps(payload, ensure_ascii=False),
    )


def handler(event: dict[str, Any] | None = None, context: Any = None) -> dict[str, Any]:
    watches = store.list_watches()
    checked = 0
    worsened = 0
    alerts_sent = 0
    errors = 0

    for watch in watches:
        briefing_id = _watch_briefing_id(watch)
        try:
            request = BriefingRequest.model_validate(watch.get("request") or {})
            visibility = fog.visibility_for_request(request, force_refresh=True)
            evaluation = cascade.evaluate_trip(request, fog_by_station=visibility)
            verdict = evaluation.verdict
        except Exception as exc:
            errors += 1
            logger.warning(
                "Corridor check failed for watch %s: %s", briefing_id or "<unknown>", exc,
                exc_info=True,
            )
            continue

        checked += 1
        previous_level = store.verdict_level(watch.get("lastVerdict"))

        if _is_worsening(previous_level, verdict.level):
            worsened += 1
            try:
                recorded = store.try_record_alert(briefing_id, verdict.level)
            except Exception as exc:
                errors += 1
                recorded = False
                logger.warning(
                    "Failed to record alert dedup for %s: %s", briefing_id, exc, exc_info=True
                )
            if recorded:
                payload = _alert_payload(briefing_id, request, verdict, previous_level)
                subject = (
                    f"KohraCall {verdict.level}: train {request.legs[0].train_no} fog alert"
                )
                if request.mode == "scenario":
                    subject = f"[Simulated] {subject}"
                try:
                    _publish_alert(subject, payload)
                    alerts_sent += 1
                except Exception as exc:
                    errors += 1
                    logger.warning(
                        "Failed to publish alert for %s: %s", briefing_id, exc, exc_info=True
                    )

        if previous_level != verdict.level:
            try:
                store.update_watch_verdict(briefing_id, verdict)
            except Exception as exc:
                errors += 1
                logger.warning(
                    "Failed to update watch verdict for %s: %s", briefing_id, exc,
                    exc_info=True,
                )

    summary = {
        "checked": checked,
        "worsened": worsened,
        "alerts": alerts_sent,
        "errors": errors,
    }
    print(json.dumps({"event": "corridor_check", **summary}, ensure_ascii=False), flush=True)
    return summary
