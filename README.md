# AEGIS-2027

**Anomaly Explanation, Governance, Integrity & Surveillance** – MVP built during the
MBA ESG × SG GSC datathon (December 2026), team 5.

AEGIS loads a saved public BIS dataset, checks its quality, detects unusual observations,
explains each alert, records the human reviewer's decision and produces an evidence pack
that lets an auditor replay the run. An alert is a potential issue, not a confirmed error.

What it adds:
- **Likely-cause triage** (TR-01): for each event, AEGIS suggests *probable data error*,
  *probable economic movement* or *indeterminate*, with the signals behind it. The reviewer decides.
- **Effectiveness certificate** (CN-01): every run tests itself on canary errors and records
  in its evidence whether each one was caught.
- **Access by role**: each role sees and changes only what its job needs.

## Status

Work in progress. This first commit sets the project structure and the governance configuration.

| Part | Status |
|---|---|
| Governance configuration (`config/`) | draft, to approve before assessed runs |
| Data preparation (`scripts/prepare_data.py`) | done: 16 series, 1,056 reference rows, 12 deliberate errors |
| Engine, 6 stages (`aegis/`) | all 6 stages done: load, data quality, detection DT-01..05, explanation + triage, review RV-01, evidence EV-01..04 + CN-01 certificate |
| Interface (`app/`) | done: runs, event desk, event review, evidence, governance, reviewer-time test |
| Tests (`tests/`) | 45 passing: reference data, deliberate errors, missing evidence, failure handling, review rules, replay, integrity, governed changes |

## Project structure

```
config/                 governed settings (YAML), never in code
  profile_bis_credit.yaml   use-case profile: scope, thresholds, triage, canaries
  control_catalogue.yaml    controls with all brief Appendix C.2 fields
  access_policy.yaml        who sees, proposes or decides what
  evidence_checklist.yaml   Appendix B checklist, frozen before assessed runs
  retention_policy.yaml     evidence retention, set by policy
data/
  raw/                  BIS downloads, unchanged (+ sources.json: URL, date, SHA-256)
  reference/            selected series, original values
  test/                 copy with deliberate errors
  register/             error register – never read by the engine
aegis/                  engine: stages/ (load, quality, detect, explain, review, evidence), detectors/
app/                    Streamlit interface
scripts/                data preparation, command-line runs
runs/                   one folder per run, never overwritten
tests/                  automated tests
docs/                   governance decisions, documentation
```

## Data

Public BIS data only (brief, cover page). Download both files from the BIS bulk download page
and save them unchanged in `data/raw/`:

- https://data.bis.org/static/bulk/WS_TC_csv_flat.zip – credit to the non-financial sector
- https://data.bis.org/static/bulk/WS_CREDIT_GAP_csv_flat.zip – credit-to-GDP gaps

Then build the datasets (brief §3.2, steps 1 to 3):

```
python scripts/prepare_data.py --downloaded-at "2026-12-14 16:07 Europe/Paris"
```

This records URL, download date and SHA-256 of each source in `data/sources.json`, writes the
reference dataset and its series selection (`data/reference/`), the test copy (`data/test/`) and the
separate error register (`data/register/`), with their fingerprints in `data/datasets.json`.
The deliberate errors are defined in `scripts/test_design.yaml`. Existing outputs are never overwritten.

Current datasets: 8 countries (FR, DE, IT, ES, US, GB, JP, CA) × 2 series (credit to the private
non-financial sector, credit-to-GDP ratio) × 66 quarters (2010-Q1 to 2026-Q2) = 1,056 observations;
12 deliberate errors (18 register lines) in the test copy.

## Detection results (test copy, first measurement)

| Measure | Value |
|---|---|
| Deliberate errors found | 12 of 12 (100 %), each raised by its expected control |
| Alerts on the test copy | 59, of which 24 match an injected error (40.7 %) |
| Alerts on the unmodified reference data | 36: genuine movements (2012 Spain, 2020 pandemic shock…), to be explained, not assumed false positives |

| Events to review | test copy: 59 alerts → 27 events; reference: 36 alerts → 16 events |
| Likely-cause triage (advisory) | all 12 injected-error events → *probable data error*; reference: 0 data error, 7 economic movement, 9 indeterminate |

The 12 errors were designed by the team, one or more per anomaly type: 100 % shows that each
control works on its own type of error, not the detection rate on real data.

## Set-up and run

```
pip install -r requirements.txt
python -m pytest                                   # 40 automated tests

python scripts/aegis.py run --dataset test         # stages 1-4, canaries, frozen alerts, evidence pack v1
python scripts/aegis.py verify RUN_ID              # then only: compare the frozen alerts with the error register
python scripts/aegis.py run --dataset reference
python scripts/aegis.py replay RUN_ID              # EV-04: reproduce a saved run
python scripts/aegis.py integrity RUN_ID           # EV-03: check every evidence file against the manifest
python scripts/aegis.py list                       # saved runs
```

Interface:

```
streamlit run app/streamlit_app.py
```

Choose who you are in "You are acting as": each role sees and does only what the access policy
(`config/access_policy.yaml`) allows. A business reviewer sees only the countries in their scope; only the
production analyst starts runs; only the data specialist opens the error register (after the alerts are
frozen) and proposes parameter changes; only the control owner approves them, never the author; only the
internal auditor runs the integrity check and the replay. In production the role would come from SG identity
and access management.

| Screen | What it does |
|---|---|
| Runs | start a run, searchable list of saved runs, comparison of a test run with the error register |
| Event desk | events with ranked alerts, likely cause and filters (country, period, severity, method, review status, likely cause) |
| Event review | the three signals, the series with alerts and expected range, the alert summaries, the decision (Table 8, RV-01) |
| Evidence | pack status, AN08, canary certificate, manifest, EV-03 integrity, EV-04 replay, JSON and HTML downloads |
| Governance | governed parameters, change requests with automatic non-regression, access matrix, control catalogue |
| Reviewer-time test | brief §7.3: same alerts in a bare list and in AEGIS format, timed; medians and agreement |

Each run is saved in `runs/<run_id>/` and never overwritten: input copy, configuration snapshot, frozen
alerts, events, review decisions (append-only) and numbered evidence packs (`evidence/v1`, `v2`…). A review
decision or a replay creates a new pack version. Each pack holds JSON records, `report.html`,
`completeness.json` (checklist CL-1.0, item by item, alert by alert) and `manifest.json` (location, format,
SHA-256 and creation time of every file, plus the hash of the previous run's manifest).

## Documentation

- `docs/governance_decisions.md` – governance choices enforced by the application
