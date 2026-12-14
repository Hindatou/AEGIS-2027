# AEGIS – governance decisions (team 5)

This page records the governance choices the application enforces. It starts from the
Executive MBA framework (v17, prototype v1.8, report V1.0): their functions, order and traces
are our contract. Where their documents disagree or leave a point open, the decision below is ours.

| # | Decision | Value | Where it lives |
|---|---|---|---|
| D1 | Governance is enforced by the application, not only documented | Roles, blocking rules and versions are code paths | `aegis/` |
| D2 | Settings separate from code | Profile, catalogue, access, checklist, retention in YAML | `config/` |
| D3 | Countries and period | 8 countries (FR, DE, IT, ES, US, GB, JP, CA), 2010-Q1 → 2026-Q2, to confirm after download | `config/profile_bis_credit.yaml` |
| D4 | Detection methods (brief: ≥ 3, one rule-based) | Rules (DQ-01..03, DT-02, DT-03), robust z-score (DT-01), peers (DT-04), change-point PELT (DT-05) | `config/control_catalogue.yaml` |
| D5 | Control catalogue fields | All fields of brief Appendix C.2, added to the EMBA catalogue | `config/control_catalogue.yaml` |
| D6 | Access by role | Least privilege, scope by data domain, propose ≠ decide | `config/access_policy.yaml` |
| D7 | Versioning | Code, profile, catalogue, checklist and access policy each carry a version, recorded in every run | run evidence |
| D8 | Nothing overwritten | Runs saved under their ID; corrections create a new version | `runs/` |
| D9 | Evidence checklist frozen before assessed runs | CL-1.0, per-alert and per-review items, blockers | `config/evidence_checklist.yaml` |
| D10 | Replay tolerance | 1e-6 (EMBA documents gave 1e-6 and 0.005; scores are not rounded before comparison) | profile `replay` |
| D11 | Risk scale for change qualification | To decide with the team (EMBA deck: 1–5; prototype: 1–3) | open |
| D12 | Retention period | Assumption 10 years, set by policy; real value to be set by SG | `config/retention_policy.yaml` |
| D13 | Team innovations | TR-01 likely-cause triage (advisory only) and CN-01 effectiveness certificate | catalogue |

Principles kept from the EMBA framework: the application flags and records, people decide;
an alert is a potential issue, not a confirmed error; an incomplete evidence pack is never a successful run.
