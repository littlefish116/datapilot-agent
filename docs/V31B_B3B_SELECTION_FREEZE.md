# DataPilot V3.1B/B3B — Freeze validation model selection before July evaluation

## Baseline and why this phase exists

B3A on the **same** 68,318 training rows / 6,726 May validation rows, with 427 May validation late-order examples:

| Metric | LR | HGB |
|---|---:|---:|
| AP | 0.081914 | 0.092691 |
| ROC-AUC | 0.588327 | 0.551053 |
| Top 10% precision | 0.080238 | 0.133730 |
| Top 10% recall | 0.126464 | 0.210773 |
| Brier score | 0.059754 | 0.060266 |

Paired fixed-model row-bootstrap B3A HGB−LR difference: AP +0.010777 (95% CI includes 0); ROC-AUC −0.037274 (95% CI excludes 0). Thus **no universal winner**. Target application here is an *exploratory* capacity-constrained review queue, reviewing no more than 10% of eventual-delivery orders. **This objective is chosen after seeing validation results**; it is not preregistered and should not be presented as an independent confirmatory hypothesis.

B3B picks the candidate with the greatest **number of late orders captured within Top 10%** of the May labeled validation cohort. If tied, AP then AUC breaks the tie. Candidate ROC-AUC must exceed 0.5. Both candidates use exactly the same sample size, so Top 10% precision and recall give the same ordering. The selected candidate remains **experimental only**.

## What the new script does

`python -m scripts.v31b_freeze_selection`:

1. Checks the B3A validation JSON and the saved candidate manifest are consistent with `B2_V1`, the same five checkout-time features, the same training/validation counts and SHA-256 of current two CSVs. Refuses synthetic reports.
2. Loads only **locally trusted** saved LR/HGB model files. `joblib.load` is unsafe for arbitrary/untrusted files; never pass an artifact downloaded from an unknown source.
3. Recomputes **May validation** AP, AUC, Brier, Top 5% and Top 10% from those saved models; fails if results disagree with B3A JSON. Does not compute July test metrics.
4. Estimates **paired Top 10% precision and recall difference CIs** through resampling May validation rows, conditional on the trained models. Does not capture fitting variability, timeline drift or delivery-status selection uncertainty.
5. Saves a **non-overwriting JSON lock** with the candidate selected, explicit exploratory rule, evaluation population, input/report/candidate SHA-256 hashes and limitations. No legacy V3.0.0 files are altered.

## Commands (Windows PowerShell, project root)

B3A by default did not save models. Save its exact candidates once in distinct filenames. This retrains both on the same frozen train cohort and creates a *different* report rather than overwriting the existing report:

```powershell
python -m scripts.v31b_compare_models `
  --data-dir reports/sql --bootstrap 400 `
  --out reports/v31b/b3a_validation_saved.json --save-candidates
```

If `models/delivery_risk_v31b_b3a_{lr,hgb}.joblib` and manifest already exist, **do not overwrite or rename** them without checking provenance; the B3A command deliberately fails.

Extract patch into project root then run:

```powershell
python -m pytest tests/test_v31b_freeze_selection.py -q
python -m scripts.v31b_freeze_selection `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --candidate-dir models --bootstrap 800 `
  --out reports/v31b/b3b_frozen_selection.json
python -m pytest tests -q
```

The script will choose HGB if the saved candidates reproduce the user's reported validation results. Record the Top 10% paired CI: if it overlaps 0, do not say HGB has proven higher Top 10% precision in the population. Even if above 0, the interval is conditional on this fixed validation cohort and fixed model fits.

## Do not deploy or test yet

B3B only locks a selection decision; B3C may separately evaluate July outcomes **once** against this lock. Prior versions of this project have already inspected July outcomes, so July is **not a genuinely untouched blind holdout**. Label it as a *historical time-forward evaluation* with this limitation, not an independent blind test.

The source features and label exports contain only **eventually delivered orders**. Non-delivered/cancelled orders are outside the population, and `pending` as-of orders are not to be treated as negatives.

The versioned experimental models are not V3.0.0 deployed artifacts. `models/metadata.json` and `models/delivery_risk_hgb_v1.joblib` must remain unchanged.

Only `scripts/v31b_freeze_selection.py`, `tests/test_v31b_freeze_selection.py`, and `docs/V31B_B3B_SELECTION_FREEZE.md` are new tracked source files. Store report JSON in ignored `reports/v31b`; `.joblib` candidates remain ignored by `.gitignore`, but `models/delivery_risk_v31b_b3a_manifest.json` is not ignored automatically — explicitly keep it out of commits unless intentionally desired.
