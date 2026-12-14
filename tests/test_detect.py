"""Stage 3 detection on the test copy, compared with the register only after detection."""
import pytest

from aegis.stages.detect import stage_detect
from aegis.stages.quality import stage_quality
from aegis.verify import compare, read_register


@pytest.fixture(scope="module")
def test_alerts(test_load, cfg):
    q = stage_quality(test_load.rows, cfg)
    d = stage_detect(q.clean, q.meta, cfg)
    return q.alerts + d.alerts          # saved before the register is read


@pytest.fixture(scope="module")
def ref_alerts(ref_load, cfg):
    q = stage_quality(ref_load.rows, cfg)
    return q.alerts + stage_detect(q.clean, q.meta, cfg).alerts


@pytest.fixture(scope="module")
def verification(test_alerts):
    return compare(test_alerts, read_register())


def test_every_deliberate_error_is_found(verification):
    missed = [e["error_id"] for e in verification["errors"] if not e["found"]]
    assert missed == [], f"missed: {missed}"


def test_each_error_is_raised_by_its_expected_control(verification):
    wrong = [e["error_id"] for e in verification["errors"] if not e["expected_control_raised"]]
    assert wrong == [], f"not raised by the expected control: {wrong}"


def test_detection_uses_at_least_three_methods_including_rules(test_alerts):
    controls = {a["control_id"] for a in test_alerts}
    assert {"DT-01", "DT-04", "DT-05"} <= controls          # univariate, comparison group, change over time
    assert {"DT-02", "DT-03"} & controls                    # predefined rules


def test_every_alert_has_reason_code_and_observations(test_alerts, ref_alerts):
    for a in test_alerts + ref_alerts:
        assert a["reason_code"] and a["observations"], a["alert_id"]
        assert a["score"] is not None and a["threshold"] is not None, a["alert_id"]


def test_alert_ids_are_unique(test_alerts, ref_alerts):
    for alerts in (test_alerts, ref_alerts):
        ids = [a["alert_id"] for a in alerts]
        assert len(ids) == len(set(ids))


def test_reference_has_no_rule_failure(ref_alerts):
    # unmodified data: no missing period, duplicate, invalid value, stale series or credit/ratio break
    assert not [a for a in ref_alerts if a["control_id"] in {"DQ-01", "DQ-02", "DQ-03", "DT-02", "DT-03"}]


def test_detection_is_deterministic(test_load, cfg, test_alerts):
    q = stage_quality(test_load.rows, cfg)
    again = q.alerts + stage_detect(q.clean, q.meta, cfg).alerts
    assert [(a["alert_id"], a["score"]) for a in again] == [(a["alert_id"], a["score"]) for a in test_alerts]
