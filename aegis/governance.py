"""Governed parameter changes: propose -> automatic non-regression -> decide -> new profile version.

Whoever proposes never decides (access policy: data specialist proposes, control owner decides).
Non-regression is never lightened: a change that loses an injected error caught by its expected control is
blocked. An approved change writes a NEW profile version; the previous file is archived in config/history/,
never overwritten. Every step is appended to config/changes.jsonl.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import shutil
from datetime import date, datetime, timezone

import yaml

from .config import CONFIG_DIR, load_config, load_datasets_manifest
from .runner import _engine
from .verify import compare, read_register
from .stages.review import user

LOG = CONFIG_DIR / "changes.jsonl"
PROFILE = CONFIG_DIR / "profile_bis_credit.yaml"
CHANGEABLE = {  # parameter path -> (label, min, max)
    "detection.unusual_change.threshold": ("DT-01 alert threshold (robust z)", 2.0, 12.0),
    "detection.peers.threshold": ("DT-04 alert threshold (robust z)", 2.0, 12.0),
    "detection.cross_series.tolerance_pct": ("DT-03 implied GDP tolerance (%)", 1.0, 20.0),
    "detection.stale.min_repeats": ("DT-02 repeats before alert", 1, 6),
    "triage.common_shock.share_of_countries": ("TR-01 common shock share", 0.3, 0.9),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get(d: dict, path: str):
    for k in path.split("."):
        d = d[k]
    return d


def _set(d: dict, path: str, value) -> None:
    keys = path.split(".")
    for k in keys[:-1]:
        d = d[k]
    d[keys[-1]] = value


def _log(entry: dict) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def history() -> list[dict]:
    if not LOG.exists():
        return []
    return [json.loads(l) for l in LOG.read_text(encoding="utf-8").splitlines() if l.strip()]


def changes() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for e in history():
        out.setdefault(e["change_id"], {}).update(e)
    return out


def _non_regression(cfg, profile: dict) -> dict:
    trial = dataclasses.replace(cfg, profile=profile)
    m = load_datasets_manifest()
    from .config import ROOT
    day = date(2026, 12, 15)
    t = _engine(ROOT / m["test"]["file"], m["test"]["sha256"], trial, day)
    r = _engine(ROOT / m["reference"]["file"], m["reference"]["sha256"], trial, day)
    v = compare(t["alerts"], read_register())
    lost = [e["error_id"] for e in v["errors"] if not e["expected_control_raised"]]
    return {"errors_total": v["errors_total"], "errors_caught_by_expected_control": v["errors_total"] - len(lost),
            "lost": lost, "test_alerts": len(t["alerts"]), "reference_alerts": len(r["alerts"]),
            "reference_events": len(r["events"]), "pct_alerts_matching": v["pct_alerts_matching"], "passed": not lost}


def propose(param: str, new_value: float, proposer_id: str, reason: str) -> dict:
    cfg = load_config()
    u = user(cfg.access, proposer_id)
    if cfg.access["objects"]["thresholds_and_severities"].get(u["role"]) != "propose":
        raise PermissionError(f"{proposer_id} ({u['role']}) cannot propose a parameter change")
    if param not in CHANGEABLE:
        raise ValueError(f"{param} is not a governed parameter")
    label, lo, hi = CHANGEABLE[param]
    if not lo <= new_value <= hi:
        raise ValueError(f"{label}: allowed range {lo} to {hi}")
    if not reason.strip():
        raise ValueError("A reason is required")
    old = _get(cfg.profile, param)
    candidate = copy.deepcopy(cfg.profile)
    _set(candidate, param, new_value)
    base = _non_regression(cfg, cfg.profile)
    test = _non_regression(cfg, candidate)
    change_id = f"CR-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    entry = {"change_id": change_id, "param": param, "label": label, "from": old, "to": new_value,
             "profile_version": cfg.profile["profile_version"], "proposed_by": proposer_id, "reason": reason,
             "proposed_at": _now(), "path": "Light (standard change: reversible parameter, public data)",
             "non_regression": {"current": base, "candidate": test},
             "status": "awaiting decision" if test["passed"] else "blocked by non-regression"}
    _log(entry)
    return entry


def decide(change_id: str, approver_id: str, approve: bool, note: str = "") -> dict:
    cfg = load_config()
    c = changes().get(change_id)
    if not c:
        raise ValueError(f"Unknown change {change_id}")
    u = user(cfg.access, approver_id)
    if cfg.access["objects"]["thresholds_and_severities"].get(u["role"]) != "decide":
        raise PermissionError(f"{approver_id} ({u['role']}) cannot decide a parameter change")
    if approver_id == c["proposed_by"]:
        raise PermissionError("Segregation of duties: the author of a change never decides it")
    if c["status"] not in ("awaiting decision", "blocked by non-regression"):
        raise ValueError(f"{change_id} is already {c['status']}")
    if approve and c["status"] != "awaiting decision":
        raise PermissionError("Non-regression failed: the change cannot be approved")
    if approve and cfg.profile["profile_version"] != c["profile_version"]:
        raise ValueError("The profile changed since the proposal: propose again")
    entry = {"change_id": change_id, "decided_by": approver_id, "decided_at": _now(), "note": note}
    if approve:
        hist = CONFIG_DIR / "history"
        hist.mkdir(exist_ok=True)
        old_v = cfg.profile["profile_version"]
        shutil.copy2(PROFILE, hist / f"profile_bis_credit_v{old_v}.yaml")          # archived, never overwritten
        major, minor, patch = (int(x) for x in old_v.split("."))
        new_v = f"{major}.{minor + 1}.0"
        text = PROFILE.read_text(encoding="utf-8")
        data = yaml.safe_load(text)
        _set(data, c["param"], c["to"])
        data["profile_version"] = new_v
        data["effective_date"] = date.today().isoformat()
        data["status"] = "approved"
        header = "".join(l + "\n" for l in text.splitlines() if l.startswith("#"))
        PROFILE.write_text(header + f"# v{new_v}: {c['change_id']} {c['param']} {c['from']} -> {c['to']}, "
                           f"approved by {approver_id}\n\n" + yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                           encoding="utf-8")
        entry |= {"status": "approved", "new_profile_version": new_v, "archived": f"config/history/profile_bis_credit_v{old_v}.yaml"}
    else:
        entry |= {"status": "rejected"}
    _log(entry)
    return {**c, **entry}
