"""Governed parameter change: propose (data specialist) -> non-regression -> decide (control owner)."""
import shutil

import pytest
import yaml

from aegis import governance


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    profile = tmp_path / "profile_bis_credit.yaml"
    shutil.copy2(governance.PROFILE, profile)
    monkeypatch.setattr(governance, "LOG", tmp_path / "changes.jsonl")
    monkeypatch.setattr(governance, "PROFILE", profile)
    monkeypatch.setattr(governance, "CONFIG_DIR", tmp_path)
    return tmp_path


def test_only_the_data_specialist_proposes(sandbox):
    with pytest.raises(PermissionError):
        governance.propose("detection.unusual_change.threshold", 4.5, "REV-01", "too many alerts")


def test_safe_change_passes_non_regression_and_is_approved_as_a_new_version(sandbox):
    c = governance.propose("detection.unusual_change.threshold", 4.5, "MDS-01", "Threshold too sensitive")
    assert c["status"] == "awaiting decision"
    out = governance.decide(c["change_id"], "CO-01", True, "sprint review")
    assert out["status"] == "approved"
    new = yaml.safe_load((sandbox / "profile_bis_credit.yaml").read_text())
    assert new["detection"]["unusual_change"]["threshold"] == 4.5 and new["profile_version"] == "1.1.0"
    assert (sandbox / "history" / "profile_bis_credit_v1.0.0.yaml").exists()      # previous version archived


def test_threshold_that_silences_alerts_is_blocked(sandbox):
    c = governance.propose("detection.unusual_change.threshold", 12.0, "MDS-01", "silence alerts before closing")
    assert c["status"] == "blocked by non-regression" and c["non_regression"]["candidate"]["lost"]
    with pytest.raises(PermissionError, match="Non-regression"):
        governance.decide(c["change_id"], "CO-01", True)


def test_author_never_decides(sandbox):
    c = governance.propose("detection.peers.threshold", 4.0, "MDS-01", "peer alerts too frequent")
    with pytest.raises(PermissionError):
        governance.decide(c["change_id"], "MDS-01", True)


def test_out_of_range_value_is_refused(sandbox):
    with pytest.raises(ValueError):
        governance.propose("detection.unusual_change.threshold", 50, "MDS-01", "x")
