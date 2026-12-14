"""Stage 3 – Detect anomalies (controls DT-01 to DT-05).

Four method families (brief §5.1):
  predefined rules      DT-02 stale series, DT-03 cross-series consistency (plus DQ rules in stage 2)
  univariate            DT-01 robust z-score of the quarterly log change (median, MAD x 1.4826)
  comparison group      DT-04 peer divergence, same quarter, robust z-score across countries
  change over time      DT-05 sustained level change: after a robust jump, does the level stay away
                        from the path extrapolated from the series' own history?

Input:  clean series from stage 2, series metadata, the profile
Output: alerts with method, score, threshold, expected range, severity and supporting observations;
        abstentions (a method that could not run, and why)
Failure handling: a method lacking history abstains for that series and the abstention is recorded;
the other methods continue (brief App. C.1).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..alerts import make_alert
from ..config import Config
from ..periods import q_index, q_name


@dataclass
class DetectResult:
    alerts: list[dict]
    abstentions: list[dict] = field(default_factory=list)


def robust(values) -> tuple[float, float]:
    a = np.asarray(values, dtype=float)
    med = float(np.median(a))
    return med, float(np.median(np.abs(a - med)) * 1.4826)


def r2(x: float) -> float:
    return round(float(x), 2)


def _ordered(series: dict[str, float]) -> list[str]:
    return sorted(series, key=q_index)


def _changes(series: dict[str, float], exclude: set[str]) -> dict[str, float]:
    """Quarterly log changes between consecutive quarters; quarters flagged stale are left out."""
    ps, out = _ordered(series), {}
    for a, b in zip(ps, ps[1:]):
        if q_index(b) - q_index(a) == 1 and b not in exclude and a not in exclude:
            out[b] = math.log(series[b] / series[a])
    return out


def stage_detect(clean: dict[str, dict[str, float]], meta: dict[str, dict], cfg: Config) -> DetectResult:
    det = cfg.profile["detection"]
    U, S, X, P, C = det["unusual_change"], det["stale"], det["cross_series"], det["peers"], det["sustained_shift"]
    alerts, abst = [], []

    # ---------------- DT-02 stale series (AN05): values repeated unchanged
    stale_q: dict[str, set[str]] = {}
    for sid, s in clean.items():
        ps, run = _ordered(s), []
        stale_q[sid] = set()

        def flush():
            if len(run) >= S["min_repeats"]:
                stale_q[sid].update(run)
                before = q_name(q_index(run[0]) - 1)
                alerts.append(make_alert(
                    reason_code="AN05", reason_label="STALE_SERIES", control_id="DT-02", series_id=sid,
                    country=meta[sid]["country"], periods=list(run), observed_value=s[run[0]],
                    method="Rule: consecutive unchanged values", score=len(run), threshold=S["min_repeats"],
                    severity="Medium", observations=[[p, s[p]] for p in [before, *run]],
                    factors={"repeated_value": s[run[0]], "repeated_quarters": len(run)}))
            run.clear()

        for a, b in zip(ps, ps[1:]):
            if q_index(b) - q_index(a) == 1 and s[b] == s[a]:
                run.append(b)
            else:
                flush()
        flush()

    # ---------------- DT-03 cross-series consistency (AN07): implied GDP moves smoothly
    for sid in [k for k in clean if meta[k]["measure"] == "credit"]:
        rid = sid.replace("CREDIT_", "RATIO_")
        c, r = clean[sid], clean.get(rid, {})
        for q in _ordered(c):
            p = q_name(q_index(q) - 1)
            if any(x is None for x in (c.get(p), r.get(p), r.get(q))):
                continue
            chg = ((c[q] / r[q]) / (c[p] / r[p]) - 1) * 100
            if abs(chg) > X["tolerance_pct"]:
                alerts.append(make_alert(
                    reason_code="AN07", reason_label="CROSS_SERIES_INCONSISTENCY", control_id="DT-03",
                    series_id=sid, country=meta[sid]["country"], periods=[p, q], observed_value=c[q],
                    method="Rule: implied GDP = credit / ratio x 100 moves within tolerance",
                    score=r2(abs(chg)), threshold=X["tolerance_pct"], severity="High",
                    observations=[[f"{sid} {p}", c[p]], [f"{sid} {q}", c[q]], [f"{rid} {p}", r[p]], [f"{rid} {q}", r[q]]],
                    factors={"related_series": rid, "implied_gdp_change_pct": r2(chg)}))

    # ---------------- DT-01 unusual change (AN03) and DT-05 sustained level change (AN04)
    for sid, s in clean.items():
        ch = _changes(s, stale_q[sid])
        keys = sorted(ch, key=q_index)
        if len(keys) < U["min_history"] + 1:
            abst.append({"control_id": "DT-01", "series_id": sid, "reason": "history too short"})
            continue
        jumps = []
        for i, q in enumerate(keys):
            hist = [ch[k] for k in keys[max(0, i - U["window"]):i]]
            if len(hist) < U["min_history"]:
                continue
            med, sd = robust(hist)
            if sd == 0:
                continue
            z = (ch[q] - med) / sd
            if abs(z) > U["threshold"]:
                jumps.append({"q": q, "z": z, "med": med, "sd": sd, "chg": ch[q]})
        used = set()
        ps = _ordered(s)
        for j in jumps:
            q = j["q"]
            if q in used:
                continue
            prev = q_name(q_index(q) - 1)
            base = math.log(s[prev])
            # residual of the log level against the path extrapolated from before the jump
            res, k = [], ps.index(q)
            for h, p in enumerate(ps[k:]):
                if q_index(p) - q_index(q) != h:
                    break
                res.append(math.log(s[p]) - (base + (h + 1) * j["med"]))
            first = res[0]
            duration = 0                              # quarters the gap keeps its sign and size
            for x in res:
                if math.copysign(1, x) == math.copysign(1, first) and abs(x) >= C["persistence_ratio"] * abs(first):
                    duration += 1
                else:
                    break
            factors = {"observed_change_pct": r2((math.exp(j["chg"]) - 1) * 100),
                       "typical_change_pct": r2((math.exp(j["med"]) - 1) * 100),
                       "robust_sd_pct": r2(j["sd"] * 100), "window": U["window"]}
            lo = s[prev] * math.exp(j["med"] - U["threshold"] * j["sd"])
            hi = s[prev] * math.exp(j["med"] + U["threshold"] * j["sd"])
            window_obs = [[p, s[p]] for p in ps if q_index(q) - 4 <= q_index(p) <= q_index(q) + 1]
            returned = duration < len(res)            # the level came back to its path
            if returned and C["min_duration"] <= duration <= C["max_duration"]:
                periods = ps[k:k + duration]
                end = q_name(q_index(periods[-1]) + 1)
                used.add(end)                         # the return to the path is part of the same event
                level = r2((math.exp(float(np.median(res[:duration]))) - 1) * 100)
                # block = the level comes back in one jump of similar size (typical of an error);
                # gradual = it fades back over several quarters (typical of a recovery)
                back = (ch.get(end, j["med"]) - j["med"]) / (j["chg"] - j["med"])
                shape = "block" if -2 <= back <= -0.5 else "gradual"
                alerts.append(make_alert(
                    reason_code="AN04", reason_label="PERSISTENT_SHIFT", control_id="DT-05", series_id=sid,
                    country=meta[sid]["country"], periods=periods, observed_value=s[q],
                    method="Sustained level change: robust jump, level away from the extrapolated path, then back",
                    score=r2(abs(j["z"])), threshold=U["threshold"], severity="High",
                    observations=[[p, s[p]] for p in ps if q_index(q) - 2 <= q_index(p) <= q_index(end)],
                    factors={**factors, "shift_start": q, "quarters_shifted": duration,
                             "level_change_pct": level, "returns_in": end, "return_shape": shape},
                    expected_range=[r2(lo), r2(hi)]))
            else:
                if returned and duration == 1:
                    nxt = q_name(q_index(q) + 1)
                    used.add(nxt)
                    factors["reversal_in"] = nxt
                factors["level_kept"] = not returned or duration > C["max_duration"]
                alerts.append(make_alert(
                    reason_code="AN03", reason_label="POINT_SPIKE", control_id="DT-01", series_id=sid,
                    country=meta[sid]["country"], periods=[q], observed_value=s[q],
                    method="Robust z-score (median, MAD x 1.4826) of the quarterly log change vs own history",
                    score=r2(abs(j["z"])), threshold=U["threshold"],
                    severity="High" if abs(j["z"]) >= U["high_from"] else "Medium",
                    observations=window_obs, factors=factors, expected_range=[r2(lo), r2(hi)]))

    # ---------------- DT-04 peer divergence (AN06): same measure, same quarter, other countries
    by_measure: dict[str, list[str]] = {}
    for sid in clean:
        by_measure.setdefault(meta[sid]["measure"], []).append(sid)
    for measure, sids in by_measure.items():
        ch = {s: _changes(clean[s], stale_q[s]) for s in sids}
        quarters = sorted({q for s in sids for q in ch[s]}, key=q_index)
        for q in quarters:
            dev = {}
            for s in sids:
                if q not in ch[s]:
                    continue
                hist = [ch[s][k] for k in sorted(ch[s], key=q_index) if q_index(k) < q_index(q)][-U["window"]:]
                if len(hist) >= U["min_history"]:
                    dev[s] = ch[s][q] - float(np.median(hist))   # centred on the country's own usual change
            if len(dev) < P["min_countries"]:
                abst.append({"control_id": "DT-04", "measure": measure, "period": q,
                             "reason": f"{len(dev)} countries with history, minimum {P['min_countries']}"})
                continue
            for s, d in dev.items():
                peers = [v for k, v in dev.items() if k != s]
                med, sd = robust(peers)
                spread = max(sd, P["min_spread_pct"] / 100)
                z = (d - med) / spread
                if abs(z) > P["threshold"]:
                    alerts.append(make_alert(
                        reason_code="AN06", reason_label="PEER_DIVERGENCE", control_id="DT-04", series_id=s,
                        country=meta[s]["country"], periods=[q], observed_value=clean[s][q],
                        method="Robust z-score vs the other countries, same quarter, each centred on its own usual change",
                        score=r2(abs(z)), threshold=P["threshold"], severity="Medium",
                        observations=[[meta[k]["country"], f"{r2((math.exp(ch[k][q]) - 1) * 100)} %"] for k in dev],
                        factors={"observed_change_pct": r2((math.exp(ch[s][q]) - 1) * 100),
                                 "peer_median_deviation_pct": r2(med * 100), "peer_spread_pct": r2(spread * 100),
                                 "peers": [meta[k]["country"] for k in dev if k != s]}))
    return DetectResult(alerts=alerts, abstentions=abst)
