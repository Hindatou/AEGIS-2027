"""Stage 4: explanations (EX-01) and likely-cause triage (TR-01)."""
import pytest

from aegis.stages.detect import stage_detect
from aegis.stages.explain import stage_explain
from aegis.stages.quality import stage_quality
from aegis.triage import group_events, triage
from aegis.verify import compare, read_register


def run(load, cfg, keep=None):
    q = stage_quality(load.rows, cfg)
    clean = {k: v for k, v in q.clean.items() if keep is None or v and q.meta[k]["country"] in keep}
    alerts = stage_explain(q.alerts + stage_detect(clean, q.meta, cfg).alerts, q.meta, cfg)
    if keep is not None:
        alerts = [a for a in alerts if a["country"] in keep]
    return alerts, triage(group_events(alerts), clean, q.meta, cfg)


@pytest.fixture(scope="module")
def test_run(test_load, cfg):
    return run(test_load, cfg)


@pytest.fixture(scope="module")
def ref_run(ref_load, cfg):
    return run(ref_load, cfg)


def test_every_alert_is_explained_in_80_words_or_less(test_run, ref_run):
    for alerts, _ in (test_run, ref_run):
        for a in alerts:
            assert a["explanation_status"] == "complete", a["alert_id"]
            assert 0 < a["summary_words"] <= 80, a["alert_id"]


def test_explanations_reflect_the_detection_result(test_run):
    alerts, _ = test_run
    a = next(a for a in alerts if a["alert_id"] == "AN03-CREDIT_FR-2017Q3")
    assert str(a["score"]) in a["summary"] and str(a["threshold"]) in a["summary"]
    assert "No alert would be raised between" in a["summary"]          # counterfactual
    assert "proof of an error" in a["summary"]                          # never presented as a confirmed error


def test_every_alert_belongs_to_one_event(test_run):
    alerts, events = test_run
    ids = [i for e in events for i in e["alert_ids"]]
    assert sorted(ids) == sorted(a["alert_id"] for a in alerts)
    assert len(events) < len(alerts)                                    # grouping reduces the review load


def test_each_injected_error_is_triaged_as_probable_data_error(test_run):
    alerts, events = test_run
    v = compare(alerts, read_register())
    cause = {i: e["likely_cause"] for e in events for i in e["alert_ids"]}
    for err in v["errors"]:
        causes = {cause[i] for i in err["matching_alerts"]}
        assert "probable_data_error" in causes, (err["error_id"], causes)


def test_no_genuine_movement_is_triaged_as_data_error(ref_run):
    _, events = ref_run
    assert [e["event_id"] for e in events if e["likely_cause"] == "probable_data_error"] == []


def test_pandemic_shock_in_spain_is_a_probable_economic_movement(ref_run):
    _, events = ref_run
    e = next(e for e in events if e["event_id"] == "EV-ES-2020Q2")
    assert e["likely_cause"] == "probable_economic_movement"
    assert e["signals"]["A_common_shock"]["label"] == "common shock"


def test_signal_a_is_inconclusive_with_too_few_countries(ref_load, cfg):
    _, events = run(ref_load, cfg, keep={"FR", "ES"})
    assert events and all(e["signals"]["A_common_shock"]["label"] == "inconclusive" for e in events)


def test_triage_is_advisory_only(ref_run):
    _, events = ref_run
    assert all(e["advisory_only"] for e in events)
