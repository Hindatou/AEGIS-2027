"""Stages 1 and 2 on the reference data, the deliberate errors and failure cases."""
from datetime import timedelta

import pytest

from aegis.config import ROOT
from aegis.stages.quality import stage_quality
from conftest import load_kind


def result(checks, cid):
    return next(c["result"] for c in checks if c["id"] == cid)


# ---------------- reference data: clean
def test_reference_loads_and_passes_every_check(ref_load, cfg):
    assert ref_load.status == "OK"
    assert all(c["result"] == "PASS" for c in ref_load.checks)
    q = stage_quality(ref_load.rows, cfg)
    assert all(r["result"] == "PASS" for r in q.results)
    assert q.alerts == []
    assert q.bridge["balanced"] and q.bridge["rows_passed"] == 1056


# ---------------- test data: each deliberate error caught by its expected control
@pytest.fixture(scope="module")
def test_quality(test_load, cfg):
    assert test_load.status == "OK"
    return stage_quality(test_load.rows, cfg)


def ids(q, control):
    return {a["alert_id"] for a in q.alerts if a["control_id"] == control}


def test_missing_row_E06(test_quality):
    assert "AN01-CREDIT_ES-2015Q4" in ids(test_quality, "DQ-01")


def test_missing_value_E07_is_distinguished_from_absent_quarter(test_quality):
    a = next(a for a in test_quality.alerts if a["alert_id"] == "AN01-RATIO_GB-2018Q2")
    assert a["factors"]["kind"] == "missing value in an existing row"
    b = next(a for a in test_quality.alerts if a["alert_id"] == "AN01-CREDIT_ES-2015Q4")
    assert b["factors"]["kind"] == "quarter absent from the file"


def test_missing_latest_period_E08_is_high_and_late(test_quality):
    a = next(a for a in test_quality.alerts if a["alert_id"] == "AN01-RATIO_US-2026Q2")
    assert a["severity"] == "High"
    dq04 = next(r for r in test_quality.results if r["id"] == "DQ-04")
    assert dq04["lagging_series"] == ["RATIO_US"]


def test_duplicate_E09(test_quality):
    assert ids(test_quality, "DQ-02") == {"AN02-RATIO_FR-2012Q4"}


def test_out_of_limits_E11(test_quality):
    assert ids(test_quality, "DQ-03") == {"VAL-RATIO_ES-2011Q3"}


def test_reconciliation_balances_on_test_data(test_quality):
    b = test_quality.bridge
    assert b["balanced"]
    assert b["rows_received"] == 1055
    assert (b["duplicates_excluded"], b["empty_values_excluded"], b["out_of_limits_excluded"]) == (1, 1, 1)


# ---------------- failure handling: the run stops
def test_changed_file_stops_the_run(cfg, tmp_path):
    src = (ROOT / "data/reference/aegis_reference_dataset.csv").read_text()
    changed = tmp_path / "changed.csv"
    changed.write_text(src.replace("3375.382", "3375.383", 1))
    r = load_kind(cfg, "reference", path=changed)
    assert result(r.checks, "LD-03") == "FAIL" and r.status == "STOPPED"


def test_missing_column_stops_the_run(cfg, tmp_path):
    lines = (ROOT / "data/reference/aegis_reference_dataset.csv").read_text().splitlines()
    cut = tmp_path / "cut.csv"
    cut.write_text("\n".join(",".join(l.split(",")[:-1]) for l in lines))
    r = load_kind(cfg, "reference", path=cut)
    assert result(r.checks, "LD-01") == "FAIL" and r.status == "STOPPED"


def test_old_data_stops_the_run(cfg):
    from datetime import date
    r = load_kind(cfg, "reference", run_date=date(2026, 12, 14) + timedelta(days=200))
    assert result(r.checks, "LD-05") == "FAIL" and r.status == "STOPPED"


def test_engine_refuses_to_read_the_error_register(cfg):
    with pytest.raises(PermissionError):
        load_kind(cfg, "reference", path=ROOT / "data/register/aegis_error_register.csv")
