"""Strands agent: calls deterministic tools, writes the bilingual fog-delay briefing.

The LLM never computes numbers. Five @tool wrappers expose the curated timetable,
fog visibility, simulated upstream reports, the deterministic cascade, and the
connection-risk assessment. Each tool call logs a live Step so GET /briefings/{id}
streams progress. The final VerdictResult is always recomputed in cascade.py, and
any Bedrock error/timeout falls back to a deterministic bilingual template.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from strands import Agent, tool
from strands.models.bedrock import BedrockModel

from kohracall import cascade, fog, store
from kohracall.cascade import TripEvaluation
from kohracall.catalog import IST, get_scenario, get_train, resolve_stop_datetime
from kohracall.models import (
    BriefingRequest,
    LegInput,
    Script,
    Step,
    StepSource,
    VerdictResult,
)

DEFAULT_MODEL_ID = "us.amazon.nova-pro-v1:0"
MODEL_ID = os.environ.get("MODEL_ID") or DEFAULT_MODEL_ID
AGENT_TIMEOUT_SECONDS = float(os.environ.get("AGENT_TIMEOUT_SECONDS", "45"))

MAX_SCRIPT_WORDS = 70
DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

VERDICT_LABEL_EN: dict[str, str] = {
    "RED": "Red alert",
    "AMBER": "Amber watch",
    "GREEN": "Green clear",
}
VERDICT_LABEL_HI: dict[str, str] = {
    "RED": "रेड अलर्ट",
    "AMBER": "एम्बर चेतावनी",
    "GREEN": "ग्रीन क्लियर",
}
RISK_LABEL_HI: dict[str, str] = {
    "HIGH": "अधिक",
    "MEDIUM": "मध्यम",
    "LOW": "कम",
}

SYSTEM_PROMPT = (
    "You are KohraCall, a winter fog-delay rail copilot for overnight Indian rail "
    "passengers and their families.\n"
    "Always call these five tools in order before answering: get_schedule, "
    "get_corridor_fog, get_upstream_reports, compute_cascade, assess_connection.\n"
    "Use ONLY the deterministic numbers returned by the tools. Never invent or alter "
    "delay minutes, predicted arrival times, connection buffers, risk levels, pickup "
    "departure times, or verdicts.\n"
    "If upstream reports are marked simulated, say they are simulated demo data.\n"
    "Return structured output with headline, script_en (at most 70 words), and "
    "script_hi in Devanagari (at most 70 words). Use 24-hour HH:MM times and numeric "
    "delay minutes matching the tool outputs verbatim in both scripts. The headline "
    "must quote the exact predicted arrival time HH:MM and state the pickup or connection action."
)


class BriefingNarrative(BaseModel):
    """Structured output the Strands agent must return."""

    headline: str = Field(
        description=(
            "One concise English sentence quoting the exact predicted arrival HH:MM "
            "from the tools and the pickup or connection action."
        )
    )
    script_en: str = Field(
        description=(
            "Spoken English briefing, at most 70 words, quoting the exact delay minutes, "
            "arrival time, and pickup departure time."
        )
    )
    script_hi: str = Field(
        description=(
            "Natural, grammatically accurate spoken Hindi briefing in Devanagari script "
            "(standard spelling like ट्रेन, नई दिल्ली, समय पर, मिनट, बजे, घर से निकलें — "
            "no typos or repeated words, and never start with 'अनुसूचित'), at most 70 words, "
            "quoting the same exact 24-hour HH:MM times and delay minutes."
        )
    )


# ---------------------------------------------------------------------------
# Formatting / deterministic helpers
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def _fmt_hm(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%H:%M")


def _model_id() -> str:
    return os.environ.get("MODEL_ID") or MODEL_ID


def _limit_words(text: str, limit: int = MAX_SCRIPT_WORDS) -> str:
    words = text.split()
    if len(words) <= limit:
        return text.strip()
    return " ".join(words[:limit]).rstrip(".,;:") + "."


def _pickup_minutes(request: BriefingRequest) -> int:
    return request.pickup.travel_minutes if request.pickup else 40


def _pickup_leave_hm(verdict: VerdictResult, request: BriefingRequest) -> tuple[str, str]:
    travel = timedelta(minutes=_pickup_minutes(request))
    pred_arr = datetime.fromisoformat(verdict.predicted_arrival)
    sched_arr = datetime.fromisoformat(verdict.scheduled_arrival)
    return (
        (pred_arr - travel).strftime("%H:%M"),
        (sched_arr - travel).strftime("%H:%M"),
    )


def _normalize_digits(text: str) -> str:
    """Convert Devanagari digits (०-९) to ASCII digits (0-9) for numeric checks."""
    return text.translate(DEVANAGARI_DIGITS)


def _time_in_text(text: str, hm: str) -> bool:
    normalized = _normalize_digits(text)
    variants = {hm, hm.lstrip("0") or hm}
    return any(value in normalized for value in variants)


def _mentions_required_numbers(
    text: str,
    verdict: VerdictResult,
    request: BriefingRequest,
    *,
    require_scheduled: bool = False,
) -> bool:
    """Require the exact predicted arrival, pickup departure, and delay minutes."""
    normalized = _normalize_digits(text)
    if not _time_in_text(normalized, _fmt_hm(verdict.predicted_arrival)):
        return False
    if require_scheduled and verdict.delay_minutes > 0 and not _time_in_text(
        normalized, _fmt_hm(verdict.scheduled_arrival)
    ):
        return False
    pred_leave_hm, _ = _pickup_leave_hm(verdict, request)
    if not _time_in_text(normalized, pred_leave_hm):
        return False
    return not (verdict.delay_minutes > 0 and str(verdict.delay_minutes) not in normalized)


def _clean_script(
    candidate: str,
    fallback: str,
    verdict: VerdictResult,
    request: BriefingRequest,
    *,
    require_devanagari: bool = False,
) -> str:
    """Use the LLM wording only if it keeps the deterministic numbers; else fallback."""
    text = (candidate or "").strip()
    if not text:
        return fallback
    if require_devanagari and not DEVANAGARI_RE.search(text):
        return fallback
    # Hindi briefings must also quote the scheduled arrival when a delay shifts it.
    if not _mentions_required_numbers(
        text, verdict, request, require_scheduled=require_devanagari
    ):
        return fallback
    return _limit_words(text, MAX_SCRIPT_WORDS)


def _fallback_script_en(evaluation: TripEvaluation, request: BriefingRequest) -> str:
    verdict = evaluation.verdict
    primary = evaluation.primary
    if verdict.delay_minutes > 0:
        arrival = (
            f"Arrival at {primary.to_name} shifts from "
            f"{_fmt_hm(verdict.scheduled_arrival)} to {_fmt_hm(verdict.predicted_arrival)} "
            f"({verdict.delay_minutes} minutes delay)."
        )
    else:
        arrival = (
            f"Arrival at {primary.to_name} is expected on time around "
            f"{_fmt_hm(verdict.predicted_arrival)}."
        )
    parts = [
        (f"KohraCall {VERDICT_LABEL_EN[verdict.level]} for "
        f"{primary.train_no} {primary.train_name}."),
        (f"Minimum visibility is {round(primary.worst_visibility_m)} metres near "
        f"{primary.worst_visibility_station}."),
        arrival,
    ]
    if verdict.connection is not None:
        parts.append(
            f"Connection {verdict.connection.train_no} risk is "
            f"{verdict.connection.risk} with {verdict.connection.buffer_minutes} "
            "minutes buffer."
        )
    parts.append(f"Pickup: {verdict.pickup_advice}")
    if request.mode == "scenario":
        parts.append("Upstream delay reports are simulated for this demo.")
    return _limit_words(" ".join(parts), MAX_SCRIPT_WORDS)


def _fallback_script_hi(evaluation: TripEvaluation, request: BriefingRequest) -> str:
    verdict = evaluation.verdict
    primary = evaluation.primary
    pred_leave_hm, sched_leave_hm = _pickup_leave_hm(verdict, request)
    travel = _pickup_minutes(request)
    if verdict.delay_minutes > 0:
        arrival = (
            f"{primary.to_name} पहुंचने का समय {_fmt_hm(verdict.scheduled_arrival)} से "
            f"बदलकर {_fmt_hm(verdict.predicted_arrival)} हो गया है, कुल "
            f"{verdict.delay_minutes} मिनट की देरी।"
        )
    else:
        arrival = (
            f"{primary.to_name} पहुंचने का समय लगभग "
            f"{_fmt_hm(verdict.predicted_arrival)} पर सामान्य रहेगा।"
        )
    parts = [
        (f"कोहरा-कॉल {VERDICT_LABEL_HI[verdict.level]}: ट्रेन {primary.train_no} "
        f"{primary.train_name}।"),
        (f"{primary.worst_visibility_station} के पास न्यूनतम दृश्यता "
        f"{round(primary.worst_visibility_m)} मीटर है।"),
        arrival,
    ]
    if verdict.connection is not None:
        risk_hi = RISK_LABEL_HI.get(verdict.connection.risk, verdict.connection.risk)
        parts.append(
            f"आगे की ट्रेन {verdict.connection.train_no} का कनेक्शन जोखिम {risk_hi} है, "
            f"बफर {verdict.connection.buffer_minutes} मिनट।"
        )
    if verdict.delay_minutes >= 20:
        parts.append(
            f"पिकअप के लिए घर से {pred_leave_hm} बजे निकलें, {sched_leave_hm} बजे नहीं "
            f"({travel} मिनट की ड्राइव)।"
        )
    else:
        parts.append(
            f"पिकअप के लिए घर से लगभग {pred_leave_hm} बजे निकलें "
            f"({travel} मिनट की ड्राइव)।"
        )
    if request.mode == "scenario":
        parts.append("अपस्ट्रीम देरी रिपोर्ट डेमो के लिए सिम्युलेटेड हैं।")
    return _limit_words(" ".join(parts), MAX_SCRIPT_WORDS)


# ---------------------------------------------------------------------------
# Run state + Strands @tool definitions
# ---------------------------------------------------------------------------


class _RunState:
    """Per-briefing state shared by the tools: step counter + cached fog/cascade."""

    def __init__(self, briefing_id: str, request: BriefingRequest) -> None:
        self.briefing_id = briefing_id
        self.request = request
        self.step_n = 0
        self._lock = threading.Lock()
        self._cancelled = False
        self._visibility: dict[str, float] | None = None
        self._evaluation: TripEvaluation | None = None

    def cancel(self) -> None:
        """Stop any late-running background tool threads from appending further steps."""
        with self._lock:
            self._cancelled = True

    @property
    def scenario_id(self) -> str | None:
        return self.request.scenario_id if self.request.mode == "scenario" else None

    def visibility(self) -> dict[str, float]:
        if self._visibility is None:
            self._visibility = fog.visibility_for_request(self.request)
        return self._visibility

    def evaluation(self) -> TripEvaluation:
        if self._evaluation is None:
            self._evaluation = cascade.evaluate_trip(
                self.request, fog_by_station=self.visibility()
            )
        return self._evaluation

    def log_step(
        self,
        *,
        kind: Literal["tool", "reasoning", "verdict", "audio"],
        title: str,
        detail: str,
        source: StepSource | None,
        ms: int,
        allow_after_cancel: bool = False,
    ) -> Step | None:
        with self._lock:
            if self._cancelled and not allow_after_cancel:
                return None
            self.step_n += 1
            step = Step(
                n=self.step_n,
                kind=kind,
                title=title,
                detail=detail,
                source=source,
                ms=max(0, int(ms)),
                at=_now_iso(),
            )
            store.append_step(self.briefing_id, step)
            return step


def _leg_schedule(leg: LegInput) -> dict[str, Any]:
    train = get_train(leg.train_no)
    from_idx = train.stop_index(leg.from_)
    to_idx = train.stop_index(leg.to)
    if from_idx >= to_idx:
        raise ValueError(
            f"Invalid stop order on {train.train_no}: {leg.from_} must precede {leg.to}"
        )
    boarding = train.stops[from_idx]
    destination = train.stops[to_idx]
    dep_dt = resolve_stop_datetime(leg.date, boarding, boarding, prefer="dep")
    arr_dt = resolve_stop_datetime(leg.date, boarding, destination, prefer="arr")
    return {
        "trainNo": train.train_no,
        "trainName": train.name,
        "from": boarding.code,
        "fromName": boarding.name,
        "to": destination.code,
        "toName": destination.name,
        "date": leg.date,
        "scheduledDeparture": dep_dt.isoformat(timespec="seconds"),
        "scheduledArrival": arr_dt.isoformat(timespec="seconds"),
    }


def _build_tools(state: _RunState) -> list[Any]:
    """Build the five Strands tools bound to this briefing request + state."""
    request = state.request
    leg_numbers = " & ".join(leg.train_no for leg in request.legs)
    primary_train = get_train(request.legs[0].train_no)

    @tool
    def get_schedule() -> str:
        """Load curated IRCTC/NTES timetables (departure and arrival) for every leg of this trip."""
        started = time.perf_counter()
        schedules = [_leg_schedule(leg) for leg in request.legs]
        parts = [
            f"{item['trainNo']} {item['trainName']} "
            f"({item['from']} {_fmt_hm(item['scheduledDeparture'])} -> "
            f"{item['to']} {_fmt_hm(item['scheduledArrival'])})"
            for item in schedules
        ]
        detail = "Loaded " + " and onward ".join(parts) + "."
        state.log_step(
            kind="tool",
            title=f"get_schedule {leg_numbers}",
            detail=detail,
            source="schedule",
            ms=_elapsed_ms(started),
        )
        return json.dumps({"legs": schedules}, ensure_ascii=False)

    @tool
    def get_corridor_fog() -> str:
        """Get visibility in metres for each corridor station from scenario overrides or cached Open-Meteo."""
        started = time.perf_counter()
        visibility = state.visibility()
        stations = fog.stations_for_legs(request.legs)
        ordered = [
            (code, float(visibility.get(code, cascade.DEFAULT_CLEAR_VISIBILITY_M)))
            for code in stations
        ]
        fog_parts = [f"{code} {round(m)}m" for code, m in ordered if m < 500.0]
        clear_parts = [f"{code} {round(m)}m" for code, m in ordered if m >= 500.0]
        if fog_parts:
            detail = f"Dense fog pocket: {', '.join(fog_parts)}"
            if clear_parts:
                detail += f"; clearer at {', '.join(clear_parts)}"
        elif ordered:
            worst_code, worst_m = min(ordered, key=lambda item: item[1])
            visibility_list = ", ".join(f"{code} {round(m)}m" for code, m in ordered)
            detail = (
                f"Corridor clear; lowest visibility {worst_code} {round(worst_m)}m "
                f"({visibility_list})"
            )
        else:
            detail = "No corridor stations resolved"
        if state.scenario_id:
            detail = f"Simulated scenario fog ({state.scenario_id}) — {detail}."
            source: StepSource = "scenario"
        else:
            detail += "."
            source = "open-meteo"
        state.log_step(
            kind="tool",
            title=f"get_corridor_fog {primary_train.corridor_id}",
            detail=detail,
            source=source,
            ms=_elapsed_ms(started),
        )
        payload = {
            "corridorId": primary_train.corridor_id,
            "scenarioId": state.scenario_id,
            "simulated": bool(state.scenario_id),
            "visibilityM": dict(ordered),
        }
        return json.dumps(payload, ensure_ascii=False)

    @tool
    def get_upstream_reports() -> str:
        """Get upstream train delay reports. Scenario reports are simulated demo data; custom trips have none."""
        started = time.perf_counter()
        reports = list(get_scenario(state.scenario_id).reports) if state.scenario_id else []
        if reports:
            summary = "; ".join(
                f"{report.train_no} at {report.station} +{report.reported_delay_min}m"
                for report in reports
            )
            detail = f"Simulated demo report: {summary}."
            source: StepSource | None = "scenario"
        else:
            detail = (
                "No live upstream delay reports available; using on-time origin "
                "baseline from the schedule."
            )
            source = None
        state.log_step(
            kind="tool",
            title=f"get_upstream_reports {primary_train.train_no}",
            detail=detail,
            source=source,
            ms=_elapsed_ms(started),
        )
        payload = {
            "simulated": bool(reports),
            "reports": [
                report.model_dump(by_alias=True, exclude_none=True) for report in reports
            ],
        }
        return json.dumps(payload, ensure_ascii=False)

    @tool
    def compute_cascade() -> str:
        """Run the deterministic fog-delay cascade: upstream delay, fog penalty, slack recovery, predicted arrival, delay minutes, and verdict."""
        started = time.perf_counter()
        evaluation = state.evaluation()
        primary = evaluation.primary
        state.log_step(
            kind="tool",
            title=f"compute_cascade {primary.train_no} {primary.from_code}->{primary.to_code}",
            detail=primary.summary,
            source="schedule",
            ms=_elapsed_ms(started),
        )
        payload = {
            "primary": primary.model_dump(by_alias=True),
            "secondLeg": (
                evaluation.second_leg.model_dump(by_alias=True)
                if evaluation.second_leg is not None
                else None
            ),
            "verdict": evaluation.verdict.model_dump(by_alias=True),
        }
        return json.dumps(payload, ensure_ascii=False)

    @tool
    def assess_connection() -> str:
        """Assess the onward connection transfer buffer (after 20 min transfer) and LOW/MEDIUM/HIGH risk from the predicted arrival and next departure."""
        started = time.perf_counter()
        evaluation = state.evaluation()
        connection = evaluation.verdict.connection
        second_leg = evaluation.second_leg
        if connection is None or second_leg is None:
            state.log_step(
                kind="tool",
                title=f"assess_connection {evaluation.primary.train_no} single-leg",
                detail=(
                    "Single-leg trip: no onward connection to assess; verdict follows "
                    "primary arrival delay only."
                ),
                source="schedule",
                ms=_elapsed_ms(started),
            )
            return json.dumps(
                {"connection": None, "note": "single-leg trip; no onward connection"},
                ensure_ascii=False,
            )

        primary = evaluation.primary
        junction = second_leg.from_code
        predicted_hm = _fmt_hm(primary.predicted_arrival)
        departure_hm = _fmt_hm(second_leg.scheduled_departure)
        detail = (
            f"{primary.train_no} predicted at {junction} {predicted_hm} vs "
            f"{connection.train_no} departure {departure_hm} "
            f"({connection.buffer_minutes:+d}m buffer after 20m transfer) "
            f"=> {connection.risk} risk."
        )
        state.log_step(
            kind="tool",
            title=f"assess_connection {junction} -> {connection.train_no}",
            detail=detail,
            source="schedule",
            ms=_elapsed_ms(started),
        )
        payload = {
            "junction": junction,
            "connection": connection.model_dump(by_alias=True),
            "predictedArrival": primary.predicted_arrival,
            "nextScheduledDeparture": second_leg.scheduled_departure,
            "predictedArrivalTime": predicted_hm,
            "nextDepartureTime": departure_hm,
        }
        return json.dumps(payload, ensure_ascii=False)

    return [get_schedule, get_corridor_fog, get_upstream_reports, compute_cascade, assess_connection]


# ---------------------------------------------------------------------------
# Strands invocation + deterministic completion
# ---------------------------------------------------------------------------


def _user_prompt(request: BriefingRequest) -> str:
    payload = request.model_dump(by_alias=True, exclude_none=True)
    return (
        "Generate a winter fog-delay briefing for this trip request:\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n"
        "Call the five tools in order, then return the structured briefing "
        "(headline, script_en, script_hi) using only the tool-returned numbers."
    )


def _build_agent(tools: list[Any]) -> Any:
    model = BedrockModel(model_id=_model_id(), temperature=0.2)
    return Agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        callback_handler=None,
    )


def _invoke_agent(
    agent_instance: Any,
    prompt: str,
    cancel_signal: threading.Event,
) -> Any:
    timeout = AGENT_TIMEOUT_SECONDS
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(
        agent_instance,
        prompt,
        structured_output_model=BriefingNarrative,
        cancel_signal=cancel_signal,
    )
    try:
        return future.result(timeout=timeout)
    except FutureTimeoutError as exc:
        cancel_signal.set()
        future.cancel()
        raise TimeoutError(f"Bedrock agent timed out after {timeout:g}s") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _coerce_request(request: dict | BriefingRequest) -> BriefingRequest:
    if isinstance(request, BriefingRequest):
        return request
    return BriefingRequest.model_validate(request)


def _finish_with_narrative(state: _RunState, narrative: BriefingNarrative) -> dict[str, Any]:
    request = state.request
    evaluation = cascade.evaluate_trip(request, fog_by_station=state.visibility())
    verdict = evaluation.verdict
    predicted_hm = _fmt_hm(verdict.predicted_arrival)
    llm_headline = (narrative.headline or "").strip()
    if llm_headline and predicted_hm in llm_headline:
        verdict = verdict.model_copy(update={"headline": llm_headline})
    fallback_en = _fallback_script_en(evaluation, request)
    fallback_hi = _fallback_script_hi(evaluation, request)
    script_en = _clean_script(
        narrative.script_en, fallback_en, verdict, request
    )
    # Nova Pro's short "on time" Hindi wording tends to be ungrammatical; the
    # deterministic Hindi template is cleaner and keeps the exact numbers.
    if verdict.level == "GREEN":
        script_hi = fallback_hi
    else:
        script_hi = _clean_script(
            narrative.script_hi,
            fallback_hi,
            verdict,
            request,
            require_devanagari=True,
        )
    return {
        "verdict": verdict,
        "script": Script(en=script_en, hi=script_hi),
        "steps": state.step_n,
        "fallback": False,
    }


def _finish_fallback(state: _RunState, exc: Exception) -> dict[str, Any]:
    started = time.perf_counter()
    request = state.request
    evaluation = cascade.evaluate_trip(request, fog_by_station=state.visibility())
    error_text = f"{type(exc).__name__}: {exc}".strip()
    state.log_step(
        kind="reasoning",
        title="Fallback: deterministic cascade briefing",
        detail=(
            f"Bedrock unavailable ({error_text[:180]}); completed deterministically "
            "from the cascade with a bilingual template."
        ),
        source="schedule",
        ms=_elapsed_ms(started),
        allow_after_cancel=True,
    )
    return {
        "verdict": evaluation.verdict,
        "script": Script(
            en=_fallback_script_en(evaluation, request),
            hi=_fallback_script_hi(evaluation, request),
        ),
        "steps": state.step_n,
        "fallback": True,
    }


def run_briefing(briefing_id: str, request: dict | BriefingRequest) -> dict[str, Any]:
    """Run the agent for one briefing and return verdict + scripts.

    Returns ``{"verdict": VerdictResult, "script": Script, "steps": int, "fallback": bool}``
    where ``steps`` is the number of timeline steps appended and ``fallback`` tells the
    worker whether Bedrock failed and a fallback reasoning step was already logged.
    """
    parsed = _coerce_request(request)
    state = _RunState(briefing_id, parsed)
    tools = _build_tools(state)
    cancel_signal = threading.Event()
    try:
        agent_instance = _build_agent(tools)
        result = _invoke_agent(agent_instance, _user_prompt(parsed), cancel_signal)
        narrative = getattr(result, "structured_output", None)
        if isinstance(narrative, dict):
            narrative = BriefingNarrative.model_validate(narrative)
        if not isinstance(narrative, BriefingNarrative):
            raise TypeError("Agent returned no structured narrative")
    except Exception as exc:  # noqa: BLE001 - any Bedrock/agent failure must fall back deterministically
        cancel_signal.set()
        state.cancel()
        return _finish_fallback(state, exc)
    return _finish_with_narrative(state, narrative)
