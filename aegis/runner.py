"""One run = one execution on saved data with defined settings (brief §2.1).

run()      stages 1-4, canary certificate, frozen alerts, evidence pack v1 under runs/<run_id>/
decide()   record a review decision (stage 5), then a new evidence pack version
replay()   EV-04: rerun from the saved input, the run's own config snapshot and compare alert IDs and scores
verify()   brief §3.2 step 5: compare a test run's frozen alerts with the error register
"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from . import canary
from .config import CONFIG_DIR, ROOT, Config, load_config, load_datasets_manifest, load_sources, sha256_file
from .evidence import RUNS_DIR, build_pack, latest_pack, now, software_versions, verify_integrity
from .periods import q_range
from .stages.detect import stage_detect
from .stages.explain import stage_explain
from .stages.load import stage_load
from .stages.quality import stage_quality
from .stages.review import current_decisions, record_decision
from .triage import group_events, triage
from .verify import compare, read_register

SEV = {"High": 0, "Medium": 1, "Low": 2}
INSTRUCTIONS = ("pip install -r requirements.txt; python scripts/aegis.py replay <run_id>. The replay reads the "
                "saved input and the run's own configuration snapshot (runs/<run_id>/config), reruns stages 1-4 and "
                "compares alert IDs and scores with the saved alerts within the documented tolerance.")


def _rank(alerts: list[dict]) -> list[dict]:
    def ratio(a):
        t = a["threshold"]
        return (a["score"] or 0) / t if isinstance(t, (int, float)) and t else 0
    alerts.sort(key=lambda a: (SEV.get(a["severity"], 3), -ratio(a), a["alert_id"]))
    for i, a in enumerate(alerts, 1):
        a["rank"] = i
    return alerts


def _expected_rows(cfg: Config) -> int:
    s = cfg.profile["scope"]
    return len(s["countries"]) * len(cfg.profile["source"]["datasets"]) * len(q_range(s["first_period"], s["last_period"]))


def _engine(input_path: Path, expected_sha: str, cfg: Config, run_date: date) -> dict:
    """Stages 1 to 4. Pure: same inputs and configuration give the same alerts."""
    sources = load_sources()
    downloaded = date.fromisoformat(sources[0]["downloaded_at"][:10])
    ld = stage_load(input_path, expected_sha, _expected_rows(cfg), downloaded, run_date, cfg)
    stages = [{"stage": "1 Load", "status": ld.status, "detail": f"{ld.row_count} rows"}]
    out = {"load": ld, "stages": stages, "alerts": [], "events": [], "quality": None, "abstentions": []}
    if ld.status != "OK":
        return out
    q = stage_quality(ld.rows, cfg)
    out["quality"] = q
    stages.append({"stage": "2 Quality", "status": "STOPPED" if q.stop else "OK",
                   "detail": f"{sum(r['result'] == 'FAIL' for r in q.results)} check(s) failed; reconciliation "
                             f"{'balanced' if q.bridge['balanced'] else 'NOT balanced'}"})
    if q.stop:
        return out
    d = stage_detect(q.clean, q.meta, cfg)
    stages.append({"stage": "3 Detect", "status": "OK", "detail": f"{len(d.alerts)} alerts, {len(d.abstentions)} abstentions"})
    alerts = _rank(stage_explain(q.alerts + d.alerts, q.meta, cfg))
    events = triage(group_events(alerts), q.clean, q.meta, cfg)
    stages.append({"stage": "4 Explain", "status": "OK",
                   "detail": f"{sum(a['explanation_status'] == 'complete' for a in alerts)} of {len(alerts)} explanations "
                             f"complete; {len(events)} events"})
    out.update(alerts=alerts, events=events, abstentions=d.abstentions)
    return out


def run(dataset: str, started_by: str = "PA-01", run_date: date | None = None) -> dict:
    cfg = load_config()
    m = load_datasets_manifest()[dataset]
    src = ROOT / m["file"]
    started = datetime.now(timezone.utc)
    run_id = f"RUN-{started.strftime('%Y%m%d-%H%M%S')}-{dataset[:3].upper()}"
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)                     # never overwrite a run
    (run_dir / "input").mkdir()
    shutil.copy2(src, run_dir / "input" / src.name)
    shutil.copytree(CONFIG_DIR, run_dir / "config")                 # configuration snapshot used by this run

    res = _engine(run_dir / "input" / src.name, m["sha256"], cfg, run_date or started.date())
    ld, q = res["load"], res["quality"]
    status = ("STOPPED AT LOAD" if ld.status != "OK" else "STOPPED AT QUALITY" if q is None or q.stop
              else "AWAITING REVIEW")
    cert = canary.certificate(ld.rows, res["alerts"], cfg) if status == "AWAITING REVIEW" else None
    if cert:
        res["stages"].append({"stage": "6 Evidence – CN-01", "status": "OK" if cert["status"] == "valid" else "ESCALATED",
                              "detail": f"{cert['caught']} of {len(cert['canaries'])} canary errors caught"})
    alerts, events = res["alerts"], res["events"]
    record = {
        "run": {"run_id": run_id, "dataset": dataset, "started_at": started.isoformat(timespec="seconds"),
                "ended_at": now(), "started_by": started_by, "status": status},
        "input": {"file_name": src.name, "sha256": ld.sha256, "recorded_sha256": m["sha256"], "rows": ld.row_count,
                  "saved_copy": f"runs/{run_id}/input/{src.name}", "sources": load_sources(),
                  "required_columns": cfg.profile["load"]["required_columns"],
                  "column_types": "period = YYYY-Qn, value = number or empty"},
        "versions": cfg.versions,
        "config_files": cfg.fingerprints,
        "scope": {"countries": cfg.profile["scope"]["countries"],
                  "period": [cfg.profile["scope"]["first_period"], cfg.profile["scope"]["last_period"]],
                  "series": sorted(q.meta) if q else []},
        "model": {"methods": {
                      "rules": "DQ-01..03, DT-02 stale series, DT-03 cross-series consistency",
                      "univariate": "DT-01 robust z-score (median, MAD x 1.4826) of the quarterly log change",
                      "comparison group": "DT-04 peer divergence, same quarter",
                      "change over time": "DT-05 temporary level shift vs extrapolated path"},
                  "settings": cfg.profile["detection"], "triage": cfg.profile["triage"],
                  "training_period": "not applicable: no trained model, rolling windows only",
                  "random_seed": "not applicable to detection; canary seed in certificate.json"},
        "execution": {"stages": res["stages"], "row_count": ld.row_count, "checks": ld.checks + (q.results if q else []),
                      "reconciliation": q.bridge if q else None, "abstentions": res["abstentions"],
                      "warnings": [c for c in ld.checks + (q.results if q else []) if c["result"] != "PASS"]},
        "summary": {"alerts": len(alerts), "events": len(events),
                    "by_reason": {k: sum(a["reason_code"] == k for a in alerts) for k in sorted({a["reason_code"] for a in alerts})},
                    "by_likely_cause": {k: sum(e["likely_cause"] == k for e in events) for k in sorted({e["likely_cause"] for e in events})},
                    "high_severity": sum(a["severity"] == "High" for a in alerts)},
        "software": software_versions(),
        "instructions": INSTRUCTIONS,
        "certificate": cert,
    }
    (run_dir / "record.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    (run_dir / "alerts.json").write_text(json.dumps(alerts, indent=2, default=str), encoding="utf-8")   # frozen
    (run_dir / "events.json").write_text(json.dumps(events, indent=2, default=str), encoding="utf-8")
    pack = build_pack(run_dir, record, alerts, events, {}, cfg)
    return {"run_id": run_id, "run_dir": str(run_dir), "status": status, "alerts": len(alerts), "events": len(events),
            "certificate": f"{cert['caught']}/{len(cert['canaries'])}" if cert else None,
            "evidence": {"version": pack["version"], "status": pack["completeness"]["status"],
                         "completion_pct": pack["completeness"]["completion_pct"]}}


def _load_run(run_id: str):
    run_dir = RUNS_DIR / run_id
    record = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
    alerts = json.loads((run_dir / "alerts.json").read_text(encoding="utf-8"))
    events = json.loads((run_dir / "events.json").read_text(encoding="utf-8"))
    return run_dir, record, alerts, events


def decide(run_id: str, alert_ids: list[str], status: str, fields: dict, reviewer_id: str) -> dict:
    run_dir, record, alerts, events = _load_run(run_id)
    cfg = load_config(run_dir / "config")
    ev = {i: e["likely_cause"] for e in events for i in e["alert_ids"]}
    recs = record_decision(run_dir, alerts, alert_ids, status, fields, reviewer_id, cfg.access,
                           suggested_cause=ev.get(alert_ids[0]))
    pack = build_pack(run_dir, record, alerts, events, current_decisions(run_dir), cfg)
    return {"recorded": len(recs), "evidence_version": pack["version"], "evidence_status": pack["completeness"]["status"]}


def replay(run_id: str) -> dict:
    run_dir, record, alerts, events = _load_run(run_id)
    cfg = load_config(run_dir / "config")
    tol = cfg.profile["replay"]["score_tolerance"]
    res = _engine(run_dir / "input" / record["input"]["file_name"], record["input"]["recorded_sha256"], cfg,
                  date.fromisoformat(record["run"]["started_at"][:10]))
    saved = {a["alert_id"]: a["score"] for a in alerts}
    again = {a["alert_id"]: a["score"] for a in res["alerts"]}
    common = saved.keys() & again.keys()
    diffs = [abs((saved[k] or 0) - (again[k] or 0)) for k in common]
    result = {"control": "EV-04", "replayed_at": now(), "alerts_saved": len(saved), "alerts_replayed": len(again),
              "identical_alert_ids": saved.keys() == again.keys(),
              "only_in_saved": sorted(saved.keys() - again.keys()), "only_in_replay": sorted(again.keys() - saved.keys()),
              "max_score_difference": max(diffs, default=0.0), "tolerance": tol}
    result["ok"] = result["identical_alert_ids"] and result["max_score_difference"] <= tol
    (run_dir / "replays").mkdir(exist_ok=True)
    (run_dir / "replays" / f"{result['replayed_at'].replace(':', '')}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    record["replay"] = result
    pack = build_pack(run_dir, record, alerts, events, current_decisions(run_dir), cfg)
    return {**result, "evidence_version": pack["version"]}


def verify(run_id: str) -> dict:
    """Open the error register only after the alerts of a test run are saved (brief §3.2 steps 4-5)."""
    run_dir, record, alerts, _ = _load_run(run_id)
    if record["run"]["dataset"] != "test":
        raise ValueError("Only a test run is compared with the error register")
    frozen = run_dir / "alerts.json"
    v = compare(alerts, read_register())
    v |= {"run_id": run_id, "alerts_file_sha256": sha256_file(frozen), "compared_at": now(),
          "alerts_saved_at": record["run"]["ended_at"]}
    (run_dir / "verification.json").write_text(json.dumps(v, indent=2), encoding="utf-8")
    return v


def integrity(run_id: str) -> dict:
    return verify_integrity(latest_pack(RUNS_DIR / run_id))


def list_runs() -> list[dict]:
    out = []
    for d in sorted(RUNS_DIR.glob("RUN-*"), reverse=True):
        try:
            r = json.loads((d / "record.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        p = latest_pack(d)
        m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
        out.append({"run_id": r["run"]["run_id"], "dataset": r["run"]["dataset"], "started_at": r["run"]["started_at"],
                    "started_by": r["run"]["started_by"], "status": r["run"]["status"], "alerts": r["summary"]["alerts"],
                    "events": r["summary"]["events"], "evidence_version": m["pack_version"],
                    "evidence_status": m["completion_status"], "completion_pct": m["completion_pct"],
                    "profile": r["versions"]["profile"], "catalogue": r["versions"]["catalogue"]})
    return out
