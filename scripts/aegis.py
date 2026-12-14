"""AEGIS command line.

  python scripts/aegis.py run --dataset reference|test [--by PA-01]
  python scripts/aegis.py verify RUN_ID          compare a test run's frozen alerts with the error register
  python scripts/aegis.py replay RUN_ID          EV-04: reproduce a saved run
  python scripts/aegis.py integrity RUN_ID       EV-03: check every evidence file against the manifest
  python scripts/aegis.py list                   saved runs
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aegis import runner  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="AEGIS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--dataset", choices=["reference", "test"], required=True)
    r.add_argument("--by", default="PA-01")
    for name in ("verify", "replay", "integrity"):
        sub.add_parser(name).add_argument("run_id")
    sub.add_parser("list")
    a = ap.parse_args()
    if a.cmd == "run":
        out = runner.run(a.dataset, a.by)
    elif a.cmd == "verify":
        v = runner.verify(a.run_id)
        out = {k: v[k] for k in ("errors_found", "errors_total", "pct_errors_detected", "alerts_total",
                                 "alerts_matching", "pct_alerts_matching")}
        out["missed"] = [e["error_id"] for e in v["errors"] if not e["found"]]
    elif a.cmd == "replay":
        out = runner.replay(a.run_id)
    elif a.cmd == "integrity":
        out = runner.integrity(a.run_id)
    else:
        out = runner.list_runs()
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
