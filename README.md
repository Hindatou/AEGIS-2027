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
| Data preparation (`scripts/prepare_data.py`) | to do |
| Engine, 6 stages (`aegis/`) | to do |
| Interface (`app/`) | to do |
| Tests (`tests/`) | to do |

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

Record the URL, download date and SHA-256 of each file in `data/sources.json`
(`shasum -a 256 <file>` on macOS, `certutil -hashfile <file> SHA256` on Windows).

## Set-up and run

To be completed with the engine (target: one command to install, one to run).

## Documentation

- `docs/governance_decisions.md` – governance choices enforced by the application
