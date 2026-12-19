"""Async worker Lambda: runs the Strands agent, Polly voice, writes the briefing.

Invoked asynchronously by POST /briefings. Writes structured JSON logs to stdout
(CloudWatch) with briefingId, step count, and latencies. The agent already logs the
five tool steps (plus a fallback reasoning step if Bedrock failed); this worker adds
the synthesis reasoning, verdict, and audio steps, then marks the briefing done.
If Polly fails, the verdict and bilingual scripts are still saved.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Literal

from kohracall import agent, store, voice
from kohracall.catalog import IST, get_train
from kohracall.models import BriefingRequest, Script, Step, StepSource, VerdictResult


def _now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def _log(event: str, **fields: Any) -> None:
    payload = {
        "timestamp": _now_iso(),
        "event": event,
        **fields,
    }
    print(json.dumps(payload, ensure_ascii=False, default=str), flush=True)


def _append_step(
    briefing_id: str,
    n: int,
    *,
    kind: Literal["tool", "reasoning", "verdict", "audio"],
    title: str,
    detail: str,
    source: StepSource | None,
    ms: int,
) -> Step:
    step = Step(
        n=n,
        kind=kind,
        title=title,
        detail=detail,
        source=source,
        ms=max(0, int(ms)),
        at=_now_iso(),
    )
    store.append_step(briefing_id, step)
    return step


def _reasoning_detail(request: BriefingRequest) -> str:
    if len(request.legs) >= 2:
        return "Synthesized pickup shift and connection fallback from deterministic corridor numbers."
    return "Synthesized pickup guidance from deterministic corridor numbers."


def _verdict_detail(verdict: VerdictResult, request: BriefingRequest) -> str:
    sched_hm = datetime.fromisoformat(verdict.scheduled_arrival).strftime("%H:%M")
    pred_hm = datetime.fromisoformat(verdict.predicted_arrival).strftime("%H:%M")
    if verdict.delay_minutes > 0:
        detail = f"Arrival shifts {sched_hm} -> {pred_hm} (+{verdict.delay_minutes}m)"
    else:
        detail = f"On-time arrival at {pred_hm} (scheduled {sched_hm})"

    if verdict.connection is not None:
        conn = verdict.connection
        try:
            conn_name = get_train(conn.train_no).name
        except ValueError:
            conn_name = "connecting train"
        detail += (
            f"; {conn.train_no} {conn_name} connection risk {conn.risk} "
            f"({conn.buffer_minutes:+d}m buffer after 20m transfer)."
        )
    else:
        detail += "; single-leg trip with no onward connection."
    return detail


def handler(event: dict[str, Any] | None, context: Any = None) -> dict[str, Any]:
    event = event or {}
    briefing_id = str(event.get("briefingId") or event.get("briefing_id") or "").strip()
    if not briefing_id:
        _log("worker_error", error="briefingId is required")
        return {"ok": False, "error": "briefingId is required"}

    started = time.perf_counter()
    _log("worker_start", briefingId=briefing_id)
    try:
        meta = store.get_briefing_meta(briefing_id)
        if meta is None:
            _log("worker_error", briefingId=briefing_id, error="briefing not found")
            return {"ok": False, "briefingId": briefing_id, "error": "briefing not found"}

        request = BriefingRequest.model_validate(meta.get("request") or {})

        agent_started = time.perf_counter()
        outcome = agent.run_briefing(briefing_id, request)
        agent_ms = _elapsed_ms(agent_started)
        verdict = VerdictResult.model_validate(outcome["verdict"])
        script = Script.model_validate(outcome["script"])
        fallback = bool(outcome.get("fallback"))
        step_n = int(outcome.get("steps", 0))
        _log(
            "worker_agent_done",
            briefingId=briefing_id,
            level=verdict.level,
            fallback=fallback,
            steps=step_n,
            agentMs=agent_ms,
        )

        if not fallback:
            step_n += 1
            _append_step(
                briefing_id,
                step_n,
                kind="reasoning",
                title="Strands + Bedrock cascade synthesis",
                detail=_reasoning_detail(request),
                source="bedrock",
                ms=agent_ms,
            )

        step_n += 1
        _append_step(
            briefing_id,
            step_n,
            kind="verdict",
            title=f"Verdict {verdict.level}",
            detail=_verdict_detail(verdict, request),
            source=None,
            ms=0,
        )

        voice_started = time.perf_counter()
        audio_keys: dict[str, str] = {}
        try:
            audio_keys = voice.synthesize(briefing_id, script.en, script.hi)
            audio_detail = "Generated bilingual audio tracks."
        except Exception as exc:  # noqa: BLE001 - audio failure must never lose the verdict
            audio_detail = f"Audio unavailable ({type(exc).__name__}); verdict and scripts saved."
            _log(
                "worker_audio_error",
                briefingId=briefing_id,
                error=f"{type(exc).__name__}: {exc}"[:300],
            )
        voice_ms = _elapsed_ms(voice_started)

        step_n += 1
        _append_step(
            briefing_id,
            step_n,
            kind="audio",
            title="Polly Kajal neural briefing (en-IN + hi-IN)",
            detail=audio_detail,
            source="polly",
            ms=voice_ms,
        )

        store.complete_briefing(briefing_id, verdict, script, audio_keys)
        try:
            store.update_watch_verdict(briefing_id, verdict)
        except Exception as exc:  # noqa: BLE001 - watch refresh is best-effort
            _log("worker_watch_error", briefingId=briefing_id, error=str(exc)[:300])

        total_ms = _elapsed_ms(started)
        result = {
            "ok": True,
            "briefingId": briefing_id,
            "status": "done",
            "level": verdict.level,
            "steps": step_n,
            "fallback": fallback,
            "audio": bool(audio_keys),
            "agentMs": agent_ms,
            "voiceMs": voice_ms,
            "totalMs": total_ms,
        }
        _log("worker_complete", **{key: value for key, value in result.items() if key != "ok"})
        return result
    except Exception as exc:  # noqa: BLE001 - mark briefing error so pollers stop
        error_msg = f"{type(exc).__name__}: {exc}".strip()
        _log(
            "worker_error",
            briefingId=briefing_id,
            error=error_msg[:300],
            ms=_elapsed_ms(started),
        )
        try:
            store.fail_briefing(briefing_id, error_msg[:1000])
        except Exception as store_exc:  # noqa: BLE001
            _log(
                "worker_error_fail_update",
                briefingId=briefing_id,
                error=str(store_exc)[:300],
            )
        return {
            "ok": False,
            "briefingId": briefing_id,
            "status": "error",
            "error": error_msg[:300],
        }
