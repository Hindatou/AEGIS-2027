"""Prepare the AEGIS datasets following the brief, section 3.2, steps 1 to 3.

Step 1  record the unchanged BIS downloads (URL, download date, file name, SHA-256)
Step 2  build the reference dataset: selected series, original values kept as text
Step 3  build the test copy with deliberate errors and the separate error register

Usage:
    python scripts/prepare_data.py --downloaded-at "2026-12-14 16:07 Europe/Paris"

The raw files in data/raw/ are never modified. Outputs are written once: an existing
reference, test or register file is not overwritten unless --force is given.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "config" / "profile_bis_credit.yaml"
DESIGN = ROOT / "scripts" / "test_design.yaml"
SOURCES = ROOT / "data" / "sources.json"
SELECTION = ROOT / "data" / "reference" / "selection.json"
COLUMNS = ["series_id", "dataset", "bis_series_key", "country", "country_name", "measure", "unit", "period", "value"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def quarter_index(period: str) -> int:
    year, q = period.split("-Q")
    return int(year) * 4 + int(q) - 1


def quarter_name(index: int) -> str:
    return f"{index // 4}-Q{index % 4 + 1}"


# ---------------------------------------------------------------- step 1
def record_sources(profile: dict, downloaded_at: str) -> list[dict]:
    records = []
    for measure, ds in profile["source"]["datasets"].items():
        path = ROOT / ds["file"]
        if not path.exists():
            sys.exit(f"Missing source file {path}: download it unchanged from {ds['url']}")
        records.append({
            "measure": measure,
            "bis_dataset": ds["bis_dataset"],
            "title": ds["title"],
            "source_url": ds["url"],
            "downloaded_at": downloaded_at,
            "file_name": path.name,
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    SOURCES.write_text(json.dumps({"sources": records}, indent=2), encoding="utf-8")
    return records


# ---------------------------------------------------------------- step 2
def read_bis_flat(path: Path) -> pd.DataFrame:
    """Read a BIS 'flat' CSV inside its zip. Headers are 'CODE:Label', values 'code: label'."""
    with zipfile.ZipFile(path) as z:
        name = z.namelist()[0]
        with z.open(name) as f:
            df = pd.read_csv(f, dtype=str, keep_default_na=False)
    df.columns = [c.split(":")[0] for c in df.columns]
    return df


def code(value: str) -> str:
    return value.split(":")[0].strip()


def label(value: str) -> str:
    return value.split(":", 1)[1].strip() if ":" in value else value


def build_reference(profile: dict) -> pd.DataFrame:
    scope = profile["scope"]
    first, last = quarter_index(scope["first_period"]), quarter_index(scope["last_period"])
    rows, selection = [], []
    for measure, ds in profile["source"]["datasets"].items():
        df = read_bis_flat(ROOT / ds["file"])
        dims = list(ds["series_filter"].keys())
        for country in scope["countries"]:
            mask = pd.Series(True, index=df.index)
            for dim, wanted in ds["series_filter"].items():
                wanted = wanted.replace("{country}", country)
                mask &= df[dim].map(code) == wanted
            s = df[mask & (df["OBS_VALUE"] != "")].copy()
            s["q"] = s["TIME_PERIOD"].map(quarter_index)
            s = s[(s["q"] >= first) & (s["q"] <= last)].sort_values("q")
            if s.empty:
                sys.exit(f"No data for {measure} {country}: check the series filter")
            if s["q"].duplicated().any():
                sys.exit(f"Several BIS series match {measure} {country}: tighten the filter")
            n = len(s)
            if n < scope["min_quarters_per_series"]:
                sys.exit(f"{measure} {country}: {n} quarters, below the minimum")
            series_id = f"{measure.upper()}_{country}"
            key = ":".join(code(s.iloc[0][d]) for d in dims)
            unit = (f"{label(s.iloc[0]['UNIT_MEASURE'])} ({label(s.iloc[0]['UNIT_MULT'])})"
                    if measure == "credit" else "% of GDP")
            for _, r in s.iterrows():
                rows.append([series_id, ds["bis_dataset"], key, country, label(r["BORROWERS_CTY"]),
                             measure, unit, r["TIME_PERIOD"], r["OBS_VALUE"]])
            selection.append({
                "series_id": series_id, "bis_dataset": ds["bis_dataset"], "bis_series_key": key,
                "dimensions": {d: s.iloc[0][d] for d in dims},
                "title": s.iloc[0].get("TITLE_TS", ""), "country": country, "measure": measure, "unit": unit,
                "first_period": s.iloc[0]["TIME_PERIOD"], "last_period": s.iloc[-1]["TIME_PERIOD"],
                "observations": n, "missing_quarters_in_scope": (last - first + 1) - n,
            })
    ref = pd.DataFrame(rows, columns=COLUMNS)
    SELECTION.write_text(json.dumps({"profile": profile["profile_id"], "series": selection}, indent=2),
                         encoding="utf-8")
    return ref


# ---------------------------------------------------------------- step 3
def robust_sd(values: list[float]) -> float:
    s = pd.Series(values)
    return float((s - s.median()).abs().median() * 1.4826)


def inject(ref: pd.DataFrame, design: dict) -> tuple[pd.DataFrame, list[dict]]:
    test = ref.copy()
    register = []

    def locate(series_id: str, period: str) -> int:
        idx = test.index[(test.series_id == series_id) & (test.period == period)]
        if len(idx) != 1:
            sys.exit(f"Cannot locate {series_id} {period} in the reference data")
        return idx[0]

    def log(e: dict, period: str, original: str, modified: str, action: str, parameters: str) -> None:
        row = ref[(ref.series_id == e["series_id"]) & (ref.period == period)].iloc[0]
        register.append({
            "error_id": e["id"], "error_type": e["type"], "series_id": e["series_id"],
            "country": row.country, "country_name": row.country_name, "period": period,
            "original_value": original, "modified_value": modified, "action": action,
            "parameters": parameters, "expected_anomaly": e["expected"],
            "controls_tested": ", ".join(e["controls"]),
        })

    drops, dups = [], []
    for e in design["errors"]:
        a, sid, p = e["action"], e["series_id"], e["period"]
        i = locate(sid, p)
        orig = test.at[i, "value"]
        if a == "spike":
            series = ref[ref.series_id == sid].sort_values("period", key=lambda c: c.map(quarter_index))
            vals = series.value.astype(float).tolist()
            periods = series.period.tolist()
            k = periods.index(p)
            changes = [math.log(vals[j] / vals[j - 1]) for j in range(k - e["window"], k)]
            sd = robust_sd(changes)
            new = float(orig) * math.exp(e["k_robust_sd"] * sd)
            test.at[i, "value"] = f"{new:.3f}"
            log(e, p, orig, test.at[i, "value"], "modify",
                f"x exp({e['k_robust_sd']} x robust SD); robust SD = MAD x 1.4826 of quarterly log change, "
                f"{e['window']} quarters {periods[k - e['window']]} to {periods[k - 1]} = {sd:.6f}")
        elif a in ("level_shift", "repeat_previous"):
            start = quarter_index(p)
            prev_value = test.at[locate(sid, quarter_name(start - 1)), "value"]
            for q in range(start, start + e["quarters"]):
                j = locate(sid, quarter_name(q))
                o = test.at[j, "value"]
                if a == "level_shift":
                    test.at[j, "value"] = f"{float(o) * (1 + e['pct'] / 100):.3f}"
                    params = f"+{e['pct']} %, upward, {e['quarters']} consecutive quarters"
                else:
                    test.at[j, "value"] = prev_value
                    params = f"copy of the {quarter_name(start - 1)} value into {e['quarters']} quarters"
                log(e, quarter_name(q), o, test.at[j, "value"], "modify", params)
        elif a == "delete_row":
            drops.append(i)
            log(e, p, orig, "", "delete row", "row removed; identifying fields: series_id, country, period")
        elif a == "empty_value":
            test.at[i, "value"] = ""
            log(e, p, orig, "", "modify", "row kept, value emptied")
        elif a == "duplicate_row":
            dups.append(i)
            log(e, p, orig, orig, "duplicate row", "exact copy inserted after the original")
        elif a == "scale":
            test.at[i, "value"] = f"{float(orig) * (1 + e['pct'] / 100):.3f}"
            log(e, p, orig, test.at[i, "value"], "modify", f"{e['pct']:+} % on this value only; related series unchanged")
        elif a == "set_value":
            test.at[i, "value"] = str(e["value"])
            log(e, p, orig, test.at[i, "value"], "modify", f"replaced by {e['value']}; documented limits apply")
        else:
            sys.exit(f"Unknown action {a}")

    parts, last = [], 0
    for i in sorted(dups):                      # insert each duplicate right after its original
        pos = test.index.get_loc(i)
        parts += [test.iloc[last:pos + 1], test.iloc[[pos]]]
        last = pos + 1
    parts.append(test.iloc[last:])
    test = pd.concat(parts).drop(index=drops)
    return test.reset_index(drop=True), register


def write_once(path: Path, text: str, force: bool) -> str:
    if path.exists() and not force:
        sys.exit(f"{path} exists: outputs are never overwritten (use --force for a new test design)")
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--downloaded-at", required=True, help="date and time the BIS files were downloaded")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    profile = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    design = yaml.safe_load(DESIGN.read_text(encoding="utf-8"))

    sources = record_sources(profile, args.downloaded_at)
    ref = build_reference(profile)
    test, register = inject(ref, design)

    out = {}
    for name, df in (("reference", ref), ("test", test)):
        buf = io.StringIO()
        df.to_csv(buf, index=False, lineterminator="\n")
        out[name] = write_once(ROOT / design[f"{name}_file"], buf.getvalue(), args.force)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(register[0].keys()), lineterminator="\n")
    w.writeheader()
    w.writerows(register)
    out["register"] = write_once(ROOT / design["register_file"], buf.getvalue(), args.force)

    manifest = {
        "design_id": design["design_id"], "profile": profile["profile_id"],
        "sources": [{k: s[k] for k in ("file_name", "sha256")} for s in sources],
        "reference": {"file": design["reference_file"], "rows": len(ref), "sha256": out["reference"]},
        "test": {"file": design["test_file"], "rows": len(test), "sha256": out["test"]},
        "register": {"file": design["register_file"], "errors": len(design["errors"]),
                     "lines": len(register), "sha256": out["register"]},
    }
    (ROOT / "data" / "datasets.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
