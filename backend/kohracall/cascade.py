"""Deterministic delay cascade model. The agent calls these as tools; the LLM never sets numbers.

TODO(backend): implement and unit-test (see implementation plan, Backend lane).
"""

from kohracall.models import ConnectionRisk, Verdict


def segment_penalty(km: float, normal_kmph: float, visibility_m: float) -> float:
    """Minutes lost on one segment when fog caps the speed."""
    raise NotImplementedError


def predict_arrival(train_no: str, from_code: str, to_code: str, date: str, scenario_id: str | None):
    """Predicted arrival at to_code from upstream reports and corridor fog."""
    raise NotImplementedError


def connection_risk(arrival_iso: str, next_departure_iso: str, min_transfer: int = 20) -> tuple[int, ConnectionRisk]:
    """Buffer minutes and risk band for a 2-leg trip."""
    raise NotImplementedError


def verdict(delay_minutes: int, conn_risk: ConnectionRisk | None) -> Verdict:
    """GREEN / AMBER / RED from delay and connection risk."""
    raise NotImplementedError
