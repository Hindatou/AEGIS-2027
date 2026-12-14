"""AEGIS interface (Streamlit), following the validated mock-ups (event desk, event review, evidence pack,
parameters and access by role). Run: streamlit run app/streamlit_app.py

Every screen applies the access policy (config/access_policy.yaml): a role sees and changes only what its job
needs; a business reviewer sees only the countries in their scope. In the MVP the user is chosen in
"Acting as"; in production it would come from SG identity and access management.
Navigation state lives in the URL (?page=…&run=…&event=…&as=…) so that links between screens keep it.
"""
from __future__ import annotations

import html
import json
import math
import random
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aegis import evidence, governance, runner  # noqa: E402
from aegis.config import load_config  # noqa: E402
from aegis.periods import q_index  # noqa: E402
from aegis.stages.review import FEEDBACK_LABELS, STATUS_FIELDS, DecisionRefused, current_decisions, overdue  # noqa: E402

st.set_page_config(page_title="AEGIS", layout="wide", initial_sidebar_state="collapsed")
E = html.escape

# ------------------------------------------------------------------ look (mock-up tokens)
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap');
html, body, .stApp, .stMarkdown, button, input, textarea {font-family: Inter, system-ui, sans-serif;}
[data-testid="stHeader"], [data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none;}
.block-container {padding: 0 0 40px !important; max-width: 100% !important;}
.st-key-topbar {background:#121826; padding:10px 32px; margin:-16px 0 8px;}
.st-key-topbar p, .st-key-topbar label {color:#B9C2D0 !important;}
.st-key-topbar [data-baseweb="select"] > div {background:#1E2638; border-color:#3A4458; color:#fff; font-weight:600;}
.st-key-topbar [data-baseweb="select"] svg {fill:#fff;}
.st-key-nav button {background:transparent; color:#B9C2D0; border:0; font-weight:500; font-size:15px; padding:8px 14px;}
.st-key-nav button[aria-checked="true"] {background:#fff !important; border-radius:8px;}
.st-key-nav button[aria-checked="true"] p {color:#121826 !important; font-weight:600;}
.st-key-nav button p {font-size:15px;}
.st-key-page {max-width:1376px; margin:0 auto; padding:0 32px;}
[class*="st-key-card"] {background:#fff; border:1px solid #E3E6EB; border-radius:12px; padding:16px 18px;}
button[kind="primary"] {background:#0F5F66 !important; border-color:#0F5F66 !important; font-weight:600;}
button[kind="secondary"] {font-weight:600;}
.brand {font-family:'Space Grotesk',sans-serif; font-weight:700; font-size:24px; color:#fff; letter-spacing:.04em; margin:0}
.brand small {font-family:Inter; font-weight:400; font-size:13px; color:#B9C2D0; letter-spacing:0; margin-left:12px}
.eyebrow {font-size:12px; font-weight:600; color:#0F5F66; letter-spacing:.08em; margin:18px 0 2px; text-transform:uppercase}
h1.t {font-family:'Space Grotesk',sans-serif; font-weight:600; font-size:32px; margin:2px 0 4px; color:#121826; padding:0}
p.sub {color:#4A5363; font-size:14px; margin:0 0 10px}
.kpis {display:grid; gap:12px; margin:8px 0 14px}
.k {background:#fff; border:1px solid #E3E6EB; border-radius:12px; padding:16px; height:100%}
.k.hero {background:#121826; border-color:#121826; color:#fff}
.k.teal {background:#E7F3F2; border-color:#B7DAD7}
.k .n {font-family:'Space Grotesk',sans-serif; font-size:32px; font-weight:600; line-height:1.1}
.k .n small {font-size:15px; font-weight:500; color:#B9C2D0}
.k .l {font-size:12.5px; color:#4A5363; margin-top:4px}
.k.hero .l {color:#B9C2D0}
.k .h {font-size:12px; font-weight:700; color:#4A5363; letter-spacing:.02em}
.bar {height:8px; border-radius:6px; background:#E3E6EB; overflow:hidden; margin-top:8px} .bar i {display:block; height:100%; background:#0F5F66}
.pill {display:inline-block; padding:3px 10px; border-radius:999px; font-weight:600; font-size:12.5px; white-space:nowrap}
.p-err {background:#FDEBDD; color:#9A3A08} .p-eco {background:#E3EAFD; color:#1A3FB0} .p-ind {background:#ECEEF2; color:#3A4252}
.p-high {background:#FBE4E2; color:#9B1C14} .p-med {background:#FFF1D6; color:#7A4B00} .p-ok {background:#E2F2E7; color:#1D6B3A}
.tw {background:#fff; border:1px solid #E3E6EB; border-radius:12px; overflow-x:auto; margin:6px 0 12px}
table.t {border-collapse:separate; border-spacing:0; width:100%; font-size:13.5px; background:#fff}
table.t th, table.t td {border-bottom:1px solid #E3E6EB; padding:10px 12px; text-align:left; vertical-align:middle}
table.t thead th {background:#F7F8FA; color:#4A5363; font-weight:600; font-size:12px}
table.t tr:last-child td {border-bottom:0}
table.t a {color:#0F5F66; font-weight:600; text-decoration:none}
.muted {color:#4A5363; font-size:12.5px} .mono {font-family:Consolas,monospace; font-size:12px}
.banner {padding:12px 16px; border-radius:10px; font-size:14px; margin:6px 0 12px}
.b-bad {background:#FDEBDD; border:1px solid #F3C4A3; color:#7A2E05} .b-ok {background:#E2F2E7; border:1px solid #B9DDC4; color:#1D6B3A}
.b-warn {background:#FFF6E8; border:1px solid #F1D3A1; color:#6B4200}
.sig {border:1px solid #E3E6EB; border-radius:10px; padding:12px; background:#fff; height:100%}
.sig .h {font-size:12px; font-weight:700; color:#1A3FB0} .sig .v {font-family:'Space Grotesk',sans-serif; font-size:22px; font-weight:600; margin:4px 0}
.sig .d {font-size:12.5px; color:#4A5363}
.cf {padding:10px 12px; background:#F7F8FA; border-radius:8px; font-size:13.5px; margin-top:6px}
h2.s {font-size:16px; font-weight:600; margin:4px 0 10px; color:#121826; padding:0}
</style>""", unsafe_allow_html=True)

CAUSE = {"probable_data_error": ("Probable data error", "p-err"),
         "probable_economic_movement": ("Probable economic movement", "p-eco"),
         "indeterminate": ("Indeterminate", "p-ind")}
DECISION = {"New": ("New", None), "Confirmed anomaly": ("Confirmed", "p-high"), "Expected movement": ("Expected", "p-eco"),
            "False positive": ("False positive", "p-ind"), "Deferred": ("Deferred", "p-med"), "Mixed": ("Mixed", "p-ind")}
ROLE_LABEL = {"production_analyst": "Production analyst", "business_reviewer": "Business reviewer",
              "control_owner": "Control owner", "data_specialist": "Data specialist",
              "internal_auditor": "Internal auditor", "it_department": "IT department"}
FAMILY_SHORT = {"rules": "rule", "own history": "robust z", "peers": "peers", "change over time": "level shift"}
COUNTRY = {"FR": "France", "DE": "Germany", "IT": "Italy", "ES": "Spain", "US": "United States", "GB": "United Kingdom",
           "JP": "Japan", "CA": "Canada"}
PAGES = {"runs": "Runs", "desk": "Event desk", "evidence": "Evidence", "governance": "Governance", "timing": "Reviewer-time test"}


def pill(text: str, cls: str | None) -> str:
    return f'<span class="pill {cls}">{E(text)}</span>' if cls else E(text)


def sev_pill(s: str) -> str:
    return pill(s, "p-high" if s == "High" else "p-med")


def md(h: str) -> None:
    st.markdown(h, unsafe_allow_html=True)


def table(head: list[tuple[str, str]], rows: list[list[str]]) -> str:
    th = "".join(f'<th scope="col" style="width:{w}">{E(h)}</th>' for h, w in head)
    tb = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw"><table class="t"><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table></div>'


def kpis(cards: list[str], cols: int) -> None:
    md(f'<div class="kpis" style="grid-template-columns:repeat({cols},minmax(0,1fr))">{"".join(cards)}</div>')


# ------------------------------------------------------------------ state from the URL
cfg = load_config()
users = {u["id"]: u for u in cfg.access["demo_users"]}
qp = st.query_params
uid = qp.get("as") if qp.get("as") in users else "PA-01"
page = qp.get("page") if qp.get("page") in ("runs", "desk", "review", "evidence", "governance", "timing") else "desk"
nav_now = "desk" if page == "review" else page

# ------------------------------------------------------------------ top bar
with st.container(key="topbar"):
    c1, c2, c3 = st.columns([3.2, 4.2, 2.6], vertical_alignment="center")
    c1.markdown('<p class="brand">AEGIS<small>Anomaly Explanation, Governance, Integrity &amp; Surveillance</small></p>', unsafe_allow_html=True)
    with c2:
        nav = st.segmented_control("Screen", list(PAGES), format_func=PAGES.get, key="nav", label_visibility="collapsed", default=nav_now)
    with c3:
        new_uid = st.selectbox("Acting as", list(users), index=list(users).index(uid), label_visibility="collapsed",
                               format_func=lambda i: f"Acting as  {ROLE_LABEL[users[i]['role']]} · {i}")
if nav and nav != nav_now:
    qp["page"] = nav
    if "event" in qp:
        del qp["event"]
    st.rerun()
if new_uid != uid:
    qp["as"] = new_uid
    st.rerun()
qp["as"] = uid
ME = users[uid]


def level(obj: str) -> str:
    return cfg.access["objects"][obj][ME["role"]]


def in_scope(country: str) -> bool:
    return ME["scope"] == "all" or country in ME["scope"]


def link(**params) -> str:
    p = {"as": uid, **params}
    return "?" + "&".join(f"{k}={v}" for k, v in p.items())


SCOPE_TXT = "all countries" if ME["scope"] == "all" else ", ".join(ME["scope"])
runs = runner.list_runs()


def pick_run(dataset: str | None = None, label: str = "Run") -> str:
    opts = [r for r in runs if dataset is None or r["dataset"] == dataset]
    if not opts:
        md('<div class="banner b-warn">No saved run yet. A production analyst starts one on the <b>Runs</b> screen.</div>')
        st.stop()
    ids = [r["run_id"] for r in opts]
    cur = qp.get("run") if qp.get("run") in ids else ids[0]
    lab = {r["run_id"]: f"{r['run_id']} · {r['dataset']} · {r['alerts']} alerts · evidence v{r['evidence_version']}" for r in opts}
    rid = st.selectbox(label, ids, index=ids.index(cur), format_func=lab.get)
    if rid != qp.get("run"):
        qp["run"] = rid
    return rid


def describe(a: dict) -> str:
    m = "Credit" if a["series_id"].startswith("CREDIT") else "Credit-to-GDP ratio"
    f = a.get("factors", {})
    spike = "spike" if (f.get("observed_change_pct") or 0) >= 0 else "drop"
    return {"AN01": f"{m} missing period", "AN02": f"{m} duplicate", "VAL": f"{m} value out of limits",
            "AN05": f"{m} repeated value", "AN04": f"{m} temporary level shift", "AN06": f"{m} divergence from peers",
            "AN07": "Credit and ratio inconsistent",
            "AN03": f"{m} {spike}" + (", level kept" if f.get("level_kept") else "")}.get(a["reason_code"], a["reason_code"])


def cap(t: str) -> str:
    return t[:1].upper() + t[1:]


def low(t: str) -> str:
    return t[:1].lower() + t[1:]


def sig_text(e: dict) -> tuple[str, str, str]:
    s = e["signals"]
    a = s["A_common_shock"]
    at = f"{a['countries_moving']} of {a['countries_available']} countries" if "countries_moving" in a else "too few countries"
    return at, s["B_coherence"]["label"], s["C_shape"]["label"]


with st.container(key="page"):

    # ============================================================== RUNS
    if page == "runs":
        md(f'<div class="eyebrow">Runs · profile {E(cfg.versions["profile"])} · catalogue {E(cfg.versions["catalogue"])}</div>'
           '<h1 class="t">Runs</h1><p class="sub">One run = one execution on saved data with defined settings. Runs are saved under their ID and never overwritten.</p>')
        left, right = st.columns([1, 2.4], gap="medium")
        with left:
            with st.container(key="card_start"):
                md('<h2 class="s">Start a run</h2>')
                ds = st.radio("Dataset", ["reference", "test"], horizontal=True)
                can = level("source_data_and_runs") == "act"
                if st.button("▶ Start a run", type="primary", disabled=not can, width="stretch"):
                    with st.spinner("Running stages 1 to 6…"):
                        out = runner.run(ds, uid)
                    qp["run"] = out["run_id"]
                    st.rerun()
                if not can:
                    md('<p class="muted">Only the production analyst starts runs.</p>')
        with right:
            q = st.text_input("Search saved runs", placeholder="ID, dataset, status, profile…")
            rows = [r for r in runs if not q or q.lower() in " ".join(map(str, r.values())).lower()]
            md(table([("Run", "26%"), ("Dataset", "10%"), ("Started (UTC)", "18%"), ("By", "8%"), ("Alerts → events", "13%"), ("Evidence", "25%")],
                     [[f'<a href="{link(page="desk", run=r["run_id"])}" target="_self" class="mono">{E(r["run_id"])}</a>',
                       r["dataset"], r["started_at"].replace("T", " ")[:16], r["started_by"], f'{r["alerts"]} → {r["events"]}',
                       pill(f'v{r["evidence_version"]} · {r["evidence_status"].lower()} · {r["completion_pct"]} %',
                            "p-ok" if r["evidence_status"] == "COMPLETE" else "p-err")] for r in rows]))
        tests = [r for r in runs if r["dataset"] == "test"]
        if tests:
            md('<h2 class="s" style="margin-top:18px">Compare a test run with the error register (brief §3.2, step 5)</h2>')
            rid = st.selectbox("Test run", [r["run_id"] for r in tests])
            run_dir = evidence.RUNS_DIR / rid
            if level("error_register") == "hidden":
                md('<div class="banner b-warn">The error register is visible only to the data specialist and the internal auditor, after the alerts are frozen.</div>')
            elif (run_dir / "verification.json").exists():
                v = json.loads((run_dir / "verification.json").read_text())
                md(f'<div class="banner b-ok">Alerts frozen at {v["alerts_saved_at"]} (SHA-256 {v["alerts_file_sha256"][:16]}…), compared at {v["compared_at"]}.</div>')
                kpis([f'<div class="k hero"><div class="n">{v["errors_found"]} / {v["errors_total"]}</div><div class="l">deliberate errors found</div></div>',
                      f'<div class="k"><div class="n">{v["errors_missed"]}</div><div class="l">errors missed</div></div>',
                      f'<div class="k"><div class="n">{v["pct_errors_detected"]} %</div><div class="l">of deliberate errors detected</div></div>',
                      f'<div class="k"><div class="n">{v["pct_alerts_matching"]} %</div><div class="l">of alerts match a recorded error ({v["alerts_matching"]} of {v["alerts_total"]})</div></div>'], 4)
                md(table([("Error", "7%"), ("Type", "22%"), ("Series · periods", "24%"), ("Result", "10%"), ("Expected control", "12%"), ("Matching alerts", "25%")],
                         [[f"<b>{e['error_id']}</b>", E(e["type"]), f"{e['series_id']} · {e['periods'][0]} → {e['periods'][-1]}",
                           pill("Found", "p-ok") if e["found"] else pill("Missed", "p-high"),
                           "✓ yes" if e["expected_control_raised"] else "✗ no",
                           '<span class="mono">' + "<br>".join(E(i) for i in e["matching_alerts"]) + "</span>"] for e in v["errors"]]))
                md(f'<p class="muted">Matching rule, fixed before the register was opened: {E(v["matching_rule"])}. '
                   f'The {len(v["other_alerts"])} other alerts may be genuine movements: they are discussed on the reference run.</p>')
            elif level("error_register") == "act":
                md('<p class="muted">The alerts of this run are already saved (frozen). Opening the register now cannot change them.</p>')
                if st.button("🔓 Open the register and compare", type="primary"):
                    runner.verify(rid)
                    st.rerun()
            else:
                md('<div class="banner b-warn">Not compared yet: the data specialist opens the register.</div>')

    # ============================================================== EVENT DESK
    elif page == "desk":
        h1, h2 = st.columns([3, 1.3], vertical_alignment="bottom")
        with h1:
            rid = pick_run()
        run_dir, record, alerts, events = runner._load_run(rid)
        dec = current_decisions(run_dir)
        events = [e for e in events if in_scope(e["country"])]
        alerts = [a for a in alerts if in_scope(a["country"])]
        by_id = {a["alert_id"]: a for a in alerts}

        def status_of(e):
            s = {dec.get(i, {}).get("status", "New") for i in e["alert_ids"]}
            return s.pop() if len(s) == 1 else "Mixed"

        h1.markdown(f'<div class="eyebrow">Run {E(rid)} · profile {E(record["versions"]["profile"])} · catalogue {E(record["versions"]["catalogue"])}</div>'
                    '<h1 class="t">Event desk</h1><p class="sub">Alerts grouped by event. AEGIS suggests a likely cause; the reviewer decides.</p>', unsafe_allow_html=True)
        with h2:
            b1, b2 = st.columns(2)
            if b1.button("Replay this run", disabled=ME["role"] != "internal_auditor", width="stretch"):
                r = runner.replay(rid)
                st.toast(f"{'Reproduced' if r['ok'] else 'Differs'} · max score difference {r['max_score_difference']} · evidence v{r['evidence_version']}")
            if b2.button("New run", type="primary", disabled=level("source_data_and_runs") != "act", width="stretch"):
                qp["page"] = "runs"
                st.rerun()
        if ME["scope"] != "all":
            thr = "read-only" if level("thresholds_and_severities").startswith("view") else "hidden"
            dts = "hidden" if level("detection_settings") == "hidden" else "read-only"
            md(f'<span class="pill" style="background:#E7F3F2;color:#24525A;font-weight:500">Your scope: {E(SCOPE_TXT)} · thresholds {thr} · detection settings {dts}</span>')
        cert = record.get("certificate") or {}
        n = {c: sum(e["likely_cause"] == c for e in events) for c in CAUSE}
        less = round(100 * (1 - len(events) / len(alerts))) if alerts else 0
        caught, total = cert.get("caught", 0), len(cert.get("canaries", []))
        cert_state = "valid" if caught == total else "not valid"
        kpis([f'<div class="k hero"><div class="n">{len(events)} <small>events</small></div><div class="l">from {len(alerts)} alerts · {less} % less to review</div></div>',
              f'<div class="k"><div class="n" style="color:#B4430A">{n["probable_data_error"]}</div><div class="l">probable data error</div></div>',
              f'<div class="k"><div class="n" style="color:#1D4ED8">{n["probable_economic_movement"]}</div><div class="l">probable economic movement</div></div>',
              f'<div class="k"><div class="n" style="color:#4A5363">{n["indeterminate"]}</div><div class="l">indeterminate · more context needed</div></div>',
              f'<a href="{link(page="evidence", run=rid)}" target="_self" style="text-decoration:none;color:inherit"><div class="k teal"><div class="n" style="color:#0F5F66">{caught} / {total}</div>'
              f'<div class="l" style="color:#24525A">canary errors caught · certificate {cert_state}</div></div></a>'], 5)
        od = overdue(dec)
        if od:
            md(f'<div class="banner b-warn"><b>RV-02:</b> {len(od)} Deferred alert(s) past their target date, escalated to the control owner: {E(", ".join(od))}</div>')

        periods = sorted({a["period"] for a in alerts}, key=q_index)
        n_c = len({e["country"] for e in events})
        fams = sorted({m for e in events for m in e["methods_agreeing"]})
        with st.container(key="card_filters"):
            f = st.columns([1, 1.6, 0.9, 1.1, 1, 1.4, 1.2], vertical_alignment="bottom")
            cc = f[0].selectbox("Country", ["All"] + sorted({e["country"] for e in events}), format_func=lambda c: f"All ({n_c})" if c == "All" else c)
            pr = f[1].select_slider("Period", periods, value=(periods[0], periods[-1])) if len(periods) > 1 else (periods[0], periods[0]) if periods else None
            sv = f[2].selectbox("Severity", ["All", "High", "Medium"])
            mt = f[3].selectbox("Method", ["All"] + fams, format_func=lambda m: f"All ({len(fams)})" if m == "All" else FAMILY_SHORT[m])
            rs = f[4].selectbox("Review status", ["Open", "All", "Decided"])
            lc = f[5].selectbox("Likely cause", ["All"] + list(CAUSE), format_func=lambda c: "All" if c == "All" else CAUSE[c][0])
            f[6].markdown('<p class="muted" style="text-align:right">Ranked by severity, then score</p>', unsafe_allow_html=True)
        rows = []
        sev_order = {"High": 0, "Medium": 1}
        for e in sorted(events, key=lambda e: (sev_order.get(e["severity"], 2), min(by_id[i]["rank"] for i in e["alert_ids"]))):
            stt = status_of(e)
            keep = (cc == "All" or e["country"] == cc) and (pr is None or (q_index(pr[0]) <= q_index(e["last_period"]) and q_index(e["first_period"]) <= q_index(pr[1])))
            keep = keep and (sv == "All" or e["severity"] == sv) and (mt == "All" or mt in e["methods_agreeing"])
            keep = keep and not (rs == "Open" and stt not in ("New", "Deferred", "Mixed")) and not (rs == "Decided" and stt in ("New", "Mixed"))
            keep = keep and (lc == "All" or e["likely_cause"] == lc)
            if not keep:
                continue
            p = by_id[e["primary_alert"]]
            per = e["first_period"] if e["first_period"] == e["last_period"] else f'{e["first_period"]} → {e["last_period"]}'
            a_t, b_t, c_t = sig_text(e)
            fam = ", ".join(FAMILY_SHORT[m] for m in e["methods_agreeing"])
            lab, cls = DECISION[stt]
            rows.append([f'<a href="{link(page="review", run=rid, event=e["event_id"])}" target="_self">{E(COUNTRY.get(e["country"], e["country"]))} · {per}</a>'
                         f'<div class="muted">{E(describe(p))}</div>',
                         str(len(e["alert_ids"])), f'{len(e["methods_agreeing"])} of 4 · {E(fam)}', pill(*CAUSE[e["likely_cause"]]),
                         f'<span class="muted">{E(a_t)} · {E(b_t)} · {E(c_t)}</span>', sev_pill(e["severity"]), pill(lab, cls)])
        md(table([("Event", "22%"), ("Alerts", "6%"), ("Methods agreeing", "15%"), ("Likely cause (AEGIS suggestion)", "19%"),
                  ("Signals A · B · C", "20%"), ("Severity", "8%"), ("Decision", "10%")], rows) if rows
           else '<div class="banner b-ok">No event matches these filters.</div>')
        md('<p class="muted">Signals: A = common shock (share of the countries moving the same quarter; floor 3 countries) · '
           'B = credit and ratio coherence (implied GDP vs the other countries) · C = shape of the movement. An alert is a potential issue, not a confirmed error.</p>')

    # ============================================================== EVENT REVIEW
    elif page == "review":
        rid = qp.get("run") if qp.get("run") in {r["run_id"] for r in runs} else (runs[0]["run_id"] if runs else None)
        if not rid:
            st.stop()
        run_dir, record, alerts, events = runner._load_run(rid)
        events = [e for e in events if in_scope(e["country"])]
        ids = [e["event_id"] for e in events]
        if not ids:
            md('<div class="banner b-warn">No event in your scope for this run.</div>')
            st.stop()
        eid = qp.get("event") if qp.get("event") in ids else ids[0]
        ev = next(e for e in events if e["event_id"] == eid)
        by_id = {a["alert_id"]: a for a in alerts}
        ev_alerts = sorted((by_id[i] for i in ev["alert_ids"]), key=lambda a: a["rank"])
        dec = current_decisions(run_dir)
        prim = by_id[ev["primary_alert"]]
        tkey = f"opened_{rid}_{eid}_{uid}"
        st.session_state.setdefault(tkey, time.time())
        md(f'<p style="margin:12px 0 0"><a href="{link(page="desk", run=rid)}" target="_self" style="color:#0F5F66;text-decoration:none">← Event desk</a></p>')
        per = ev["first_period"] if ev["first_period"] == ev["last_period"] else f'{ev["first_period"]} → {ev["last_period"]}'
        lab_c, cls_c = CAUSE[ev["likely_cause"]]
        md(f'<div class="eyebrow">Event {E(eid)} · {len(ev_alerts)} alerts · run {E(rid)}</div>'
           f'<h1 class="t">{E(COUNTRY.get(ev["country"], ev["country"]))} · {per} · {E(low(describe(prim)))}</h1>'
           f'{pill("AEGIS suggests: " + lab_c.lower(), cls_c)} <span class="muted">&nbsp;{E(ev["likely_cause_reason"])}</span>')
        left, right = st.columns([2.3, 1], gap="medium")
        with left:
            s = ev["signals"]
            a_t, _, _ = sig_text(ev)
            share = int(100 * cfg.profile["triage"]["common_shock"]["share_of_countries"])
            floor = cfg.profile["triage"]["common_shock"]["min_countries"]
            with st.container(key="card_signals"):
                md('<h2 class="s">Why: three independent signals</h2>'
                   '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px">'
                   f'<div class="sig"><div class="h">A · COMMON SHOCK</div><div class="v">{E(a_t)}</div><div class="d">{E(s["A_common_shock"]["label"])}: {E(s["A_common_shock"]["detail"])}. Threshold: {share} % and at least {floor} countries.</div></div>'
                   f'<div class="sig"><div class="h">B · CREDIT AND RATIO</div><div class="v">{E(cap(s["B_coherence"]["label"]))}</div><div class="d">{E(s["B_coherence"]["detail"])}.</div></div>'
                   f'<div class="sig"><div class="h">C · SHAPE OF THE MOVE</div><div class="v">{E(cap(s["C_shape"]["label"]))}</div><div class="d">{E(s["C_shape"]["detail"])}.</div></div></div>')
            with st.container(key="card_chart"):
                series = sorted({a["series_id"] for a in ev_alerts}, key=lambda x: x != prim["series_id"])
                sid = st.radio("Series", series, horizontal=True, label_visibility="collapsed") if len(series) > 1 else series[0]
                rcfg = load_config(run_dir / "config")
                U = rcfg.profile["detection"]["unusual_change"]
                data = pd.read_csv(run_dir / "input" / record["input"]["file_name"], dtype=str, keep_default_na=False)
                d = data[(data.series_id == sid) & (data.value != "")].drop_duplicates(["series_id", "period"]).copy()
                d["value"] = pd.to_numeric(d["value"], errors="coerce")
                d = d[d.value > 0].sort_values("period", key=lambda x: x.map(q_index)).reset_index(drop=True)
                lo_b, hi_b = [None] * len(d), [None] * len(d)
                ch = np.log(d.value / d.value.shift(1))
                for i in range(1, len(d)):
                    hist = ch.iloc[max(1, i - U["window"]):i].dropna()
                    if len(hist) >= U["min_history"]:
                        med = hist.median()
                        sd = (hist - med).abs().median() * 1.4826
                        lo_b[i] = d.value[i - 1] * math.exp(med - U["threshold"] * sd)
                        hi_b[i] = d.value[i - 1] * math.exp(med + U["threshold"] * sd)
                unit = "% of GDP" if sid.startswith("RATIO") else (d.unit.iloc[0] if len(d) else "")
                md(f'<div style="display:flex;justify-content:space-between;align-items:baseline"><h2 class="s">{E(sid)} · {E(unit)}</h2>'
                   f'<span class="muted">Band = expected range (median ± {U["threshold"]} robust deviations)</span></div>')
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=d.period, y=hi_b, mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False))
                fig.add_trace(go.Scatter(x=d.period, y=lo_b, mode="lines", line=dict(width=0), fill="tonexty",
                                         fillcolor="rgba(29,78,216,0.12)", name="expected range", hoverinfo="skip"))
                fig.add_trace(go.Scatter(x=d.period, y=d.value, mode="lines", name=sid, line=dict(color="#1D4ED8", width=2.5)))
                pts = d[d.period.isin({p for a in ev_alerts if a["series_id"] == sid for p in a["periods"]})]
                fig.add_trace(go.Scatter(x=pts.period, y=pts.value, mode="markers", marker=dict(size=10, color="#B4430A"), name="alert",
                                         hovertemplate="%{x} · %{y:,.2f}<extra>alert</extra>"))
                if len(pts):
                    first = pts.iloc[0]
                    fig.add_annotation(x=first.period, y=first.value, text=f"{first.period} · {first.value:,.1f}", showarrow=False,
                                       xanchor="left", yanchor="bottom", xshift=8, yshift=6, font=dict(size=12, color="#121826"))
                fig.update_layout(height=280, margin=dict(l=10, r=10, t=10, b=10), showlegend=False, plot_bgcolor="#fff", paper_bgcolor="#fff",
                                  font=dict(family="Inter", color="#4A5363"), xaxis=dict(nticks=8, gridcolor="#F0F2F5"), yaxis=dict(gridcolor="#F0F2F5"))
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
                cfa = next((a for a in ev_alerts if a["series_id"] == sid and a.get("expected_range")), None)
                if cfa:
                    lo, hi = cfa["expected_range"]
                    md(f'<div class="cf"><b>Counterfactual:</b> no alert would be raised if the {cfa["period"]} value were between {lo:,.2f} and {hi:,.2f}.</div>')
            md(table([("Alert", "24%"), ("Method · control", "17%"), ("Score · threshold", "12%"), ("Plain-language summary (≤ 80 words)", "47%")],
                     [[f'<span class="mono">{E(a["alert_id"])}</span>', f'{E(a["control_id"])} · {a["severity"]}',
                       f'<b>{a["score"]}</b> · {E(str(a["threshold"]))}', f'<span class="muted">{E(a["summary"])}</span>'] for a in ev_alerts]))
        with right:
            with st.container(key="card_decision"):
                md('<h2 class="s" style="font-size:18px">Your decision</h2>')
                can = level("review_decisions") == "act" and in_scope(ev["country"])
                current = sorted({dec.get(i, {}).get("status", "New") for i in ev["alert_ids"]})
                md(f'<p class="muted">AEGIS suggests, you decide. The decision applies to the {len(ev_alerts)} alerts of this event, '
                   f'each recorded with your ID and time. Current: {E(", ".join(current))}.</p>')
                if not can:
                    md('<div class="banner b-warn">Only a business reviewer with this country in scope records a decision.</div>')
                status = st.radio("Status (brief, Table 8)", list(STATUS_FIELDS), disabled=not can,
                                  index=1 if ev["likely_cause"] == "probable_economic_movement" else 0)
                fields = {}
                labels = {"reason": "Reason for the decision (required)", "proposed_action": "Proposed action (required)",
                          "explanation": "Why the movement is valid (required)", "info_needed": "Information needed (required)"}
                if status == "False positive":
                    labels["reason"] = "Reason for dismissing the alert (required)"
                if status == "Deferred":
                    labels["reason"] = "Reason for deferral (required)"
                for fn in STATUS_FIELDS[status]:
                    if fn == "feedback_label":
                        fields[fn] = st.selectbox("Feedback label on the detection (required)", [""] + FEEDBACK_LABELS, disabled=not can)
                    elif fn == "target_date":
                        v = st.date_input("Target review date (required)", value=None, disabled=not can)
                        fields[fn] = v.isoformat() if v else ""
                    elif fn == "follow_up_owner":
                        fields[fn] = st.selectbox("Person responsible for follow-up (required)",
                                                  [""] + [u for u in users if users[u]["role"] in ("data_specialist", "business_reviewer")], disabled=not can)
                    else:
                        fields[fn] = st.text_area(labels[fn], disabled=not can, height=90)
                md('<div class="banner b-warn" style="font-size:12.5px">RV-01: a decision is refused if a required field for its status is missing.</div>')
                if st.button(f"Record decision for {len(ev_alerts)} alerts", type="primary", disabled=not can, width="stretch"):
                    try:
                        out = runner.decide(rid, ev["alert_ids"], status, fields, uid)
                        secs = round(time.time() - st.session_state.pop(tkey), 1)
                        with open(run_dir / "review" / "timings.jsonl", "a") as fh:
                            fh.write(json.dumps({"event_id": eid, "reviewer_id": uid, "seconds": secs, "alerts": len(ev_alerts)}) + "\n")
                        st.success(f"Recorded for {out['recorded']} alerts in {secs} s · evidence pack v{out['evidence_version']} {out['evidence_status'].lower()}")
                    except DecisionRefused as ex:
                        st.error(str(ex))
                md('<p class="muted">Decision time is measured for the reviewer-time test (§7.3).</p>')

    # ============================================================== EVIDENCE
    elif page == "evidence":
        h1, h2 = st.columns([2.2, 1.8], vertical_alignment="bottom")
        with h1:
            rid = pick_run()
        run_dir = evidence.RUNS_DIR / rid
        record = json.loads((run_dir / "record.json").read_text())
        versions = sorted((run_dir / "evidence").glob("v*"), key=lambda p: int(p.name[1:]))
        with h2:
            v = st.selectbox("Pack version", [p.name for p in versions], index=len(versions) - 1)
        pack = run_dir / "evidence" / v
        comp = json.loads((pack / "completeness.json").read_text())
        man = json.loads((pack / "manifest.json").read_text())
        cert = json.loads((pack / "certificate.json").read_text()) or {}
        repro = json.loads((pack / "reproducibility.json").read_text())
        md(f'<div class="eyebrow">Run {E(rid)} · engine aegis {E(record["software"]["aegis"])} · checklist {E(comp["checklist"])} · pack {v}</div>'
           '<h1 class="t">Evidence pack</h1><p class="sub">What this run did, on which data, with which versions, and proof that its controls work.</p>')
        b = st.columns([1, 1, 1, 2], vertical_alignment="center")
        bundle = {f["file"]: json.loads((pack / f["file"]).read_text()) for f in man["files"] if f["format"] == "JSON"}
        b[0].download_button("Download JSON", json.dumps({"manifest": man, "files": bundle}, indent=2), f"{rid}_{v}_evidence.json", "application/json", width="stretch")
        b[1].download_button("Readable report (HTML)", (pack / "report.html").read_bytes(), f"{rid}_{v}_report.html", "text/html", width="stretch")
        is_aud = ME["role"] == "internal_auditor"
        if b[2].button("Replay this run", type="primary", disabled=not is_aud, width="stretch"):
            with st.spinner("Replaying from the saved input and the run's own configuration…"):
                runner.replay(rid)
            st.rerun()
        if not is_aud:
            b[3].markdown('<p class="muted">Replay: internal auditor.</p>', unsafe_allow_html=True)
        if comp["status"] == "COMPLETE":
            md(f'<div class="banner b-ok"><b>Status: COMPLETE · publication allowed.</b> {comp["numerator"]} of {comp["denominator"]} applicable items; '
               f'{len(comp["excluded"])} items not applicable, with their reason recorded.</div>')
        else:
            more = "…" if len(comp["missing"]) > 6 else ""
            md(f'<div class="banner b-bad"><b>Status: {comp["status"]} · publication blocked.</b> {len(comp["missing"])} item(s) missing: '
               f'{E(", ".join(comp["missing"][:6]))}{more}. Alert AN08 EVIDENCE_GAP raised, escalated to {E(comp["escalation"] or "")}.</div>')
        integ = evidence.verify_integrity(pack)
        rp = repro.get("comparison")
        n_block = sum(1 for lst in cfg.checklist["run_items"].values() for it in lst if it.get("blocker"))
        ev2_col = "#1D6B3A" if not comp["blockers_missing"] else "#9B1C14"
        ev3_col = "#1D6B3A" if integ["ok"] else "#9B1C14"
        chain = "linked to the previous run" if man["previous_run_manifest_sha256"] else "first run of the chain"
        if rp:
            ev4_val, ev4_col = ("Reproduced", "#1D6B3A") if rp["ok"] else ("Differs", "#9B1C14")
            ev4_txt = f'same {rp["alerts_saved"]} alert IDs · max score gap {rp["max_score_difference"]} (tolerance {rp["tolerance"]})'
        else:
            ev4_val, ev4_col, ev4_txt = "Not replayed", "#4A5363", "the internal auditor replays a saved run"
        kpis([f'<div class="k"><div class="h">EV-01 · COMPLETENESS</div><div class="n">{comp["completion_pct"]} %</div><div class="bar"><i style="width:{comp["completion_pct"]}%"></i></div>'
              f'<div class="l">{comp["numerator"]} of {comp["denominator"]} applicable items · target ≥ {comp["minimum_pct"]} % and no gap</div></div>',
              f'<div class="k"><div class="h">EV-02 · BLOCKING ITEMS</div><div class="n" style="color:{ev2_col}">{n_block - len(comp["blockers_missing"])} / {n_block}</div>'
              f'<div class="l">input data, catalogue and profile versions, software versions, file index</div></div>',
              f'<div class="k"><div class="h">EV-03 · INTEGRITY</div><div class="n" style="color:{ev3_col}">{integ["verified"]} / {integ["files"]}</div>'
              f'<div class="l">files match their SHA-256 · {chain}</div></div>',
              f'<div class="k"><div class="h">EV-04 · REPLAY</div><div class="n" style="color:{ev4_col}">{ev4_val}</div><div class="l">{ev4_txt}</div></div>'], 4)
        c1, c2 = st.columns(2, gap="medium")
        canaries = cert.get("canaries", [])
        ok = cert.get("caught", 0) == len(canaries)
        cert_pill = pill(("Valid" if ok else "Not valid") + f' · {cert.get("caught", 0)} of {len(canaries)} caught', "p-ok" if ok else "p-high")
        with c1:
            md(f'<div class="tw" style="padding:16px 18px"><div style="display:flex;justify-content:space-between"><h2 class="s">Effectiveness certificate</h2>{cert_pill}</div>'
               f'<p class="muted">A shadow copy of this run\'s input received canary errors (seed {cert.get("seed")}). AEGIS had to find them without knowing where they were.</p>'
               + table([("Canary", "34%"), ("Where", "26%"), ("Expected control", "22%"), ("Result", "18%")],
                       [[E(c["kind"].replace("_", " ").capitalize()), f'{E(c.get("country", ""))} · {E(c.get("first_period", ""))}', E(", ".join(c.get("expected_controls", []))),
                         '<b style="color:#1D6B3A">Caught</b>' if c["caught"] else '<b style="color:#9B1C14">Missed</b>'] for c in canaries])
               + '<p class="muted">If a canary is missed, the run is flagged and escalated to the control owner.</p></div>')
        with c2:
            md('<div class="tw" style="padding:16px 18px"><h2 class="s">File index (manifest)</h2>'
               + table([("File", "38%"), ("Component (Appendix B)", "34%"), ("SHA-256", "28%")],
                       [[f'<span class="mono">{E(f["file"])}</span>', E(f["component"]), f'<span class="mono">{f["sha256"][:10]}…</span>'] for f in man["files"]])
               + '<p class="muted">Saved under the run ID, never overwritten. Retention period set by policy, not in code.</p></div>')
        md('<p class="muted">Hashes detect a change; they do not prevent it.</p>')

    # ============================================================== GOVERNANCE
    elif page == "governance":
        scope_line = "" if ME["scope"] == "all" else f" · scope: {E(SCOPE_TXT)}"
        md(f'<div class="eyebrow">Governance · access policy {E(cfg.versions["access_policy"])} · catalogue {E(cfg.versions["catalogue"])} · profile {E(cfg.versions["profile"])}{scope_line}</div>'
           '<h1 class="t">Parameters and access by role</h1><p class="sub">Each role sees and changes only what its job needs. Whoever proposes a parameter never decides it, '
           'and no one can lower a threshold to silence alerts on their own data.</p>')
        kpis([f'<div class="k"><div class="h" style="color:#0F5F66">{t}</div><div class="l" style="font-size:13px">{d_}</div></div>' for t, d_ in [
            ("LEAST PRIVILEGE", "Parameters a role does not use are hidden, not just locked."),
            ("SCOPE BY DATA DOMAIN", "A reviewer sees only the countries and series assigned to them."),
            ("PROPOSE ≠ DECIDE", "The data specialist drafts a change; the control owner approves it after non-regression."),
            ("NOTHING EDITED IN PLACE", "Every change is a new version; decisions and evidence are append-only.")]], 4)
        LV = {"decide": ("Decide", "#0F5F66", 600), "propose": ("Propose", "#1D4ED8", 600), "view": ("View", "#121826", 400),
              "view_scope": ("View, own scope", "#121826", 400), "act": ("Act", "#0F5F66", 600), "hidden": ("Hidden", "#6B7280", 400)}
        OBJ = {"thresholds_and_severities": "Alert thresholds and severities", "detection_settings": "Detection settings (windows, methods)",
               "triage_rules": "Triage rules (common shock, coherence)", "scope_countries_series": "Countries and series in scope",
               "source_data_and_runs": "Source files and runs", "error_register": "Error register (test answer key)",
               "review_decisions": "Review decisions", "evidence_pack": "Evidence pack", "control_catalogue": "Control catalogue",
               "roles_access_retention": "Roles, access and retention period"}
        roles = cfg.access["roles"]

        def cell(o, r):
            t, col, w = LV[cfg.access["objects"][o][r]]
            return f'<span style="color:{col};font-weight:{w}">{t}</span>'

        md('<h2 class="s">Access matrix <span class="muted" style="font-weight:400">· Decide = approves a new version · Propose = drafts it · View = read-only · Hidden = not shown</span></h2>'
           + table([("What", "22%")] + [(ROLE_LABEL[r], "13%") for r in roles], [[f"<b>{E(OBJ[o])}</b>"] + [cell(o, r) for r in roles] for o in OBJ]))
        lv = level("thresholds_and_severities")
        if lv == "hidden":
            md('<div class="banner b-warn">Thresholds and detection settings are not shown to your role.</div>')
        else:
            md('<h2 class="s">Governed parameters</h2>' + table([("Parameter", "40%"), ("Key", "34%"), ("Current value", "12%"), ("Allowed range", "14%")],
                [[E(lab), f'<span class="mono">{E(k)}</span>', f"<b>{governance._get(cfg.profile, k)}</b>", f"{lo} – {hi}"] for k, (lab, lo, hi) in governance.CHANGEABLE.items()]))
        if lv == "propose":
            with st.container(key="card_propose"):
                md('<h2 class="s">Propose a change</h2><p class="muted">Non-regression runs automatically on the test and reference data. A change that loses a deliberate error is blocked.</p>')
                c = st.columns([2, 1, 3, 1], vertical_alignment="bottom")
                p = c[0].selectbox("Parameter", list(governance.CHANGEABLE), format_func=lambda k: governance.CHANGEABLE[k][0])
                val = c[1].number_input("New value", value=float(governance._get(cfg.profile, p)))
                why = c[2].text_input("Reason", placeholder="e.g. reviewer feedback 'Threshold too sensitive'")
                if c[3].button("Propose", type="primary", width="stretch"):
                    try:
                        with st.spinner("Running non-regression…"):
                            governance.propose(p, int(val) if p.endswith("min_repeats") else val, uid, why)
                        st.rerun()
                    except (ValueError, PermissionError) as ex:
                        st.error(str(ex))
        for ch in sorted(governance.changes().values(), key=lambda c: c["change_id"], reverse=True):
            nr, cur = ch["non_regression"]["candidate"], ch["non_regression"]["current"]
            path = ch["path"].split(" (")[0].upper()
            colour = "#1D4ED8" if ch["status"] == "awaiting decision" else "#1D6B3A" if ch["status"] == "approved" else "#9B1C14"
            lost = " · lost " + ", ".join(nr["lost"]) if nr["lost"] else ""
            by = " · decided by " + E(ch["decided_by"]) if ch.get("decided_by") else ""
            with st.container(key=f"card_{ch['change_id']}"):
                c = st.columns([4, 1.4], vertical_alignment="center")
                c[0].markdown(f'<div style="font-size:12px;font-weight:700;color:{colour}">CHANGE {E(ch["change_id"])} · PROPOSED BY {E(ch["proposed_by"])} · {E(path)} PATH · {E(ch["status"].upper())}</div>'
                              f'<h2 class="s" style="margin:4px 0">{E(ch["label"])} {ch["from"]} → {ch["to"]} · profile {E(cfg.profile["profile_id"])} v{E(ch["profile_version"])}</h2>'
                              f'<div class="muted">Non-regression {"passed" if nr["passed"] else "failed"}: {nr["errors_caught_by_expected_control"]} of {nr["errors_total"]} deliberate errors still caught'
                              f'{lost} · reference alerts {cur["reference_alerts"]} → {nr["reference_alerts"]} · reason: {E(ch["reason"])}{by}</div>', unsafe_allow_html=True)
                if lv == "decide" and ch["status"] in ("awaiting decision", "blocked by non-regression"):
                    r1, r2 = c[1].columns(2)
                    for col, okk, lab in ((r1, False, "Reject"), (r2, True, "Approve")):
                        if col.button(lab, key=f"{ch['change_id']}_{lab}", type="primary" if okk else "secondary", disabled=okk and not nr["passed"], width="stretch"):
                            try:
                                governance.decide(ch["change_id"], uid, okk)
                                st.rerun()
                            except (ValueError, PermissionError) as ex:
                                st.error(str(ex))
        if level("control_catalogue") != "hidden":
            with st.expander(f"Control catalogue {cfg.catalogue['catalogue_id']} · {len(cfg.catalogue['controls'])} controls with all brief Appendix C.2 fields"):
                md(table([("ID", "6%"), ("Name", "15%"), ("Objective", "25%"), ("Type", "14%"), ("Severity", "9%"), ("Owner · reviewer", "15%"), ("If it fails", "16%")],
                         [[f"<b>{c_['id']}</b>", E(c_["name"]), E(c_["objective"]), E(c_["type"]), E(str(c_["severity"])),
                           E(f"{c_['owner']} · {c_['reviewer']}"), f'<span class="muted">{E(c_["failure_handling"])}</span>'] for c_ in cfg.catalogue["controls"]]))
        md('<p class="muted">In the MVP, roles come from "Acting as"; in production they come from SG identity and access management (SSO).</p>')

    # ============================================================== REVIEWER-TIME TEST (brief §7.3)
    elif page == "timing":
        md('<div class="eyebrow">Brief §7.3 · controlled reviewer-time test</div><h1 class="t">Reviewer-time test</h1>'
           '<p class="sub">The same alerts in two formats: a bare list (series, period, score) and AEGIS\'s explained alerts. Decision time is recorded per alert, '
           'with the order of the formats. Practice only: no official decision is recorded.</p>')
        rid = pick_run("reference", "Reference run")
        run_dir, record, alerts, events = runner._load_run(rid)
        out_dir = run_dir / "review_time_test"
        c = st.columns([1, 1, 3], vertical_alignment="bottom")
        nn = c[0].number_input("Number of alerts", 10, 20, 12)
        sess = st.session_state.get("rt")
        if c[1].button("Start a new session", type="primary") or (sess and sess.get("run") != rid):
            rng = random.Random()
            sample = rng.sample([a["alert_id"] for a in alerts], min(int(nn), len(alerts)))
            st.session_state["rt"] = sess = {"run": rid, "id": f"RT-{int(time.time())}", "sample": sample,
                                             "order": rng.choice([["bare", "explained"], ["explained", "bare"]]), "fmt": 0, "i": 0, "t0": time.time(), "results": []}
        by_id = {a["alert_id"]: a for a in alerts}
        evm = {i: e for e in events for i in e["alert_ids"]}
        if sess and sess["fmt"] < 2:
            fmt, aid = sess["order"][sess["fmt"]], sess["sample"][sess["i"]]
            a = by_id[aid]
            with st.container(key="card_rt"):
                md(f'<div class="eyebrow">Format {sess["fmt"] + 1} of 2 · {"bare list" if fmt == "bare" else "AEGIS explained"} · alert {sess["i"] + 1} of {len(sess["sample"])}</div>')
                if fmt == "bare":
                    md(table([("Series", "40%"), ("Period", "30%"), ("Score", "30%")], [[a["series_id"], a["period"], str(a["score"])]]))
                else:
                    e = evm[aid]
                    md(f'<p><span class="mono">{E(aid)}</span> · {E(a["control_id"])} · score <b>{a["score"]}</b> / {E(str(a["threshold"]))} · {sev_pill(a["severity"])} '
                       f'{pill(*CAUSE[e["likely_cause"]])}</p><p>{E(a["summary"])}</p>')
                cols = st.columns(5)
                for col, s_ in zip(cols, list(STATUS_FIELDS) + ["Unresolved"]):
                    if col.button(s_, key=f"{sess['id']}_{sess['fmt']}_{sess['i']}_{s_}", width="stretch"):
                        sess["results"].append({"session": sess["id"], "reviewer_id": uid, "format": fmt, "format_position": sess["fmt"] + 1,
                                                "alert_id": aid, "status": s_, "seconds": round(time.time() - sess["t0"], 2)})
                        sess["i"] += 1
                        if sess["i"] == len(sess["sample"]):
                            sess["fmt"], sess["i"] = sess["fmt"] + 1, 0
                            if sess["fmt"] == 2:
                                out_dir.mkdir(exist_ok=True)
                                (out_dir / f"{sess['id']}.json").write_text(json.dumps(sess["results"], indent=2))
                        sess["t0"] = time.time()
                        st.rerun()
        elif sess:
            md(f'<div class="banner b-ok">Session {E(sess["id"])} saved.</div>')
        files = sorted(out_dir.glob("RT-*.json")) if out_dir.exists() else []
        if files:
            res = pd.DataFrame([r for f_ in files for r in json.loads(f_.read_text())])
            med = res.groupby("format")["seconds"].median()
            piv = res.pivot_table(index=["session", "alert_id"], columns="format", values="status", aggfunc="first").dropna()
            agree = (piv["bare"] == piv["explained"]).mean() * 100 if len(piv) and {"bare", "explained"} <= set(piv.columns) else float("nan")
            kpis([f'<div class="k"><div class="n">{med.get("bare", float("nan")):.1f} s</div><div class="l">median decision time, bare list</div></div>',
                  f'<div class="k hero"><div class="n">{med.get("explained", float("nan")):.1f} s</div><div class="l">median decision time, AEGIS explained</div></div>',
                  f'<div class="k"><div class="n">{agree:.0f} %</div><div class="l">decisions agreeing across formats</div></div>',
                  f'<div class="k"><div class="n">{int((res.status == "Unresolved").sum())}</div><div class="l">unresolved</div></div>'], 4)
            md('<p class="muted">Agreement does not establish correctness. The second format benefits from having seen the alert once: the order of the formats is recorded '
               'so this effect can be discussed. Claim a time saving only if these figures support it.</p>')
            st.dataframe(res, hide_index=True, width="stretch")
