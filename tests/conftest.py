from datetime import date
from pathlib import Path

import pytest

from aegis.config import ROOT, load_config, load_datasets_manifest, load_sources
from aegis.periods import q_range
from aegis.stages.load import stage_load


@pytest.fixture(scope="session")
def cfg():
    return load_config()


def expected_rows(cfg) -> int:
    s = cfg.profile["scope"]
    return len(s["countries"]) * len(cfg.profile["source"]["datasets"]) * len(q_range(s["first_period"], s["last_period"]))


def load_kind(cfg, kind: str, path: Path | None = None, run_date: date | None = None):
    m = load_datasets_manifest()[kind]
    downloaded = date.fromisoformat(load_sources()[0]["downloaded_at"][:10])
    return stage_load(path or ROOT / m["file"], m["sha256"], expected_rows(cfg), downloaded,
                      run_date or downloaded, cfg)


@pytest.fixture(scope="session")
def ref_load(cfg):
    return load_kind(cfg, "reference")


@pytest.fixture(scope="session")
def test_load(cfg):
    return load_kind(cfg, "test")
