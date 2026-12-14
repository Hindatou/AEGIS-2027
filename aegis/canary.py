"""Effectiveness certificate (control CN-01, team innovation).

At every run, a shadow copy of the run's input receives canary errors at random places (recorded seed).
Stages 2 to 3 run on the shadow copy; each canary must be raised by its expected control. The certificate
goes into the evidence pack. The shadow copy never replaces the run's input or results.

Canaries are placed where the real run raised no alert on that series within two quarters, outside the
first quarters needed for history, so that a real alert cannot be mistaken for a caught canary.
"""
from __future__ import annotations

import io
import random

import pandas as pd

from .config import Config
from .periods import q_index, q_name, q_range
from .stages.detect import stage_detect
from .stages.quality import stage_quality

KINDS = [  # (kind, expected controls)
    ("missing_row", {"DQ-01"}),
    ("duplicate_row", {"DQ-02"}),
    ("out_of_limits", {"DQ-03"}),
    ("repeated_value", {"DT-02"}),
    ("credit_ratio_break", {"DT-03"}),
    ("single_spike", {"DT-01"}),
    ("temporary_shift", {"DT-05"}),
    ("single_country_jump", {"DT-01", "DT-04"}),
]


def _matches(alert: dict, sid: str, country: str, lo: int, hi: int, controls: set) -> bool:
    same = alert["series_id"] == sid or (alert["control_id"] == "DT-03" and alert["country"] == country)
    return same and alert["control_id"] in controls and any(lo <= q_index(p) <= hi + 1 for p in alert["periods"])


def certificate(rows: pd.DataFrame, run_alerts: list[dict], cfg: Config) -> dict:
    C = cfg.profile["canary"]
    scope = cfg.profile["scope"]
    rng = random.Random(C["random_seed"])
    quarters = q_range(scope["first_period"], scope["last_period"])
    hist = cfg.profile["detection"]["unusual_change"]["window"] + 2
    eligible_q = quarters[hist:-2]
    series = sorted(rows["series_id"].unique())
    n_obs = len(rows)
    n = max(len(KINDS), round(n_obs * C["share_of_observations_pct"] / 100))
    busy = {(a["series_id"], q_index(p)) for a in run_alerts for p in a["periods"]}

    def free(sid: str, q: str, span: int = 1) -> bool:
        i = q_index(q)
        return not any((sid, k) in busy for k in range(i - 2, i + span + 2))

    shadow = rows.copy()
    shadow["value"] = shadow["value"].astype(str)
    used_series, canaries, drops, dups = set(), [], [], []
    plan = [KINDS[i % len(KINDS)] for i in range(n)]
    for kind, controls in plan:
        for _ in range(200):
            sid = rng.choice(series)
            if kind in ("credit_ratio_break",) and not sid.startswith("CREDIT_"):
                continue
            q = rng.choice(eligible_q)
            span = 3 if kind == "temporary_shift" else 2 if kind == "repeated_value" else 1
            if sid in used_series and C["max_per_series"] <= 1:
                continue
            if not free(sid, q, span):
                continue
            idx = shadow.index[(shadow.series_id == sid) & (shadow.period == q)]
            if len(idx) != 1 or shadow.at[idx[0], "value"] == "":
                continue
            break
        else:
            canaries.append({"kind": kind, "placed": False})
            continue
        i = idx[0]
        v = float(shadow.at[i, "value"])
        measure = shadow.at[i, "measure"]
        if kind == "missing_row":
            drops.append(i)
        elif kind == "duplicate_row":
            dups.append(i)
        elif kind == "out_of_limits":
            shadow.at[i, "value"] = "-1"
        elif kind == "repeated_value":
            prev = shadow.index[(shadow.series_id == sid) & (shadow.period == q_name(q_index(q) - 1))][0]
            for k in range(span):
                j = shadow.index[(shadow.series_id == sid) & (shadow.period == q_name(q_index(q) + k))][0]
                shadow.at[j, "value"] = shadow.at[prev, "value"]
        elif kind in ("credit_ratio_break", "single_country_jump"):
            shadow.at[i, "value"] = f"{v * 1.12:.6f}"
        elif kind == "single_spike":
            shadow.at[i, "value"] = f"{v * 1.15:.6f}"
        elif kind == "temporary_shift":
            for k in range(span):
                j = shadow.index[(shadow.series_id == sid) & (shadow.period == q_name(q_index(q) + k))][0]
                shadow.at[j, "value"] = f"{float(shadow.at[j, 'value']) * 1.2:.6f}"
        used_series.add(sid)
        canaries.append({"kind": kind, "series_id": sid, "country": shadow.at[i, "country"], "measure": measure,
                         "first_period": q, "last_period": q_name(q_index(q) + span - 1),
                         "expected_controls": sorted(controls), "placed": True})

    parts, last = [], 0
    for i in sorted(dups):
        pos = shadow.index.get_loc(i)
        parts += [shadow.iloc[last:pos + 1], shadow.iloc[[pos]]]
        last = pos + 1
    parts.append(shadow.iloc[last:])
    shadow = pd.concat(parts).drop(index=drops).reset_index(drop=True)

    q = stage_quality(shadow, cfg)
    alerts = q.alerts + stage_detect(q.clean, q.meta, cfg).alerts
    for c in canaries:
        if not c["placed"]:
            c["caught"] = False
            continue
        lo, hi = q_index(c["first_period"]), q_index(c["last_period"])
        hits = [a["alert_id"] for a in alerts if _matches(a, c["series_id"], c["country"], lo, hi, set(c["expected_controls"]))]
        c["caught"], c["caught_by"] = bool(hits), hits
    caught = sum(c["caught"] for c in canaries)
    return {
        "control": "CN-01", "seed": C["random_seed"], "canaries": canaries,
        "placed": sum(c["placed"] for c in canaries), "caught": caught,
        "status": "valid" if caught == len(canaries) else "not valid",
        "note": "Canaries test the controls on a shadow copy; the run's own input and results are unchanged.",
    }
