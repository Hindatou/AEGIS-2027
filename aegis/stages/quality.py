"""Stage 2 – Check data quality (controls DQ-01 to DQ-05).

Input:  loaded rows and the profile
Output: each check's result, alerts for failed checks with the affected data, the clean series
        passed to detection, the reconciliation bridge
Failure handling: DQ-01 to DQ-04 alert and continue; DQ-05 (reconciliation) stops the run.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from ..alerts import make_alert
from ..config import Config
from ..periods import q_index, q_name, q_range


@dataclass
class QualityResult:
    results: list[dict]
    alerts: list[dict]
    clean: dict[str, dict[str, float]]      # series_id -> {period: value}
    meta: dict[str, dict]                   # series_id -> country, measure, unit, names
    bridge: dict
    stop: bool


def stage_quality(rows: pd.DataFrame, cfg: Config) -> QualityResult:
    scope, limits = cfg.profile["scope"], cfg.profile["quality"]["value_limits"]
    expected = q_range(scope["first_period"], scope["last_period"])
    latest = scope["last_period"]
    alerts, clean, meta = [], {}, {}
    n_absent = n_empty = n_dup = n_out = 0
    lagging = []

    for sid, g in rows.groupby("series_id", sort=False):
        first = g.iloc[0]
        meta[sid] = {"country": first["country"], "country_name": first.get("country_name", ""),
                     "measure": first["measure"], "unit": first.get("unit", "")}
        clean[sid], seen = {}, set()
        lo = limits[first["measure"]].get("min", float("-inf"))
        hi = limits[first["measure"]].get("max", float("inf"))
        for _, r in g.iterrows():
            per, val = r["period"], r["value"]
            if per in seen:                                            # DQ-02
                n_dup += 1
                alerts.append(make_alert(
                    reason_code="AN02", reason_label="DUPLICATE", control_id="DQ-02", series_id=sid,
                    country=first["country"], periods=[per], observed_value=val,
                    method="Rule: one row per series and period", score=2, threshold=1, severity="High",
                    observations=[[per, val], [per, val]], factors={"key": f"{sid} | {per}", "rows": 2}))
                continue
            seen.add(per)
            if val == "":                                              # DQ-01, empty value
                n_empty += 1
                alerts.append(make_alert(
                    reason_code="AN01", reason_label="MISSING_PERIOD", control_id="DQ-01", series_id=sid,
                    country=first["country"], periods=[per], observed_value=None,
                    method="Rule: expected periods present and filled", score=1, threshold=0,
                    severity="High" if per == latest else "Medium",
                    observations=[[per, None]], factors={"kind": "missing value in an existing row"}))
                continue
            v = float(val)
            if v < lo or v > hi:                                       # DQ-03
                n_out += 1
                alerts.append(make_alert(
                    reason_code="VAL", reason_label="VALUE_OUT_OF_LIMITS", control_id="DQ-03", series_id=sid,
                    country=first["country"], periods=[per], observed_value=v,
                    method="Rule: value within documented limits", score=v,
                    threshold=f"{lo}–{'∞' if hi == float('inf') else hi}", severity="High",
                    observations=[[per, v]], factors={"limits": [lo, None if hi == float("inf") else hi]}))
                continue
            clean[sid][per] = v
        for per in expected:                                           # DQ-01, absent quarter
            if per not in seen:
                n_absent += 1
                prev = q_name(q_index(per) - 1)
                alerts.append(make_alert(
                    reason_code="AN01", reason_label="MISSING_PERIOD", control_id="DQ-01", series_id=sid,
                    country=first["country"], periods=[per], observed_value=None,
                    method="Rule: expected periods present and filled", score=1, threshold=0,
                    severity="High" if per == latest else "Medium",
                    observations=[[prev, clean[sid].get(prev)], [per, "absent"]],
                    factors={"kind": "latest expected quarter absent" if per == latest
                             else "quarter absent from the file"}))
        if max(seen, key=q_index) != latest:                           # DQ-04
            lagging.append(sid)

    passed = sum(len(v) for v in clean.values())
    bridge = {"rows_received": len(rows), "duplicates_excluded": n_dup, "empty_values_excluded": n_empty,
              "out_of_limits_excluded": n_out, "rows_passed": passed}
    bridge["balanced"] = len(rows) == n_dup + n_empty + n_out + passed

    results = [
        {"id": "DQ-01", "name": "Completeness", "result": "FAIL" if n_absent + n_empty else "PASS",
         "detail": f"{n_absent} absent quarter(s), {n_empty} empty value(s)"},
        {"id": "DQ-02", "name": "Uniqueness", "result": "FAIL" if n_dup else "PASS",
         "detail": f"{n_dup} duplicate row(s)"},
        {"id": "DQ-03", "name": "Validity", "result": "FAIL" if n_out else "PASS",
         "detail": f"{n_out} value(s) outside limits"},
        {"id": "DQ-04", "name": "Timeliness", "result": "FAIL" if lagging else "PASS",
         "detail": f"{len(lagging)} series not reaching {latest}" + (f": {', '.join(lagging)}" if lagging else ""),
         "lagging_series": lagging},
        {"id": "DQ-05", "name": "Reconciliation", "result": "PASS" if bridge["balanced"] else "FAIL",
         "detail": f"{len(rows)} in = {n_dup} duplicate + {n_empty} empty + {n_out} out of limits + {passed} passed"},
    ]
    return QualityResult(results=results, alerts=alerts, clean=clean, meta=meta, bridge=bridge,
                         stop=not bridge["balanced"])
