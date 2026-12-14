"""Events and likely-cause triage (control TR-01, team innovation). Advisory only: the reviewer decides.

Events: alerts of the same country whose periods overlap or touch (gap of at most one quarter) form one
event, credit and ratio together. Record issues (missing, duplicate, invalid value) form their own events. The reviewer decides once per event.

Triage: three independent signals, each explained.
  A  common shock   share of countries whose own change in the same measure and quarter is unusual
                    (robust z >= min_z) in the same direction. Inconclusive below min_countries with history.
  B  coherence      does the implied GDP (credit / ratio x 100) move like the other countries' implied GDP?
                    A credit or ratio value changed alone makes the implied GDP diverge.
  C  shape          a move that goes back in one jump (next quarter, or a block shift) looks like an error;
                    a level kept afterwards, or fading back gradually, looks like a real change.
Any failed predefined rule (missing, duplicate, invalid, stale, credit/ratio break) makes the event a
probable data error. Otherwise the votes decide; a tie or weak evidence gives "indeterminate".
"""
from __future__ import annotations

import math

import numpy as np

from .config import Config
from .periods import q_index, q_name

RULES = {"DQ-01", "DQ-02", "DQ-03", "DT-02", "DT-03"}
RECORD = {"DQ-01", "DQ-02", "DQ-03"}          # issues about the record itself form their own events
FAMILY = {"DQ-01": "rules", "DQ-02": "rules", "DQ-03": "rules", "DT-02": "rules", "DT-03": "rules",
          "DT-01": "own history", "DT-04": "peers", "DT-05": "change over time"}
SEV = {"High": 0, "Medium": 1, "Low": 2}


def _span(a: dict) -> tuple[int, int]:
    idx = [q_index(p) for p in a["periods"]]
    return min(idx), max(idx)


def group_events(alerts: list[dict]) -> list[list[dict]]:
    by_country: dict[tuple, list[dict]] = {}
    for a in alerts:
        kind = "record" if a["control_id"] in RECORD else "movement"
        by_country.setdefault((a["country"], kind), []).append(a)
    events = []
    for country, al in by_country.items():
        al = sorted(al, key=_span)
        current, end = [], None
        for a in al:
            lo, hi = _span(a)
            if current and lo <= end + 1:
                current.append(a)
                end = max(end, hi)
            else:
                if current:
                    events.append(current)
                current, end = [a], hi
        events.append(current)
    return events


def _log_changes(s: dict[str, float]) -> dict[str, float]:
    ps = sorted(s, key=q_index)
    return {b: math.log(s[b] / s[a]) for a, b in zip(ps, ps[1:]) if q_index(b) - q_index(a) == 1}


def _robust(v):
    v = np.asarray(v, dtype=float)
    med = float(np.median(v))
    return med, float(np.median(np.abs(v - med)) * 1.4826)


