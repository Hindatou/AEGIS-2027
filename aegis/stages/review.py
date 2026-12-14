"""Stage 5 – Record human review (controls RV-01, RV-02).

Input:  ranked alerts and their explanations, a reviewer, a status and its fields
Output: status, reason, reviewer ID, decision date and time, follow-up details (brief Table 8)
Rules:  the application suggests, the reviewer decides; an incomplete decision is refused (RV-01) and the
        alert stays unresolved; decisions are appended, never edited (a new decision supersedes the old one);
        a reviewer decides only within their scope (access policy).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

STATUS_FIELDS = {
    "Confirmed anomaly": ["reason", "proposed_action"],
    "Expected movement": ["explanation"],
    "False positive": ["reason", "feedback_label"],
    "Deferred": ["reason", "info_needed", "follow_up_owner", "target_date"],
}
FEEDBACK_LABELS = ["Threshold too sensitive", "Known event not modelled", "Duplicate of another alert",
                   "Data revision at source", "Method limitation", "Wrong likely-cause suggestion", "Other"]


class DecisionRefused(ValueError):
    """RV-01 or access refusal; the message lists what is missing."""


def user(access: dict, user_id: str) -> dict:
    for u in access["demo_users"]:
        if u["id"] == user_id:
            return u
    raise DecisionRefused(f"Unknown user {user_id}")


def validate(status: str, fields: dict, reviewer_id: str, today: date | None = None) -> list[str]:
    if status not in STATUS_FIELDS:
        return [f"a status among {', '.join(STATUS_FIELDS)}"]
    missing = [f for f in STATUS_FIELDS[status] if not str(fields.get(f, "")).strip()]
    if not reviewer_id:
        missing.append("reviewer_id")
    if status == "False positive" and fields.get("feedback_label") and fields["feedback_label"] not in FEEDBACK_LABELS:
        missing.append("a feedback label from the list")
    if status == "Deferred" and fields.get("target_date"):
        if date.fromisoformat(fields["target_date"]) < (today or date.today()):
            missing.append("a target date that is not in the past")
    return missing


def record_decision(run_dir: Path, alerts: list[dict], alert_ids: list[str], status: str, fields: dict,
                    reviewer_id: str, access: dict, suggested_cause: str | None = None) -> list[dict]:
    """Record one decision for one or several alerts (an event). Returns the records written."""
    u = user(access, reviewer_id)
    if u["role"] != "business_reviewer":
        raise DecisionRefused(f"{reviewer_id} is a {u['role']}: only a business reviewer records a decision")
    by_id = {a["alert_id"]: a for a in alerts}
    unknown = [i for i in alert_ids if i not in by_id]
    if unknown:
        raise DecisionRefused(f"Unknown alerts: {', '.join(unknown)}")
    if u["scope"] != "all":
        outside = [i for i in alert_ids if by_id[i]["country"] not in u["scope"]]
        if outside:
            raise DecisionRefused(f"Outside {reviewer_id}'s scope: {', '.join(outside)}")
    missing = validate(status, fields, reviewer_id)
    if missing:
        raise DecisionRefused("RV-01: decision not recorded. Missing: " + ", ".join(missing))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = [{"alert_id": i, "status": status, "fields": {k: fields[k] for k in STATUS_FIELDS[status]},
                "reviewer_id": reviewer_id, "decided_at": now, "suggested_cause": suggested_cause}
               for i in alert_ids]
    path = Path(run_dir) / "review" / "decisions.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:                      # append-only
        for r in records:
            f.write(json.dumps(r) + "\n")
    return records


def current_decisions(run_dir: Path) -> dict[str, dict]:
    """Latest decision per alert; earlier ones stay in the file as history."""
    path = Path(run_dir) / "review" / "decisions.jsonl"
    out: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            out[r["alert_id"]] = r
    return out


def overdue(decisions: dict[str, dict], today: date | None = None) -> list[str]:
    """RV-02: Deferred alerts past their target date."""
    t = today or date.today()
    return [i for i, d in decisions.items()
            if d["status"] == "Deferred" and date.fromisoformat(d["fields"]["target_date"]) < t]
