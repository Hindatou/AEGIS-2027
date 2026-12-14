"""Stage 4 – Explain alerts (control EX-01).

Input:  alerts from stages 2 and 3, series metadata
Output: for every alert a reason code, supporting observations and a plain-language summary of at most
        80 words, built from the detection result only (never from the error register)
Failure handling (brief App. C.1): an alert whose explanation is incomplete is marked
"explanation incomplete"; it is never dropped.
"""
from __future__ import annotations

from ..config import Config

MEASURE = {"credit": "credit to the private non-financial sector", "ratio": "credit-to-GDP ratio"}


def _fmt(x) -> str:
    if x is None:
        return "—"
    x = float(x)
    return f"{x:,.1f}" if abs(x) >= 100 else f"{x:.2f}"


def _summary(a: dict, m: dict) -> str:
    who = f"{m['country_name']} {MEASURE[m['measure']]}"
    f, p = a["factors"], a["period"]
    rng = a.get("expected_range")
    cf = f" No alert would be raised between {_fmt(rng[0])} and {_fmt(rng[1])}." if rng else ""
    code = a["reason_code"]
    if code == "AN01":
        return (f"{who}: {p} is flagged because of a {f['kind']}. Every quarter of the selected period is expected. "
                "This is a potential completeness issue to confirm with the source, not a proven error.")
    if code == "AN02":
        return (f"{who}: {p} appears twice for the same series and period. Only the first row was used. "
                "Check whether the file was loaded twice.")
    if code == "VAL":
        return (f"{who}: the value {_fmt(a['observed_value'])} for {p} is outside the documented limits "
                f"({a['threshold']}). It was excluded from detection. Check the source value and its unit.")
    if code == "AN03":
        tail = (f" The value reverses in {f['reversal_in']}." if f.get("reversal_in")
                else " The new level is kept afterwards." if f.get("level_kept") else "")
        return (f"{who}: the change in {p} is {f['observed_change_pct']} % against a typical "
                f"{f['typical_change_pct']} % over the previous {f['window']} quarters. Its score of {a['score']} "
                f"exceeds the alert limit of {a['threshold']}.{tail}{cf} The score is not a percentage or proof of an error.")
    if code == "AN04":
        return (f"{who}: from {f['shift_start']} the level stays about {f['level_change_pct']} % "
                f"{'above' if f['level_change_pct'] > 0 else 'below'} its usual path for {f['quarters_shifted']} "
                f"quarters, then returns {'in one jump' if f.get('return_shape') == 'block' else 'gradually'} by {f['returns_in']}. The entry jump scores {a['score']} against a limit of "
                f"{a['threshold']}.{cf} A temporary shift can be a loading error or a reclassification.")
    if code == "AN05":
        return (f"{who}: the value {_fmt(f['repeated_value'])} is repeated unchanged in {f['repeated_quarters']} "
                f"consecutive quarters ({a['periods'][0]} to {a['periods'][-1]}). The rule flags {a['threshold']} or "
                "more repeats. The source may not have been refreshed.")
    if code == "AN06":
        return (f"{who}: in {p} the change is {f['observed_change_pct']} % while the other countries, each "
                f"compared with its own usual change, stay close together (spread {f['peer_spread_pct']} %). Its score "
                f"of {a['score']} exceeds the limit of {a['threshold']}. A country can diverge for real reasons.")
    if code == "AN07":
        return (f"{who}: between {a['periods'][0]} and {a['periods'][1]}, credit and its ratio imply a GDP change of "
                f"{f['implied_gdp_change_pct']} %, beyond the documented tolerance of ±{a['threshold']} %. One of the "
                "related values may have changed without the other.")
    return ""


def stage_explain(alerts: list[dict], meta: dict[str, dict], cfg: Config) -> list[dict]:
    max_words = cfg.profile["explanation"]["max_words"]
    for a in alerts:
        a["summary"] = _summary(a, meta[a["series_id"]])
        a["summary_words"] = len(a["summary"].split())
        complete = bool(a["reason_code"] and a["summary"] and a["observations"]
                        and a["score"] is not None and a["threshold"] is not None) and a["summary_words"] <= max_words
        a["explanation_status"] = "complete" if complete else "explanation incomplete"
    return alerts