def triage(events: list[list[dict]], clean: dict, meta: dict, cfg: Config) -> list[dict]:
    T = cfg.profile["triage"]
    A, B = T["common_shock"], T["coherence"]
    window, min_hist = cfg.profile["detection"]["unusual_change"]["window"], cfg.profile["detection"]["unusual_change"]["min_history"]
    changes = {sid: _log_changes(s) for sid, s in clean.items()}
    countries = sorted({m["country"] for m in meta.values()})

    def own_z(sid: str, q: str):
        ch = changes.get(sid, {})
        if q not in ch:
            return None
        hist = [ch[k] for k in sorted(ch, key=q_index) if q_index(k) < q_index(q)][-window:]
        if len(hist) < min_hist:
            return None
        med, sd = _robust(hist)
        return (ch[q] - med) / sd if sd > 0 else None

    def implied_gdp_change(c: str, q: str):
        cr, ra = clean.get(f"CREDIT_{c}", {}), clean.get(f"RATIO_{c}", {})
        p = q_name(q_index(q) - 1)
        if any(x.get(k) is None for x in (cr, ra) for k in (p, q)):
            return None
        return (cr[q] / ra[q]) / (cr[p] / ra[p]) - 1

    out = []
    for n, ev in enumerate(sorted(events, key=lambda e: min(_span(a)[0] for a in e))):
        primary = sorted(ev, key=lambda a: (SEV.get(a["severity"], 3), -(a["score"] or 0) / (a["threshold"] if isinstance(a["threshold"], (int, float)) and a["threshold"] else 1)))[0]
        country, q, measure = primary["country"], primary["periods"][0], meta[primary["series_id"]]["measure"]
        lo = min(_span(a)[0] for a in ev)
        hi = max(_span(a)[1] for a in ev)

        # --- signal A: common shock
        z0 = own_z(primary["series_id"], q)
        zs = {c: own_z(f"{measure.upper()}_{c}", q) for c in countries}
        avail = {c: z for c, z in zs.items() if z is not None}
        if len(avail) < A["min_countries"] or z0 is None:
            sig_a = {"vote": 0, "label": "inconclusive", "detail": f"{len(avail)} countries with enough history"}
        else:
            same = [c for c, z in avail.items() if abs(z) >= A["min_z"] and math.copysign(1, z) == math.copysign(1, z0)]
            share = len(same) / len(avail)
            if share >= A["share_of_countries"] and len(same) >= A["min_countries"]:
                vote, lab = 1, "common shock"
            elif len(same) <= 1:
                vote, lab = -1, "isolated"
            else:
                vote, lab = 0, "partly shared"
            sig_a = {"vote": vote, "label": lab, "countries_moving": len(same), "countries_available": len(avail),
                     "detail": f"{len(same)} of {len(avail)} countries moved the same way this quarter"}

        # --- signal B: coherence of the implied GDP with the other countries
        g = implied_gdp_change(country, q)
        peers = [x for c in countries if c != country and (x := implied_gdp_change(c, q)) is not None]
        if g is None or len(peers) < A["min_countries"]:
            sig_b = {"vote": 0, "label": "inconclusive", "detail": "related series or peers missing"}
        else:
            med, sd = _robust(peers)
            zb = (g - med) / max(sd, B["min_spread_pct"] / 100)
            ccr = changes.get(f"CREDIT_{country}", {}).get(q)
            driver = "credit-driven" if ccr is not None and abs(ccr) > abs(g) else "GDP-driven"
            if abs(zb) > B["threshold"]:
                sig_b = {"vote": -1, "label": "inconsistent",
                         "detail": f"implied GDP {g * 100:+.1f} % vs peers' median {med * 100:+.1f} %: credit and ratio disagree"}
            else:
                sig_b = {"vote": 1, "label": driver,
                         "detail": f"implied GDP {g * 100:+.1f} % in line with peers ({med * 100:+.1f} %); move is {driver}"}

        # --- signal C: shape of the movement
        if any(a["factors"].get("reversal_in") or a["factors"].get("return_shape") == "block" for a in ev):
            sig_c = {"vote": -1, "label": "jump and return", "detail": "the value goes back to its path in one jump"}
        elif any(a["factors"].get("return_shape") == "gradual" for a in ev):
            sig_c = {"vote": 1, "label": "fades gradually", "detail": "the level returns to its path progressively, like a recovery"}
        elif any(a["factors"].get("level_kept") for a in ev):
            sig_c = {"vote": 1, "label": "sustained", "detail": "the new level is kept afterwards"}
        else:
            sig_c = {"vote": 0, "label": "unclear", "detail": "no clear shape"}

        rules = sorted({a["control_id"] for a in ev if a["control_id"] in RULES})
        votes = sig_a["vote"] + sig_b["vote"] + sig_c["vote"]
        if rules:
            cause, why = "probable_data_error", f"predefined rule failed ({', '.join(rules)})"
        elif votes >= T["decision_margin"]:
            cause, why = "probable_economic_movement", f"signals favour a real movement ({votes:+d})"
        elif votes <= -T["decision_margin"]:
            cause, why = "probable_data_error", f"signals favour a data problem ({votes:+d})"
        else:
            cause, why = "indeterminate", f"signals do not agree enough ({votes:+d}): more context needed"

        families = sorted({FAMILY[a["control_id"]] for a in ev})
        event_id = f"EV-{country}-{q_name(lo).replace('-', '')}"
        for a in ev:
            a["event_id"] = event_id
        out.append({
            "event_id": event_id, "country": country, "first_period": q_name(lo), "last_period": q_name(hi),
            "alert_ids": [a["alert_id"] for a in ev], "primary_alert": primary["alert_id"],
            "severity": min((a["severity"] for a in ev), key=lambda s: SEV.get(s, 3)),
            "methods_agreeing": families, "consensus": f"{len(families)} of 4 method families",
            "likely_cause": cause, "likely_cause_reason": why,
            "signals": {"A_common_shock": sig_a, "B_coherence": sig_b, "C_shape": sig_c},
            "advisory_only": True,
        })
    return out
