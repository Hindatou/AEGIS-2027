"""Stage 5 review rules, stage 6 evidence (EV-01..04, AN08), canary certificate and full runs."""
import json
from datetime import date

import pytest

from aegis import evidence, runner
from aegis.stages.review import DecisionRefused

RUN_DATE = date(2026, 12, 15)


@pytest.fixture(scope="module")
def runs_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("runs")
    mp = pytest.MonkeyPatch()
    mp.setattr(evidence, "RUNS_DIR", d)
    mp.setattr(runner, "RUNS_DIR", d)
    yield d
    mp.undo()


@pytest.fixture(scope="module")
def ref_run(runs_dir):
    return runner.run("reference", "PA-01", RUN_DATE)


@pytest.fixture(scope="module")
def test_run(runs_dir, ref_run):
    return runner.run("test", "PA-01", RUN_DATE)


def pack(run_id, runs_dir):
    p = evidence.latest_pack(runs_dir / run_id)
    return p, json.loads((p / "completeness.json").read_text())


# ---------------- runs and evidence
def test_reference_run_produces_a_complete_pack(ref_run, runs_dir):
    assert ref_run["status"] == "AWAITING REVIEW"
    p, comp = pack(ref_run["run_id"], runs_dir)
    assert comp["status"] == "COMPLETE" and comp["completion_pct"] >= 95
    names = {f["file"] for f in json.loads((p / "manifest.json").read_text())["files"]}
    assert {"run.json", "alerts.json", "review.json", "report.html", "certificate.json"} <= names


def test_canary_certificate_is_valid(ref_run, test_run):
    assert ref_run["certificate"].split("/")[0] == ref_run["certificate"].split("/")[1]
    assert test_run["certificate"].split("/")[0] == test_run["certificate"].split("/")[1]


def test_test_run_finds_every_error_after_freezing(test_run):
    v = runner.verify(test_run["run_id"])
    assert v["errors_found"] == v["errors_total"] == 12


def test_reference_run_cannot_be_compared_with_the_register(ref_run):
    with pytest.raises(ValueError):
        runner.verify(ref_run["run_id"])


def test_replay_reproduces_the_run(ref_run):
    r = runner.replay(ref_run["run_id"])
    assert r["ok"] and r["identical_alert_ids"] and r["max_score_difference"] <= r["tolerance"]


def test_integrity_check_detects_a_changed_file(ref_run, runs_dir):
    p = evidence.latest_pack(runs_dir / ref_run["run_id"])
    assert evidence.verify_integrity(p)["ok"]
    f = p / "alerts.json"
    original = f.read_text()
    f.write_text(original.replace('"score": ', '"score": 1', 1))
    try:
        r = evidence.verify_integrity(p)
        assert not r["ok"] and "alerts.json" in r["changed"]
    finally:
        f.write_text(original)


def test_previous_pack_versions_are_kept(ref_run, runs_dir):
    runner.replay(ref_run["run_id"])
    versions = sorted((runs_dir / ref_run["run_id"] / "evidence").glob("v*"))
    assert len(versions) >= 2


def test_runs_are_listed(ref_run, test_run):
    ids = {r["run_id"] for r in runner.list_runs()}
    assert {ref_run["run_id"], test_run["run_id"]} <= ids


# ---------------- missing evidence (AN08)
def test_missing_alert_field_marks_the_pack_incomplete(ref_run, runs_dir):
    run_dir, record, alerts, _ = runner._load_run(ref_run["run_id"])
    from aegis.config import load_config
    alerts[0]["observations"] = []
    comp = evidence.completeness(record, alerts, {}, True, load_config())
    assert comp["status"] == "INCOMPLETE" and comp["an08_evidence_gap"]
    assert any(m.endswith(alerts[0]["alert_id"]) for m in comp["missing"])


def test_missing_software_versions_reject_the_pack_whatever_the_percentage(ref_run):
    run_dir, record, alerts, _ = runner._load_run(ref_run["run_id"])
    from aegis.config import load_config
    record["software"]["libraries"] = {}
    comp = evidence.completeness(record, alerts, {}, True, load_config())
    assert comp["status"] == "REJECTED" and comp["completion_pct"] >= 95
    assert comp["escalation"].startswith("level 2")


# ---------------- review (RV-01, scope, roles)
def test_incomplete_decision_is_refused(ref_run):
    with pytest.raises(DecisionRefused, match="RV-01"):
        runner.decide(ref_run["run_id"], ["AN03-RATIO_ES-2020Q2"], "Expected movement", {}, "REV-01")


def test_reviewer_cannot_decide_outside_scope(ref_run):
    with pytest.raises(DecisionRefused, match="scope"):
        runner.decide(ref_run["run_id"], ["AN03-CREDIT_GB-2025Q1"], "Expected movement", {"explanation": "x"}, "REV-01")


def test_only_a_business_reviewer_decides(ref_run):
    with pytest.raises(DecisionRefused, match="business reviewer"):
        runner.decide(ref_run["run_id"], ["AN03-RATIO_ES-2020Q2"], "Expected movement", {"explanation": "x"}, "CO-01")


def test_decision_creates_a_new_complete_pack(ref_run, runs_dir):
    out = runner.decide(ref_run["run_id"], ["AN03-RATIO_ES-2020Q2"], "Expected movement",
                        {"explanation": "GDP fell in the 2020 shock while credit stayed stable."}, "REV-01")
    assert out["evidence_status"] == "COMPLETE"
    review = json.loads((evidence.latest_pack(runs_dir / ref_run["run_id"]) / "review.json").read_text())
    d = next(r for r in review if r["alert_id"] == "AN03-RATIO_ES-2020Q2")
    assert d["status"] == "Expected movement" and d["reviewer_id"] == "REV-01" and d["decided_at"]
