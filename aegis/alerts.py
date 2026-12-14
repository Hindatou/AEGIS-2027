"""Alert record shared by every stage (brief §5.2).

alert_id is stable across runs (reason code, series, period) so that a replay can compare alert IDs;
the run identifier is stored alongside it.
"""
from __future__ import annotations

from typing import Any


def make_alert(*, reason_code: str, reason_label: str, control_id: str, series_id: str, country: str,
               periods: list[str], observed_value: Any, method: str, score: float | None,
               threshold: Any, severity: str, observations: list[list[Any]], factors: dict | None = None,
               expected_range: list[float] | None = None) -> dict:
    key_period = periods[-1] if reason_code == "AN07" else periods[0]
    return {
        "alert_id": f"{reason_code}-{series_id}-{key_period.replace('-', '')}",
        "reason_code": reason_code,
        "reason_label": reason_label,
        "control_id": control_id,
        "series_id": series_id,
        "country": country,
        "period": key_period,
        "periods": periods,
        "observed_value": observed_value,
        "method": method,
        "score": score,
        "threshold": threshold,
        "severity": severity,
        "expected_range": expected_range,
        "factors": factors or {},
        "observations": observations,
        "review_status": "New",
    }
