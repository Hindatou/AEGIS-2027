"""AEGIS interface (Streamlit). Run: streamlit run app/streamlit_app.py

Every screen applies the access policy (config/access_policy.yaml): a role sees and changes only what its job
needs; a business reviewer sees only the countries in their scope. In the MVP the user is chosen in the sidebar;
in production it would come from SG identity and access management.
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aegis import evidence, governance, runner  # noqa: E402
from aegis.config import load_config  # noqa: E402
from aegis.periods import q_index  # noqa: E402
from aegis.stages.review import FEEDBACK_LABELS, STATUS_FIELDS, DecisionRefused, current_decisions, overdue  # noqa: E402

st.set_page_config(page_title="AEGIS", layout="wide")
CAUSE = {"probable_data_error": "🟠 Probable data error", "probable_economic_movement": "🔵 Probable economic movement",
         "indeterminate": "⚪ Indeterminate"}
ROLE_LABEL = {"production_analyst": "Production analyst", "business_reviewer": "Business reviewer",
              "control_owner": "Control owner", "data_specialist": "Model or data specialist",
              "internal_auditor": "Internal auditor", "it_department": "IT department"}

cfg = load_config()
users = {u["id"]: u for u in cfg.access["demo_users"]}


def level(obj: str) -> str:
    return cfg.access["objects"][obj][ME["role"]]


def in_scope(country: str) -> bool:
    return ME["scope"] == "all" or country in ME["scope"]


def run_data(run_id: str):
    run_dir, record, alerts, events = runner._load_run(run_id)
    return run_dir, record, alerts, events


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("## AEGIS")
    st.caption("Anomaly Explanation, Governance, Integrity & Surveillance")
    uid = st.selectbox("You are acting as", list(users), format_func=lambda i: f"{i} · {ROLE_LABEL[users[i]['role']]}")
    ME = users[uid]
    scope = "all countries" if ME["scope"] == "all" else ", ".join(ME["scope"])
    st.caption(f"Scope: {scope}")
    page = st.radio("Screen", ["Runs", "Event desk", "Event review", "Evidence", "Governance", "Reviewer-time test"])
    st.divider()
    st.caption(f"Profile {cfg.versions['profile']} · catalogue {cfg.versions['catalogue']} · "
               f"checklist {cfg.versions['checklist']} · access {cfg.versions['access_policy']}")

runs = runner.list_runs()


def pick_run(key: str, dataset: str | None = None):
    opts = [r for r in runs if dataset is None or r["dataset"] == dataset]
    if not opts:
        st.info("No saved run yet. A production analyst starts one on the Runs screen.")
        st.stop()
    labels = {r["run_id"]: f"{r['run_id']} · {r['dataset']} · {r['alerts']} alerts" for r in opts}
    default = st.session_state.get("run_id") if st.session_state.get("run_id") in labels else opts[0]["run_id"]
    rid = st.selectbox("Run", list(labels), index=list(labels).index(default), format_func=labels.get, key=key)
    st.session_state["run_id"] = rid
    return rid


# ================================================================ RUNS
if page == "Runs":
    st.title("Runs")
    st.caption("One run = one execution on saved data with defined settings. Runs are never overwritten.")
    c1, c2 = st.columns([1, 2])
    with c1:
        ds = st.radio("Dataset", ["reference", "test"], horizontal=True)
        if st.button("▶ Start a run", type="primary", disabled=level("source_data_and_runs") != "act"):
            with st.spinner("Running stages 1 to 6…"):
                out = runner.run(ds, uid)
            st.success(f"{out['run_id']}: {out['alerts']} alerts in {out['events']} events · canaries "
                       f"{out['certificate']} · evidence v{out['evidence']['version']} {out['evidence']['status']}")
            st.session_state["run_id"] = out["run_id"]
            st.rerun()
        if level("source_data_and_runs") != "act":
            st.caption("Only the production analyst starts runs.")
    with c2:
        q = st.text_input("Search runs (ID, dataset, status, profile)")
        df = pd.DataFrame(runs)
        if q and not df.empty:
            df = df[df.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
        st.dataframe(df, hide_index=True, width="stretch")

    tests = [r for r in runs if r["dataset"] == "test"]
    if tests:
        st.subheader("Compare a test run with the error register (brief §3.2, step 5)")
        rid = st.selectbox("Test run", [r["run_id"] for r in tests])
        run_dir = evidence.RUNS_DIR / rid
        if level("error_register") == "hidden":
            st.info("The error register is visible only to the model or data specialist and the internal auditor.")
        elif (run_dir / "verification.json").exists():
            v = json.loads((run_dir / "verification.json").read_text())
            st.success(f"Alerts frozen at {v['alerts_saved_at']} (SHA-256 {v['alerts_file_sha256'][:16]}…), compared at {v['compared_at']}.")
            k = st.columns(4)
            k[0].metric("Errors found", f"{v['errors_found']} / {v['errors_total']}")
            k[1].metric("Errors missed", v["errors_missed"])
            k[2].metric("% of errors detected", f"{v['pct_errors_detected']} %")
            k[3].metric("% of alerts matching an error", f"{v['pct_alerts_matching']} %")
            st.dataframe(pd.DataFrame([{"error": e["error_id"], "type": e["type"], "series": e["series_id"],
                                        "periods": f"{e['periods'][0]} → {e['periods'][-1]}", "found": e["found"],
                                        "expected control raised": e["expected_control_raised"],
                                        "matching alerts": ", ".join(e["matching_alerts"])} for e in v["errors"]]),
                         hide_index=True, width="stretch")
            st.caption(f"Matching rule: {v['matching_rule']}. {len(v['other_alerts'])} other alerts are discussed on the "
                       "reference run: they may be genuine movements, not mistakes.")
        elif level("error_register") == "act":
            st.caption("The alerts of this run are already saved (frozen). Opening the register now cannot change them.")
            if st.button("🔓 Open the register and compare"):
                runner.verify(rid)
                st.rerun()
        else:
            st.info("Not compared yet. The model or data specialist opens the register.")

# ================================================================ EVENT DESK
elif page == "Event desk":
    st.title("Event desk")
    st.caption("Alerts grouped by event. AEGIS suggests a likely cause; the reviewer decides. An alert is a potential issue, not a confirmed error.")
    rid = pick_run("desk_run")
    run_dir, record, alerts, events = run_data(rid)
    dec = current_decisions(run_dir)
    if level("review_decisions") == "act" or level("evidence_pack") == "view_scope":
        events = [e for e in events if in_scope(e["country"])]
        alerts = [a for a in alerts if in_scope(a["country"])]
    by_id = {a["alert_id"]: a for a in alerts}

    def status_of(e):
        s = {dec.get(i, {}).get("status", "New") for i in e["alert_ids"]}
        return s.pop() if len(s) == 1 else "Mixed"

    cert = record.get("certificate") or {}
    k = st.columns(5)
    k[0].metric("Events to review", len(events), f"from {len(alerts)} alerts", delta_color="off")
    for col, c in zip(k[1:4], CAUSE):
        col.metric(CAUSE[c], sum(e["likely_cause"] == c for e in events))
    k[4].metric("Canary errors caught", f"{cert.get('caught', 0)} / {len(cert.get('canaries', []))}")
    od = overdue(dec)
    if od:
        st.warning(f"RV-02: {len(od)} Deferred alert(s) past their target date – escalated to the control owner: {', '.join(od)}")

    f = st.columns(6)
    countries = f[0].multiselect("Country", sorted({e["country"] for e in events}))
    periods = sorted({a["period"] for a in alerts}, key=q_index)
    pr = f[1].select_slider("Period", periods, value=(periods[0], periods[-1])) if len(periods) > 1 else (periods[0], periods[0]) if periods else None
    sev = f[2].multiselect("Severity", ["High", "Medium"])
    meth = f[3].multiselect("Method", sorted({m for e in events for m in e["methods_agreeing"]}))
    stat = f[4].multiselect("Review status", ["New", "Confirmed anomaly", "Expected movement", "False positive", "Deferred", "Mixed"])
    cause = f[5].multiselect("Likely cause", list(CAUSE), format_func=CAUSE.get)
    rows = []
    for e in events:
        if countries and e["country"] not in countries: continue
        if pr and not (q_index(pr[0]) <= q_index(e["last_period"]) and q_index(e["first_period"]) <= q_index(pr[1])): continue
        if sev and e["severity"] not in sev: continue
        if meth and not set(meth) & set(e["methods_agreeing"]): continue
        if stat and status_of(e) not in stat: continue
        if cause and e["likely_cause"] not in cause: continue
        s = e["signals"]
        rows.append({"event": e["event_id"], "periods": f"{e['first_period']} → {e['last_period']}", "alerts": len(e["alert_ids"]),
                     "severity": e["severity"], "methods agreeing": ", ".join(e["methods_agreeing"]),
                     "likely cause (suggestion)": CAUSE[e["likely_cause"]],
                     "A · common shock": s["A_common_shock"]["label"], "B · coherence": s["B_coherence"]["label"],
                     "C · shape": s["C_shape"]["label"], "decision": status_of(e)})
    df = pd.DataFrame(rows)
    sel = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row")
    if sel.selection.rows:
        st.session_state["event_id"] = df.iloc[sel.selection.rows[0]]["event"]
        st.info(f"Selected {st.session_state['event_id']}: open **Event review** in the sidebar.")

# ================================================================ EVENT REVIEW
elif page == "Event review":
    rid = pick_run("review_run")
    run_dir, record, alerts, events = run_data(rid)
    events = [e for e in events if in_scope(e["country"])] if ME["scope"] != "all" else events
    if not events:
        st.info("No event in your scope for this run.")
        st.stop()
    ids = [e["event_id"] for e in events]
    eid = st.selectbox("Event", ids, index=ids.index(st.session_state["event_id"]) if st.session_state.get("event_id") in ids else 0)
    ev = next(e for e in events if e["event_id"] == eid)
    by_id = {a["alert_id"]: a for a in alerts}
    ev_alerts = [by_id[i] for i in ev["alert_ids"]]
    dec = current_decisions(run_dir)
    key = f"opened_{rid}_{eid}"
    st.session_state.setdefault(key, time.time())

    st.title(f"{eid} · {ev['first_period']} → {ev['last_period']}")
    st.markdown(f"**AEGIS suggests: {CAUSE[ev['likely_cause']]}** — {ev['likely_cause_reason']}. "
                f"Methods agreeing: {ev['consensus']} ({', '.join(ev['methods_agreeing'])}).")
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Why: three independent signals")
        c = st.columns(3)
        for col, (k_, name) in zip(c, [("A_common_shock", "A · Common shock"), ("B_coherence", "B · Credit and ratio"), ("C_shape", "C · Shape of the move")]):
            s = ev["signals"][k_]
            col.markdown(f"**{name}**  \n### {s['label']}\n{s['detail']}")
        data = pd.read_csv(run_dir / "input" / record["input"]["file_name"], dtype={"value": str})
        series = sorted({a["series_id"] for a in ev_alerts})
        sid = st.radio("Series", series, horizontal=True)
        d = data[(data.series_id == sid) & (data.value != "")].drop_duplicates(["series_id", "period"]).copy()
        d["value"] = d["value"].astype(float)
        d = d.sort_values("period", key=lambda s: s.map(q_index))
        fig = go.Figure(go.Scatter(x=d.period, y=d.value, mode="lines", name=sid, line=dict(color="#1D4ED8")))
        for a in [a for a in ev_alerts if a["series_id"] == sid]:
            pts = d[d.period.isin(a["periods"])]
            fig.add_trace(go.Scatter(x=pts.period, y=pts.value, mode="markers", name=a["alert_id"], marker=dict(size=11, color="#B4430A")))
            if a.get("expected_range"):
                lo, hi = a["expected_range"]
                fig.add_trace(go.Scatter(x=[a["period"], a["period"]], y=[lo, hi], mode="lines", name="expected range",
                                         line=dict(color="#0F5F66", width=8), opacity=0.35))
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")
        st.subheader("Alerts in this event")
        for a in ev_alerts:
            with st.expander(f"{a['alert_id']} · {a['control_id']} · score {a['score']} / {a['threshold']} · {a['severity']} · {dec.get(a['alert_id'], {}).get('status', 'New')}"):
                st.write(a["summary"])
                st.caption(f"Method: {a['method']}")
                st.dataframe(pd.DataFrame(a["observations"], columns=["observation", "value"]), hide_index=True)
    with right:
        st.subheader("Your decision")
        can = level("review_decisions") == "act" and in_scope(ev["country"])
        if not can:
            st.info("Only a business reviewer with this country in scope records a decision.")
        status = st.radio("Status (brief, Table 8)", list(STATUS_FIELDS), disabled=not can)
        fields = {}
        for fname in STATUS_FIELDS[status]:
            if fname == "feedback_label":
                fields[fname] = st.selectbox("Feedback label", [""] + FEEDBACK_LABELS, disabled=not can)
            elif fname == "target_date":
                v = st.date_input("Target review date", value=None, disabled=not can)
                fields[fname] = v.isoformat() if v else ""
            elif fname == "follow_up_owner":
                fields[fname] = st.selectbox("Follow-up owner", [""] + [u for u in users if users[u]["role"] in ("data_specialist", "business_reviewer")], disabled=not can)
            else:
                fields[fname] = st.text_area(fname.replace("_", " ").capitalize() + " (required)", disabled=not can)
        targets = st.multiselect("Apply to", ev["alert_ids"], default=ev["alert_ids"], disabled=not can)
        if st.button(f"Record decision for {len(targets)} alert(s)", type="primary", disabled=not can or not targets):
            try:
                out = runner.decide(rid, targets, status, fields, uid)
                secs = round(time.time() - st.session_state.pop(key), 1)
                with open(run_dir / "review" / "timings.jsonl", "a") as f_:
                    f_.write(json.dumps({"event_id": eid, "reviewer_id": uid, "seconds": secs, "alerts": len(targets)}) + "\n")
                st.success(f"Recorded for {out['recorded']} alert(s) in {secs} s · evidence pack v{out['evidence_version']} {out['evidence_status']}")
            except DecisionRefused as e:
                st.error(str(e))

# ================================================================ EVIDENCE
elif page == "Evidence":
    st.title("Evidence pack")
    rid = pick_run("ev_run")
    run_dir = evidence.RUNS_DIR / rid
    versions = sorted((run_dir / "evidence").glob("v*"), key=lambda p: int(p.name[1:]))
    v = st.selectbox("Pack version", [p.name for p in versions], index=len(versions) - 1)
    pack = run_dir / "evidence" / v
    comp = json.loads((pack / "completeness.json").read_text())
    man = json.loads((pack / "manifest.json").read_text())
    cert = json.loads((pack / "certificate.json").read_text()) or {}
    if comp["status"] == "COMPLETE":
        st.success(f"COMPLETE · publication allowed · {comp['completion_pct']} % ({comp['numerator']}/{comp['denominator']}, checklist {comp['checklist']})")
    else:
        st.error(f"{comp['status']} · publication blocked · AN08 EVIDENCE_GAP · escalation {comp['escalation']} · missing: {', '.join(comp['missing'])}")
    k = st.columns(4)
    k[0].metric("EV-01 completeness", f"{comp['completion_pct']} %")
    k[1].metric("EV-02 blockers missing", len(comp["blockers_missing"]))
    k[2].metric("CN-01 canaries caught", f"{cert.get('caught', 0)} / {len(cert.get('canaries', []))}")
    k[3].metric("Previous run linked", "yes" if man["previous_run_manifest_sha256"] else "first run")
    can_audit = level("evidence_pack") == "act" and ME["role"] == "internal_auditor"
    b = st.columns(3)
    if b[0].button("EV-03 Verify integrity", disabled=not can_audit):
        r = evidence.verify_integrity(pack)
        (st.success if r["ok"] else st.error)(f"{r['verified']} of {r['files']} files match their SHA-256" + (f" · changed: {', '.join(r['changed'])}" if r["changed"] else ""))
    if b[1].button("EV-04 Replay this run", disabled=not can_audit):
        with st.spinner("Replaying from the saved input and the run's own configuration…"):
            r = runner.replay(rid)
        (st.success if r["ok"] else st.error)(f"{'Reproduced' if r['ok'] else 'Differs'}: {r['alerts_replayed']} alerts, identical IDs {r['identical_alert_ids']}, "
                                              f"max score difference {r['max_score_difference']} (tolerance {r['tolerance']}) · new pack v{r['evidence_version']}")
    if not can_audit:
        b[2].caption("Integrity check and replay: internal auditor.")
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Effectiveness certificate")
        st.caption(cert.get("note", ""))
        st.dataframe(pd.DataFrame([{"canary": c["kind"], "where": f"{c.get('series_id')} · {c.get('first_period')}",
                                    "expected": ", ".join(c.get("expected_controls", [])), "caught": c["caught"]}
                                   for c in cert.get("canaries", [])]), hide_index=True, width="stretch")
    with c2:
        st.subheader("File index (manifest)")
        st.dataframe(pd.DataFrame(man["files"])[["file", "component", "format", "sha256", "created_at"]], hide_index=True, width="stretch")
    d = st.columns(2)
    d[0].download_button("⬇ Readable report (HTML)", (pack / "report.html").read_bytes(), f"{rid}_{v}_report.html", "text/html")
    bundle = {f["file"]: json.loads((pack / f["file"]).read_text()) for f in man["files"] if f["format"] == "JSON"}
    d[1].download_button("⬇ Evidence (JSON)", json.dumps({"manifest": man, "files": bundle}, indent=2), f"{rid}_{v}_evidence.json", "application/json")

# ================================================================ GOVERNANCE
elif page == "Governance":
    st.title("Parameters and access by role")
    st.caption("Least privilege · scope by data domain · whoever proposes never decides · nothing edited in place.")
    lv = level("thresholds_and_severities")
    st.subheader("Governed parameters")
    if lv == "hidden":
        st.info("Thresholds and detection settings are not shown to your role.")
    else:
        st.dataframe(pd.DataFrame([{"parameter": lab, "key": k, "current value": governance._get(cfg.profile, k), "allowed range": f"{lo} – {hi}"}
                                   for k, (lab, lo, hi) in governance.CHANGEABLE.items()]), hide_index=True, width="stretch")
        st.caption(f"Profile {cfg.versions['profile']} · effective {cfg.profile['effective_date']} · status {cfg.profile['status']}")
    if lv == "propose":
        with st.form("propose"):
            st.markdown("**Propose a change** (automatic non-regression on the test and reference data)")
            p = st.selectbox("Parameter", list(governance.CHANGEABLE), format_func=lambda k: governance.CHANGEABLE[k][0])
            val = st.number_input("New value", value=float(governance._get(cfg.profile, p)))
            why = st.text_area("Reason (e.g. reviewer feedback 'Threshold too sensitive')")
            if st.form_submit_button("Propose"):
                try:
                    with st.spinner("Running non-regression…"):
                        c = governance.propose(p, int(val) if p.endswith("min_repeats") else val, uid, why)
                    (st.success if c["non_regression"]["candidate"]["passed"] else st.error)(f"{c['change_id']}: {c['status']}")
                except (ValueError, PermissionError) as e:
                    st.error(str(e))
    st.subheader("Change requests")
    ch = list(governance.changes().values())
    if ch:
        st.dataframe(pd.DataFrame([{"change": c["change_id"], "parameter": c["label"], "from → to": f"{c['from']} → {c['to']}",
                                    "proposed by": c["proposed_by"], "non-regression": f"{c['non_regression']['candidate']['errors_caught_by_expected_control']}/{c['non_regression']['candidate']['errors_total']} errors kept"
                                    + (f" · lost {', '.join(c['non_regression']['candidate']['lost'])}" if c['non_regression']['candidate']['lost'] else ""),
                                    "reference alerts": f"{c['non_regression']['current']['reference_alerts']} → {c['non_regression']['candidate']['reference_alerts']}",
                                    "status": c["status"], "decided by": c.get("decided_by", "")} for c in ch]), hide_index=True, width="stretch")
        pending = [c["change_id"] for c in ch if c["status"] in ("awaiting decision", "blocked by non-regression")]
        if lv == "decide" and pending:
            cid = st.selectbox("Decide on", pending)
            note = st.text_input("Note")
            a, r = st.columns(2)
            for col, ok, lab in ((a, True, "Approve new version"), (r, False, "Reject")):
                if col.button(lab):
                    try:
                        out = governance.decide(cid, uid, ok, note)
                        st.success(f"{cid}: {out['status']}" + (f" · profile v{out['new_profile_version']}, previous archived" if ok else ""))
                        st.cache_data.clear()
                    except (ValueError, PermissionError) as e:
                        st.error(str(e))
    else:
        st.caption("No change request yet.")
    st.subheader("Access matrix")
    mat = pd.DataFrame(cfg.access["objects"]).T.rename(columns=ROLE_LABEL)
    st.dataframe(mat, width="stretch")
    if level("control_catalogue") != "hidden":
        st.subheader(f"Control catalogue {cfg.catalogue['catalogue_id']}")
        st.dataframe(pd.DataFrame(cfg.catalogue["controls"])[["id", "name", "objective", "type", "layer", "stage", "severity",
                                                                "frequency", "owner", "reviewer", "failure_handling", "version", "effective_date"]],
                     hide_index=True, width="stretch")

# ================================================================ REVIEWER-TIME TEST (brief §7.3)
elif page == "Reviewer-time test":
    st.title("Controlled reviewer-time test (brief §7.3)")
    st.caption("The same alerts reviewed in two formats: a bare list (series, period, score) and AEGIS's ranked alerts with "
               "explanations. Decision time is recorded per alert, with the order of the formats. Practice only: no official decision is recorded.")
    rid = pick_run("rt_run", "reference")
    run_dir, record, alerts, events = run_data(rid)
    out_dir = run_dir / "review_time_test"
    n = st.slider("Number of alerts", 10, 20, 12)
    sess = st.session_state.setdefault("rt", None)
    if st.button("Start a new session") or sess is None or sess.get("run") != rid:
        rng = random.Random()
        sample = rng.sample([a["alert_id"] for a in alerts], min(n, len(alerts)))
        order = rng.choice([["bare", "explained"], ["explained", "bare"]])
        sess = st.session_state["rt"] = {"run": rid, "id": f"RT-{int(time.time())}", "sample": sample, "order": order,
                                         "fmt": 0, "i": 0, "t0": time.time(), "results": []}
    by_id = {a["alert_id"]: a for a in alerts}
    ev = {i: e for e in events for i in e["alert_ids"]}
    if sess["fmt"] < 2:
        fmt, aid = sess["order"][sess["fmt"]], sess["sample"][sess["i"]]
        a = by_id[aid]
        st.markdown(f"**Format {sess['fmt'] + 1} of 2: {'bare list' if fmt == 'bare' else 'AEGIS explained'}** · alert {sess['i'] + 1} of {len(sess['sample'])}")
        if fmt == "bare":
            st.table(pd.DataFrame([{"series": a["series_id"], "period": a["period"], "score": a["score"]}]))
        else:
            e = ev[aid]
            st.markdown(f"**{aid}** · {a['control_id']} · score {a['score']} / {a['threshold']} · {a['severity']}  \n{a['summary']}  \n"
                        f"Likely cause: {CAUSE[e['likely_cause']]} ({e['likely_cause_reason']})")
        cols = st.columns(5)
        for col, s in zip(cols, list(STATUS_FIELDS) + ["Unresolved"]):
            if col.button(s, key=f"{sess['id']}_{sess['fmt']}_{sess['i']}_{s}"):
                sess["results"].append({"session": sess["id"], "reviewer_id": uid, "format": fmt, "format_position": sess["fmt"] + 1,
                                        "alert_id": aid, "status": s, "seconds": round(time.time() - sess["t0"], 2)})
                sess["i"] += 1
                if sess["i"] == len(sess["sample"]):
                    sess["fmt"], sess["i"] = sess["fmt"] + 1, 0
                    if sess["fmt"] == 2:
                        out_dir.mkdir(exist_ok=True)
                        (out_dir / f"{sess['id']}.json").write_text(json.dumps(sess["results"], indent=2))
                sess["t0"] = time.time()
                st.rerun()
    else:
        st.success(f"Session {sess['id']} saved.")
    files = sorted(out_dir.glob("RT-*.json")) if out_dir.exists() else []
    if files:
        res = pd.DataFrame([r for f in files for r in json.loads(f.read_text())])
        st.subheader("Results (all saved sessions)")
        med = res.groupby("format")["seconds"].median()
        piv = res.pivot_table(index=["session", "alert_id"], columns="format", values="status", aggfunc="first").dropna()
        agree = (piv["bare"] == piv["explained"]).mean() * 100 if len(piv) else float("nan")
        k = st.columns(4)
        k[0].metric("Median time, bare list", f"{med.get('bare', float('nan')):.1f} s")
        k[1].metric("Median time, explained", f"{med.get('explained', float('nan')):.1f} s")
        k[2].metric("Decisions agreeing", f"{agree:.0f} %")
        k[3].metric("Unresolved", int((res.status == "Unresolved").sum()))
        st.caption("Agreement does not establish correctness. The second format benefits from having seen the alert once: "
                   "the order of the formats is recorded so that this effect can be discussed. Claim a time saving only if these figures support it.")
        st.dataframe(res, hide_index=True, width="stretch")
