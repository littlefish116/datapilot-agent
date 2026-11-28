# DataPilot V3.1B — B4A: Frozen-score reliability audit

## Purpose

B3C completed one historical time-forward comparison on July 2018, with HGB selected on May validation and frozen beforehand. B4A is the **last descriptive diagnostic** before release review, not a model-development round.

**No retraining, Platt/isotonic calibration, resampling, selection, threshold search, or API requests.** B4A reads frozen LR/HGB model candidates and re-evaluates their fixed scores on the already-used May and July snapshot-label cohorts. `delivery_risk_hgb_v1.joblib` and `models/metadata.json` are not changed.

The new script verifies B3B input hashes and matches **B3A and B3C recorded AP, AUC, Brier and Top-K counts** before producing a new report. It rejects inconsistent upstream reports and any request to overwrite an existing B4A report.

## Metrics and interpretation

For each model, for May validation and July forward evaluation:

- **Mean predicted score vs. observed rate** — checks systematic over-/underprediction at the aggregate level.
- **10 equal-count score bins** — each bin gives count, positives, mean score, observed rate, and absolute calibration gap. Bin membership is deterministic; tied scores can occur across bins.
- **ECE (expected calibration error)** — sample-weighted absolute gaps, descriptive and sensitive to bins. ECE is **not a proof of calibrated probabilities** and must not be used to choose a different model after seeing July outcomes.
- **Brier score and Brier skill against a fixed training-prevalence constant** — the constant is calculated from labels observable by `2018-05-01`; July labels are *not* used to choose the baseline probability. A negative skill means the fixed model scores worse than this simple constant on that cohort.
- **Temporal score summary** — May-to-July changes in mean score, score p90, observed rate and Brier. Changes are observational, not causal evidence of covariate or concept drift.

The test-period outcomes were inspected earlier in this project. July remains a *post-freeze historical time-forward result, not an untouched blind holdout*. All metrics pertain only to orders ultimately delivered, and sample availability is approximated from retrospective files.

## Installation and execution

Extract the zip into project root while on `feat/v3.1b-model-diagnostics`.

```powershell
python -m pytest tests/test_v31b_reliability_audit.py -q
python -m scripts.v31b_reliability_audit `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --frozen-lock reports/v31b/b3b_frozen_selection.json `
  --forward-report reports/v31b/b3c_july_forward.json `
  --candidate-dir models `
  --bins 10 `
  --out reports/v31b/b4a_reliability_audit.json
python -m pytest tests -q
```

For review, read aggregate fields under `cohorts.may_validation.models.HGB`, `cohorts.july_forward.models.HGB` and `score_shift.HGB`. Do not alter the previous frozen reports or model artifacts. If the audit fails with an integrity mismatch, investigate which input changed; do not simply regenerate/overwrite B3B/B3C to make it pass.

## Release gate

B4A has no automatic performance pass/fail threshold. Passing tests means the diagnostic implementation and file-consistency checks pass; it **does not certify** model utility or probability calibration. Keep V3.0.0 inference unchanged. A separate future protocol with new dates/data would be required before trying calibration training, threshold optimization or deployment.
