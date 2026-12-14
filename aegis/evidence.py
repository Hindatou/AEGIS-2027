"""Stage 6 – Generate evidence (controls EV-01 to EV-04, AN08).

Every run is saved under runs/<run_id>/ and never overwritten. Its evidence pack is a numbered version
(evidence/v1, v2 …): a new review decision produces a new version, the previous one is kept.
Each pack holds JSON records, a readable HTML report, and a manifest listing every file with its location,
format, SHA-256 and creation time. The manifest also carries the SHA-256 of the previous run's manifest
(hash chain), so that a later change to an earlier run becomes visible.
Completion is computed with the frozen checklist (config/evidence_checklist.yaml), item by item, alert by alert.
"""
from __future__ import annotations

import html
import json
import platform
import shutil
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from .config import ROOT, Config, sha256_bytes, sha256_file
from .stages.review import STATUS_FIELDS

RUNS_DIR = ROOT / "runs"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def software_versions() -> dict:
    libs = {}
    for name in ("pandas", "numpy", "PyYAML", "streamlit"):
        try:
            libs[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            libs[name] = None
    from . import __version__
    commit = None
    head = ROOT / ".git" / "HEAD"
    if head.exists():
        ref = head.read_text().strip()
        if ref.startswith("ref:"):
            p = ROOT / ".git" / ref.split(" ", 1)[1]
            commit = p.read_text().strip() if p.exists() else None
        else:
            commit = ref
    return {"aegis": __version__, "git_commit": commit, "python": platform.python_version(), "libraries": libs}


def _write(pack: Path, rel: str, content: str | bytes, component: str, fmt: str) -> dict:
    p = pack / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else content
    p.write_bytes(data)
    return {"file": rel, "component": component, "format": fmt, "bytes": len(data),
            "sha256": sha256_bytes(data), "created_at": now()}


def previous_manifest_hash(run_id: str) -> str | None:
    if not RUNS_DIR.exists():
        return None
    runs = sorted((p for p in RUNS_DIR.iterdir() if p.is_dir() and p.name < run_id), key=lambda p: p.name)
    for r in reversed(runs):
        versions = sorted((r / "evidence").glob("v*/manifest.json"), key=lambda p: int(p.parent.name[1:]))
        if versions:
            return sha256_file(versions[-1])
    return None


# ------------------------------------------------------------------ checklist (EV-01, EV-02)
def completeness(record: dict, alerts: list[dict], decisions: dict, files_ok: bool, cfg: Config) -> dict:
    cl = cfg.checklist
    items = []

    def add(iid, comp, ok, blocker=False, na=None):
        items.append({"id": iid, "component": comp, "complete": bool(ok) if na is None else None,
                      "applicable": na is None, "not_applicable_reason": na, "blocker": blocker})

    r = record
    present = {
        "run_id": r["run"]["run_id"], "started_at": r["run"]["started_at"], "ended_at": r["run"]["ended_at"],
        "started_by": r["run"]["started_by"], "source_url": all(s.get("source_url") for s in r["input"]["sources"]),
        "download_date": all(s.get("downloaded_at") for s in r["input"]["sources"]),
        "file_name": r["input"]["file_name"], "sha256": r["input"]["sha256"],
        "required_columns_and_types_version": r["input"]["required_columns"] and r["versions"]["profile"],
        "saved_input_dataset": r["input"]["saved_copy"], "control_catalogue_version": r["versions"]["catalogue"],
        "profile_version_and_thresholds": r["versions"]["profile"] and r["config_files"],
        "selected_countries_and_series": r["scope"]["series"], "methods_and_settings": r["model"]["methods"],
        "code_or_model_version": r["software"]["aegis"], "step_logs": r["execution"]["stages"],
        "row_counts": r["execution"]["row_count"] is not None, "control_results": r["execution"]["checks"],
        "warnings_and_failures": "warnings" in r["execution"], "alert_dataset": "alerts.json",
        "summary_metrics": r["summary"], "report_reference": "report.html",
        "software_and_library_versions": r["software"]["libraries"], "instructions_to_repeat": r["instructions"],
        "manifest_with_location_format_hash_created_at": files_ok, "canary_certificate": r.get("certificate"),
    }
    for comp, lst in cl["run_items"].items():
        for it in lst:
            na = None
            if it["field"] == "training_period":
                na = it["not_applicable_if"]
            elif it["field"] == "random_seed":
                na = it["not_applicable_if"]                     # detection has no random process
            elif it["field"] == "comparison_of_results":
                na = None if r.get("replay") else it["not_applicable_if"]
            ok = r.get("replay", {}).get("ok") if it["field"] == "comparison_of_results" else present.get(it["field"])
            add(it["id"], comp, ok, it.get("blocker", False), na)
    for a in alerts:
        for it in cl["per_alert_items"]:
            f = it["field"]
            val = {"supporting_observations": a.get("observations"), "summary_max_80_words":
                   a.get("explanation_status") == "complete", "rank": a.get("rank")}.get(f, a.get(f))
            ok = val is not None and val != [] and val != ""
            if f == "observed_value" and a["reason_code"] == "AN01":
                add(f"{it['id']}:{a['alert_id']}", "alert_evidence", None, na="absent or empty value is the finding")
                continue
            add(f"{it['id']}:{a['alert_id']}", "alert_evidence", ok)
        d = decisions.get(a["alert_id"])
        if d is None:
            add(f"RV:{a['alert_id']}", "review_evidence", None, na="alert still New: no decision yet")
            continue
        add(f"RV-A:{a['alert_id']}", "review_evidence", d.get("status"))
        add(f"RV-B:{a['alert_id']}", "review_evidence", d.get("reviewer_id"))
        add(f"RV-C:{a['alert_id']}", "review_evidence", d.get("decided_at"))
        for k in STATUS_FIELDS[d["status"]]:
            add(f"RV-{k}:{a['alert_id']}", "review_evidence", d["fields"].get(k))
    app = [i for i in items if i["applicable"]]
    done = [i for i in app if i["complete"]]
    missing = [i["id"] for i in app if not i["complete"]]
    blockers = [i["id"] for i in app if i["blocker"] and not i["complete"]]
    pct = round(100 * len(done) / len(app), 1) if app else 0.0
    status = "REJECTED" if blockers else "INCOMPLETE" if missing else "COMPLETE"
    return {"checklist": cl["checklist_id"], "numerator": len(done), "denominator": len(app),
            "completion_pct": pct, "minimum_pct": cl["minimum_completion_pct"],
            "excluded": [{"id": i["id"], "reason": i["not_applicable_reason"]} for i in items if not i["applicable"]],
            "missing": missing, "blockers_missing": blockers, "status": status,
            "an08_evidence_gap": bool(missing),
            "escalation": None if status == "COMPLETE" else ("level 2: change committee" if blockers else "level 1: control owner"),
            "items": items}


# ------------------------------------------------------------------ report
def report_html(record: dict, alerts: list[dict], events: list[dict], decisions: dict, comp: dict, manifest: list[dict]) -> str:
    e = html.escape
    rows = "".join(
        f"<tr><td>{a['rank']}</td><td><code>{e(a['alert_id'])}</code></td><td>{e(a['control_id'])}</td>"
        f"<td>{a['severity']}</td><td>{a['score']} / {e(str(a['threshold']))}</td><td>{e(a.get('event_id', ''))}</td>"
        f"<td>{e(a['summary'])}</td><td>{e(decisions.get(a['alert_id'], {}).get('status', 'New'))}</td></tr>" for a in alerts)
    ev = "".join(f"<tr><td><code>{e(x['event_id'])}</code></td><td>{x['first_period']} → {x['last_period']}</td>"
                 f"<td>{len(x['alert_ids'])}</td><td>{e(x['likely_cause'].replace('_', ' '))}</td>"
                 f"<td>{e(x['likely_cause_reason'])}</td></tr>" for x in events)
    mf = "".join(f"<tr><td><code>{e(m['file'])}</code></td><td>{e(m['component'])}</td><td>{m['format']}</td>"
                 f"<td><code>{m['sha256']}</code></td><td>{m['created_at']}</td></tr>" for m in manifest)
    cert = record.get("certificate") or {}
    run = record["run"]
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>AEGIS evidence report {e(run['run_id'])}</title>
<style>body{{font:14px/1.5 Arial,sans-serif;color:#121826;max-width:1100px;margin:32px auto;padding:0 20px}}h1,h2{{color:#121826}}
table{{border-collapse:collapse;width:100%;font-size:12.5px;margin-bottom:18px}}th,td{{border-bottom:1px solid #DDE1E7;padding:5px 6px;text-align:left;vertical-align:top}}
th{{background:#F2F4F7}}code{{font-size:11.5px}}.s{{padding:8px 12px;border-radius:6px;background:#F2F4F7}}</style></head><body>
<h1>AEGIS evidence report – {e(run['run_id'])}</h1>
<p class="s">Input <b>{e(record['input']['file_name'])}</b> · SHA-256 <code>{record['input']['sha256']}</code><br>
Started {run['started_at']} by {e(run['started_by'])} · status <b>{e(run['status'])}</b><br>
Versions: {e(', '.join(f'{k} {v}' for k, v in record['versions'].items()))} · engine {e(record['software']['aegis'])}</p>
<h2>Evidence completeness (EV-01, EV-02)</h2>
<p>Status <b>{comp['status']}</b> · {comp['completion_pct']} % ({comp['numerator']} of {comp['denominator']} applicable items, checklist {comp['checklist']}) ·
missing: {e(', '.join(comp['missing']) or 'none')} · blockers missing: {e(', '.join(comp['blockers_missing']) or 'none')}</p>
<h2>Effectiveness certificate (CN-01)</h2>
<p>{cert.get('caught', 0)} of {len(cert.get('canaries', []))} canary errors caught (seed {cert.get('seed')}) – certificate {e(cert.get('status', 'n/a'))}.</p>
<h2>Events and likely cause (advisory, the reviewer decides)</h2>
<table><tr><th>Event</th><th>Periods</th><th>Alerts</th><th>Likely cause</th><th>Why</th></tr>{ev}</table>
<h2>Alerts and decisions</h2>
<table><tr><th>#</th><th>Alert</th><th>Control</th><th>Severity</th><th>Score / threshold</th><th>Event</th><th>Summary</th><th>Decision</th></tr>{rows}</table>
<h2>File index (manifest)</h2>
<table><tr><th>File</th><th>Component</th><th>Format</th><th>SHA-256</th><th>Created</th></tr>{mf}</table>
<p style="color:#555;font-size:12px">Public BIS data only. An alert is a potential issue, not a confirmed error. Hashes detect changes; they do not prevent them.</p>
</body></html>"""


# ------------------------------------------------------------------ pack
def build_pack(run_dir: Path, record: dict, alerts: list[dict], events: list[dict], decisions: dict, cfg: Config) -> dict:
    ev_dir = Path(run_dir) / "evidence"
    n = len(list(ev_dir.glob("v*"))) + 1 if ev_dir.exists() else 1
    pack = ev_dir / f"v{n}"
    pack.mkdir(parents=True)
    rel = f"runs/{Path(run_dir).name}/evidence/v{n}"
    j = lambda o: json.dumps(o, indent=2, ensure_ascii=False, default=str)
    files = []
    files.append(_write(pack, "run.json", j(record["run"]), "Run identity", "JSON"))
    src_copy = Path(run_dir) / "input" / record["input"]["file_name"]
    files.append(_write(pack, f"input/{record['input']['file_name']}", src_copy.read_bytes(), "Input evidence", "CSV"))
    files.append(_write(pack, "input.json", j(record["input"]), "Input evidence", "JSON"))
    for name in sorted(record["config_files"]):
        files.append(_write(pack, f"config/{name}", (Path(run_dir) / "config" / name).read_bytes(), "Configuration", "YAML"))
    files.append(_write(pack, "model.json", j(record["model"]), "Model evidence", "JSON"))
    files.append(_write(pack, "execution_log.json", j(record["execution"]), "Execution evidence", "JSON"))
    files.append(_write(pack, "alerts.json", j(alerts), "Alert evidence", "JSON"))
    files.append(_write(pack, "events.json", j(events), "Alert evidence", "JSON"))
    files.append(_write(pack, "review.json", j([{"alert_id": a["alert_id"], **decisions.get(a["alert_id"], {"status": "New"})} for a in alerts]),
                        "Review evidence", "JSON"))
    files.append(_write(pack, "output.json", j(record["summary"]), "Output evidence", "JSON"))
    files.append(_write(pack, "certificate.json", j(record.get("certificate")), "Effectiveness (CN-01)", "JSON"))
    files.append(_write(pack, "reproducibility.json", j({"software": record["software"], "instructions": record["instructions"],
                                                        "comparison": record.get("replay")}), "Reproducibility", "JSON"))
    comp = completeness(record, alerts, decisions, True, cfg)
    files.append(_write(pack, "completeness.json", j({k: v for k, v in comp.items() if k != "items"} | {"items": comp["items"]}),
                        "Index of evidence files", "JSON"))
    files.append(_write(pack, "report.html", report_html(record, alerts, events, decisions, comp, files), "Output evidence", "HTML"))
    for f in files:
        f["location"] = f"{rel}/{f['file']}"
    manifest = {"run_id": record["run"]["run_id"], "pack_version": n, "created_at": now(),
                "previous_run_manifest_sha256": previous_manifest_hash(record["run"]["run_id"]),
                "completion_status": comp["status"], "completion_pct": comp["completion_pct"], "files": files}
    (pack / "manifest.json").write_text(j(manifest), encoding="utf-8")
    return {"version": n, "path": str(pack), "completeness": comp, "manifest": manifest}


def latest_pack(run_dir: Path) -> Path:
    versions = sorted((Path(run_dir) / "evidence").glob("v*"), key=lambda p: int(p.name[1:]))
    return versions[-1]


def verify_integrity(pack: Path) -> dict:
    """EV-03: recompute every file's SHA-256 and compare with the manifest."""
    m = json.loads((Path(pack) / "manifest.json").read_text(encoding="utf-8"))
    changed = [f["file"] for f in m["files"] if not (Path(pack) / f["file"]).exists()
               or sha256_file(Path(pack) / f["file"]) != f["sha256"]]
    return {"control": "EV-03", "files": len(m["files"]), "verified": len(m["files"]) - len(changed),
            "changed": changed, "ok": not changed, "checked_at": now()}
