"""Stage 1 – Load the data (controls LD-01 to LD-05).

Input:  a saved dataset file, its recorded SHA-256, the profile, the run date
Output: source reference, file name and hash, loading time, structure-check results, the rows
Failure handling (brief App. C.1): any failed LD control stops the run; LD-04 is a warning only.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import Config, guard_not_register, sha256_bytes
from ..periods import PATTERN


@dataclass
class LoadResult:
    file_name: str
    sha256: str
    expected_sha256: str
    loaded_at: str
    row_count: int
    checks: list[dict]
    status: str                      # OK or STOPPED
    rows: pd.DataFrame = field(repr=False)


def _check(cid: str, name: str, result: str, detail: str, **values) -> dict:
    return {"id": cid, "name": name, "result": result, "detail": detail, **values}


def stage_load(path: Path, expected_sha256: str, expected_rows: int, downloaded_on: date,
               run_date: date, cfg: Config) -> LoadResult:
    guard_not_register(path)
    p = cfg.profile["load"]
    raw = Path(path).read_bytes()
    digest = sha256_bytes(raw)
    df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    checks = []

    missing = [c for c in p["required_columns"] if c not in df.columns]
    checks.append(_check("LD-01", "Schema", "FAIL" if missing else "PASS",
                         f"missing: {', '.join(missing)}" if missing else f"{len(df.columns)} columns present",
                         missing_columns=missing))

    if not missing:
        bad_period = int((~df["period"].str.match(PATTERN)).sum())
        values = df["value"]
        bad_value = int((values != "").sum() - pd.to_numeric(values[values != ""], errors="coerce").notna().sum())
    else:
        bad_period = bad_value = None
    checks.append(_check("LD-02", "Types and formats",
                         "FAIL" if (bad_period or bad_value or missing) else "PASS",
                         "not checked: schema failed" if missing else
                         f"{bad_period} invalid period(s), {bad_value} non-numeric value(s)",
                         invalid_periods=bad_period, invalid_values=bad_value))

    same = digest == expected_sha256
    checks.append(_check("LD-03", "Source integrity", "PASS" if same else "FAIL",
                         f"SHA-256 {digest[:12]}… {'=' if same else '≠'} recorded {expected_sha256[:12]}…",
                         computed=digest, recorded=expected_sha256))

    dev = abs(len(df) - expected_rows) / expected_rows * 100
    checks.append(_check("LD-04", "Row count", "PASS" if dev <= p["row_tolerance_pct"] else "WARN",
                         f"{len(df)} rows vs {expected_rows} expected (±{p['row_tolerance_pct']} %)",
                         rows=len(df), expected=expected_rows, deviation_pct=round(dev, 3)))

    age = (run_date - downloaded_on).days
    checks.append(_check("LD-05", "Data age", "PASS" if age <= p["max_data_age_days"] else "FAIL",
                         f"{age} day(s) old, maximum {p['max_data_age_days']}",
                         age_days=age, max_days=p["max_data_age_days"]))

    stop = any(c["result"] == "FAIL" for c in checks)
    return LoadResult(file_name=Path(path).name, sha256=digest, expected_sha256=expected_sha256,
                      loaded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      row_count=len(df), checks=checks, status="STOPPED" if stop else "OK", rows=df)
