"""Compare saved alerts with the error register (brief §3.2 step 5).

Called only AFTER the alerts of a test run are saved (frozen). The matching rule is fixed here,
before the register is read:
  an alert matches an error when it is on the same series (for DT-03, the related series of the
  same country also counts) and one of its periods falls between the first modified quarter and the
  quarter just after the last one (a changed value also changes the next quarterly movement).
  An error is found when at least one alert matches it.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .config import REGISTER_DIR, sha256_file
from .periods import q_index

MATCHING_RULE = ("same series (DT-03: related series of the same country); one alert period between the "
                 "first modified quarter and the quarter after the last one")


def read_register(path: Path = REGISTER_DIR / "aegis_error_register.csv") -> dict:
    errors: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            e = errors.setdefault(r["error_id"], {
                "error_id": r["error_id"], "type": r["error_type"], "series_id": r["series_id"],
                "country": r["country"], "periods": [], "expected_anomaly": r["expected_anomaly"],
                "controls": [c.strip() for c in r["controls_tested"].split(",")]})
            e["periods"].append(r["period"])
    return {"sha256": sha256_file(path), "errors": sorted(errors.values(), key=lambda e: e["error_id"])}


def compare(alerts: list[dict], register: dict) -> dict:
    def related(a: dict, e: dict) -> bool:
        return a["series_id"] == e["series_id"] or (a["control_id"] == "DT-03" and a["country"] == e["country"])

    results = []
    for e in register["errors"]:
        lo = min(q_index(p) for p in e["periods"])
        hi = max(q_index(p) for p in e["periods"]) + 1
        linked = [a for a in alerts if related(a, e) and any(lo <= q_index(p) <= hi for p in a["periods"])]
        results.append({**e, "matching_alerts": [a["alert_id"] for a in linked], "found": bool(linked),
                        "expected_control_raised": any(a["control_id"] in e["controls"] for a in linked)})
    matched = {i for r in results for i in r["matching_alerts"]}
    found = sum(r["found"] for r in results)
    n_err, n_al = len(results), len(alerts)
    return {
        "matching_rule": MATCHING_RULE,
        "register_sha256": register["sha256"],
        "errors": results,
        "errors_total": n_err, "errors_found": found, "errors_missed": n_err - found,
        "pct_errors_detected": round(100 * found / n_err, 1) if n_err else 0.0,
        "alerts_total": n_al, "alerts_matching": len(matched),
        "pct_alerts_matching": round(100 * len(matched) / n_al, 1) if n_al else 0.0,
        "other_alerts": [a["alert_id"] for a in alerts if a["alert_id"] not in matched],
    }
