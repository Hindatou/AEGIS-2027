"""Load the governed configuration. Settings live in config/*.yaml, never in code."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REGISTER_DIR = DATA_DIR / "register"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


@dataclass(frozen=True)
class Config:
    profile: dict
    catalogue: dict
    checklist: dict
    access: dict
    retention: dict
    fingerprints: dict           # SHA-256 of each configuration file, recorded in every run

    @property
    def versions(self) -> dict:
        return {
            "profile": f"{self.profile['profile_id']} v{self.profile['profile_version']}",
            "catalogue": self.catalogue["catalogue_id"],
            "checklist": self.checklist["checklist_id"],
            "access_policy": self.access["policy_id"],
            "retention_policy": self.retention["policy_id"],
        }

    def control(self, control_id: str) -> dict:
        for c in self.catalogue["controls"]:
            if c["id"] == control_id:
                return c
        raise KeyError(control_id)


def load_config(config_dir: Path = CONFIG_DIR, profile_file: str = "profile_bis_credit.yaml") -> Config:
    files = {
        "profile": profile_file,
        "catalogue": "control_catalogue.yaml",
        "checklist": "evidence_checklist.yaml",
        "access": "access_policy.yaml",
        "retention": "retention_policy.yaml",
    }
    loaded, prints = {}, {}
    for key, name in files.items():
        raw = (Path(config_dir) / name).read_bytes()
        loaded[key] = yaml.safe_load(raw)
        prints[name] = sha256_bytes(raw)
    return Config(**loaded, fingerprints=prints)


def load_datasets_manifest() -> dict:
    """Fingerprints recorded when the datasets were prepared (scripts/prepare_data.py)."""
    return json.loads((DATA_DIR / "datasets.json").read_text(encoding="utf-8"))


def load_sources() -> list[dict]:
    return json.loads((DATA_DIR / "sources.json").read_text(encoding="utf-8"))["sources"]


def guard_not_register(path: Path) -> None:
    """Detection must never read the error register (brief §3.2 step 4)."""
    p = Path(path).resolve()
    if REGISTER_DIR.resolve() in p.parents or p == REGISTER_DIR.resolve():
        raise PermissionError("The engine may not read the error register")
