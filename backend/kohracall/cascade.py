"""Deterministic delay cascade model.

Numbers (delay minutes, predicted timestamps, connection buffers, pickup advice, and
GREEN/AMBER/RED verdicts) are computed strictly here. The Strands agent calls these
functions as tools and explains the output; the LLM cannot alter any number.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from kohracall.catalog import (
    UpstreamReport,
    get_scenario,
    get_train,
    resolve_stop_datetime,
)
from kohracall.models import (
    BriefingRequest,
    Connection,
    ConnectionRisk,
    Model,
    Verdict,
    VerdictResult,
)

# Indian Railways winter Fog Safe Device (FSD) operational speed caps:
# (visibility_upper_bound_metres, max_speed_kmph)
FOG_SPEED_KMPH: list[tuple[float, float]] = [
    (50.0, 60.0),   # Very dense fog: strict signal-caution crawl
    (200.0, 75.0),  # Dense fog: FSD cab-assisted cap
    (500.0, 100.0), # Moderate fog: reduced superfast ceiling
]

DEFAULT_CLEAR_VISIBILITY_M = 2000.0


class SegmentBreakdown(Model):
    from_code: str
    to_code: str
    km: float
    scheduled_minutes: float
    normal_kmph: float
    visibility_m: float
    speed_cap_kmph: float | None = None
    penalty_minutes: float
    recovery_minutes: float = 0.0


class CascadePrediction(Model):
    train_no: str
    train_name: str
    from_code: str
    to_code: str
    to_name: str
    scheduled_departure: str
    scheduled_arrival: str
    predicted_arrival: str
    upstream_anchor_station: str | None = None
    upstream_reported_delay_min: int = 0
    fog_penalty_minutes: int
    slack_recovery_minutes: int
    total_delay_minutes: int
    worst_visibility_m: float
    worst_visibility_station: str
    confidence: Literal["low", "medium", "high"]
    segments: list[SegmentBreakdown]
    summary: str


class TripEvaluation(Model):
    primary: CascadePrediction
    second_leg: CascadePrediction | None = None
    verdict: VerdictResult


def speed_cap_for_visibility(visibility_m: float) -> float | None:
    """Return speed cap in km/h for a given visibility in metres, or None if uncapped."""
    for threshold_m, cap_kmph in FOG_SPEED_KMPH:
        if visibility_m < threshold_m:
            return cap_kmph
    return None


def segment_penalty(km: float, normal_kmph: float, visibility_m: float) -> float:
    """Minutes lost on one segment when fog caps operating speed."""
    if km <= 0 or normal_kmph <= 0:
        return 0.0
    cap = speed_cap_for_visibility(visibility_m)
    if cap is None or cap >= normal_kmph:
        return 0.0
    return (km / cap - km / normal_kmph) * 60.0


def _segment_slack_recovery(
    scheduled_minutes: float,
    normal_kmph: float,
    visibility_m: float,
    running_delay_minutes: float,
) -> float:
    """Conservative recovery on slack-padded terminal approach segments when fog lifts >= 200 m."""
    if running_delay_minutes <= 0 or scheduled_minutes <= 0:
        return 0.0
    if normal_kmph < 45.0 and visibility_m >= 200.0:
        potential = min(10.0, scheduled_minutes * 0.20)
        return min(running_delay_minutes, potential)
    return 0.0


def predict_arrival(
    train_no: str,
    from_code: str,
    to_code: str,
    date: str,
    fog_by_station: dict[str, float] | None = None,
    reports: list[UpstreamReport] | None = None,
    scenario_id: str | None = None,
) -> CascadePrediction:
    """Predict arrival at to_code from upstream reports and corridor visibility."""
    train = get_train(train_no)
    from_idx = train.stop_index(from_code)
    to_idx = train.stop_index(to_code)
    if from_idx >= to_idx:
        raise ValueError(
            f"Invalid stop order on {train_no}: {from_code} must precede {to_code}"
        )

    eff_fog: dict[str, float] = {}
    eff_reports: list[UpstreamReport] = list(reports or [])
    if scenario_id:
        scenario = get_scenario(scenario_id)
        eff_fog.update(scenario.visibility_overrides)
        if not eff_reports:
            eff_reports = list(scenario.reports)
    if fog_by_station:
        eff_fog.update({k.upper(): float(v) for k, v in fog_by_station.items()})

    boarding_stop = train.stops[from_idx]
    dest_stop = train.stops[to_idx]
    sched_dep_dt = resolve_stop_datetime(date, boarding_stop, boarding_stop, prefer="dep")
    sched_arr_dt = resolve_stop_datetime(date, boarding_stop, dest_stop, prefer="arr")

    # Find latest direct upstream report on this train prior to to_idx
    anchor_idx: int | None = None
    anchor_station: str | None = None
    upstream_delay = 0
    for rep in eff_reports:
        if rep.train_no != train_no:
            continue
        try:
            rep_idx = train.stop_index(rep.station)
        except ValueError:
            continue
        if rep_idx < to_idx and (anchor_idx is None or rep_idx >= anchor_idx):
            anchor_idx = rep_idx
            anchor_station = train.stops[rep_idx].code
            upstream_delay = max(0, rep.reported_delay_min)

    # Walk segments after the latest reported checkpoint (to avoid double-counting passed fog),
    # or from origin/boarding if no report exists yet.
    start_idx = anchor_idx if anchor_idx is not None else 0
    running_delay = float(upstream_delay)
    raw_fog_penalty = 0.0
    raw_recovery = 0.0
    segments: list[SegmentBreakdown] = []

    worst_vis = DEFAULT_CLEAR_VISIBILITY_M
    worst_vis_station = train.stops[start_idx].code

    for i in range(start_idx, to_idx):
        s_a = train.stops[i]
        s_b = train.stops[i + 1]
        dt_a = resolve_stop_datetime(date, boarding_stop, s_a, prefer="dep")
        dt_b = resolve_stop_datetime(date, boarding_stop, s_b, prefer="arr")
        sched_min = max(1.0, (dt_b - dt_a).total_seconds() / 60.0)
        seg_km = max(0.0, s_b.km - s_a.km)
        normal_kmph = (seg_km / sched_min) * 60.0 if sched_min > 0 else 0.0

        vis_a = eff_fog.get(s_a.code, DEFAULT_CLEAR_VISIBILITY_M)
        vis_b = eff_fog.get(s_b.code, DEFAULT_CLEAR_VISIBILITY_M)
        seg_vis = min(vis_a, vis_b)
        seg_worst_code = s_a.code if vis_a <= vis_b else s_b.code
        if seg_vis <= worst_vis:
            worst_vis = seg_vis
            worst_vis_station = seg_worst_code

        pen = segment_penalty(seg_km, normal_kmph, seg_vis)
        running_delay += pen
        raw_fog_penalty += pen

        rec = 0.0
        if pen == 0.0:
            rec = _segment_slack_recovery(sched_min, normal_kmph, seg_vis, running_delay)
            running_delay = max(0.0, running_delay - rec)
            raw_recovery += rec

        segments.append(
            SegmentBreakdown(
                from_code=s_a.code,
                to_code=s_b.code,
                km=round(seg_km, 1),
                scheduled_minutes=round(sched_min, 1),
                normal_kmph=round(normal_kmph, 1),
                visibility_m=round(seg_vis, 1),
                speed_cap_kmph=speed_cap_for_visibility(seg_vis),
                penalty_minutes=round(pen, 1),
                recovery_minutes=round(rec, 1),
            )
        )

    total_delay_min = max(0, round(running_delay))
    fog_penalty_min = round(raw_fog_penalty)
    recovery_min = round(raw_recovery)
    pred_arr_dt = sched_arr_dt + timedelta(minutes=total_delay_min)

    has_fog_data = bool(eff_fog)
    if anchor_station and has_fog_data:
        confidence: Literal["low", "medium", "high"] = "high"
    elif has_fog_data or anchor_station:
        confidence = "medium"
    else:
        confidence = "low"

    anchor_part = (
        f"upstream +{upstream_delay}m at {anchor_station}"
        if anchor_station
        else "on-time origin baseline"
    )
    summary = (
        f"{train.train_no} ({from_code}->{to_code}): {anchor_part}, "
        f"+{fog_penalty_min}m fog penalty (min visibility {int(worst_vis)}m near {worst_vis_station}), "
        f"-{recovery_min}m slack recovery => +{total_delay_min}m total "
        f"({sched_arr_dt.strftime('%H:%M')} -> {pred_arr_dt.strftime('%H:%M')})."
    )

    return CascadePrediction(
        train_no=train.train_no,
        train_name=train.name,
        from_code=boarding_stop.code,
        to_code=dest_stop.code,
        to_name=dest_stop.name,
        scheduled_departure=sched_dep_dt.isoformat(),
        scheduled_arrival=sched_arr_dt.isoformat(),
        predicted_arrival=pred_arr_dt.isoformat(),
        upstream_anchor_station=anchor_station,
        upstream_reported_delay_min=upstream_delay,
        fog_penalty_minutes=fog_penalty_min,
        slack_recovery_minutes=recovery_min,
        total_delay_minutes=total_delay_min,
        worst_visibility_m=round(worst_vis, 1),
        worst_visibility_station=worst_vis_station,
        confidence=confidence,
        segments=segments,
        summary=summary,
    )


def connection_risk(
    arrival_iso: str,
    next_departure_iso: str,
    min_transfer: int = 20,
) -> tuple[int, ConnectionRisk]:
    """Return usable transfer buffer minutes (after min_transfer) and LOW/MEDIUM/HIGH risk."""
    arr_dt = datetime.fromisoformat(arrival_iso)
    dep_dt = datetime.fromisoformat(next_departure_iso)
    raw_gap_min = int((dep_dt - arr_dt).total_seconds() // 60)
    buffer_min = raw_gap_min - min_transfer
    if buffer_min < 15:
        return buffer_min, "HIGH"
    if buffer_min < 60:
        return buffer_min, "MEDIUM"
    return buffer_min, "LOW"


def verdict(delay_minutes: int, conn_risk: ConnectionRisk | None) -> Verdict:
    """Compute GREEN / AMBER / RED verdict level."""
    if conn_risk == "HIGH" or delay_minutes >= 120:
        return "RED"
    if conn_risk == "MEDIUM" or delay_minutes >= 30:
        return "AMBER"
    return "GREEN"


def compute_pickup_advice(
    scheduled_arrival_iso: str,
    predicted_arrival_iso: str,
    delay_minutes: int,
    travel_minutes: int = 40,
    station_name: str = "station",
) -> str:
    """Compute actionable station pickup departure advice for family members."""
    sched_arr = datetime.fromisoformat(scheduled_arrival_iso)
    pred_arr = datetime.fromisoformat(predicted_arrival_iso)
    sched_leave = sched_arr - timedelta(minutes=travel_minutes)
    pred_leave = pred_arr - timedelta(minutes=travel_minutes)
    if delay_minutes < 20:
        return (
            f"On track for {station_name} — leave home around {pred_leave.strftime('%H:%M')} "
            f"({travel_minutes} min drive for {pred_arr.strftime('%H:%M')} arrival)."
        )
    return (
        f"Leave home at {pred_leave.strftime('%H:%M')}, not {sched_leave.strftime('%H:%M')} "
        f"({travel_minutes} min drive for {pred_arr.strftime('%H:%M')} arrival at {station_name})."
    )


def default_headline(
    primary: CascadePrediction,
    level: Verdict,
    conn: Connection | None,
) -> str:
    """Deterministic fallback headline matching exact computed times."""
    sched_hm = datetime.fromisoformat(primary.scheduled_arrival).strftime("%H:%M")
    pred_hm = datetime.fromisoformat(primary.predicted_arrival).strftime("%H:%M")
    if level == "RED":
        if conn and conn.risk == "HIGH":
            return (
                f"Don't leave for {primary.to_name} yet — fog near {primary.worst_visibility_station} "
                f"shifts {primary.train_no} arrival from {sched_hm} to {pred_hm}; "
                f"connection {conn.train_no} risk is HIGH."
            )
        return (
            f"Hold pickup for {primary.to_name} — upstream fog shifts {primary.train_no} "
            f"from {sched_hm} to {pred_hm} (+{primary.total_delay_minutes} min)."
        )
    if level == "AMBER":
        return (
            f"Delay building on {primary.train_no} — expected at {primary.to_name} around "
            f"{pred_hm} instead of {sched_hm} (+{primary.total_delay_minutes} min)."
        )
    return (
        f"Corridor clear for {primary.train_no} — expected at {primary.to_name} on time "
        f"around {pred_hm}."
    )


def evaluate_trip(
    request: BriefingRequest,
    fog_by_station: dict[str, float] | None = None,
    reports: list[UpstreamReport] | None = None,
) -> TripEvaluation:
    """Run deterministic cascade evaluation across 1 or 2 legs of a BriefingRequest."""
    scenario_id = request.scenario_id if request.mode == "scenario" else None
    leg1 = request.legs[0]
    primary = predict_arrival(
        train_no=leg1.train_no,
        from_code=leg1.from_,
        to_code=leg1.to,
        date=leg1.date,
        fog_by_station=fog_by_station,
        reports=reports,
        scenario_id=scenario_id,
    )

    second_pred: CascadePrediction | None = None
    conn: Connection | None = None
    if len(request.legs) == 2:
        leg2 = request.legs[1]
        second_pred = predict_arrival(
            train_no=leg2.train_no,
            from_code=leg2.from_,
            to_code=leg2.to,
            date=leg2.date,
            fog_by_station=fog_by_station,
            reports=reports,
            scenario_id=scenario_id,
        )
        buf_min, risk = connection_risk(
            arrival_iso=primary.predicted_arrival,
            next_departure_iso=second_pred.scheduled_departure,
        )
        conn = Connection(train_no=leg2.train_no, buffer_minutes=buf_min, risk=risk)

    level = verdict(primary.total_delay_minutes, conn.risk if conn else None)
    travel_min = request.pickup.travel_minutes if request.pickup else 40
    pickup_text = compute_pickup_advice(
        scheduled_arrival_iso=primary.scheduled_arrival,
        predicted_arrival_iso=primary.predicted_arrival,
        delay_minutes=primary.total_delay_minutes,
        travel_minutes=travel_min,
        station_name=primary.to_name,
    )
    headline = default_headline(primary, level, conn)

    return TripEvaluation(
        primary=primary,
        second_leg=second_pred,
        verdict=VerdictResult(
            level=level,
            headline=headline,
            scheduled_arrival=primary.scheduled_arrival,
            predicted_arrival=primary.predicted_arrival,
            delay_minutes=primary.total_delay_minutes,
            connection=conn,
            pickup_advice=pickup_text,
            confidence=primary.confidence,
        ),
    )
