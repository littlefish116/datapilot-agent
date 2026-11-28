# DataPilot V3.1B/B3C — Frozen-candidate July time-forward evaluation

## Status and intent

B3A trained Logistic Regression (LR) and HistGradientBoosting (HGB) on the **same** B2 train cohort (68,318 labeled orders) and scored the **same** May validation cohort (6,726 orders, 427 late). B3B froze **HGB** for an **exploratory Top 10% review-capacity objective**, based only on May validation, with 800 paired bootstrap replicates. Its local lock is `reports/v31b/b3b_frozen_selection.json`. The lock explicitly says `july_test_scored = false`.

B3C is a **single, read-only historical time-forward evaluation**, not a new modeling or model selection stage. It loads that existing lock and the original locally saved LR/HGB candidates, verifies checksums and the frozen decision, and evaluates the fixed candidates **only** on July orders with labels available before **2018-09-01**. LR is a contextual reference; HGB remains the selected model even if July favors LR. The original deployed V3.0.0 model is untouched.

**The July period was inspected in earlier versions of this project. It is NOT a never-seen blind holdout.** Accordingly, claims of fully independent test confirmation or prospective production validity are prohibited.

## Exact population and temporal protocol

`B2_V1`:

- Train: purchases earlier than 2018-05-01, final delivery observed before 2018-05-01.
- Validation: May purchases, delivery observed before 2018-07-01; used for the already frozen model decision.
- Gap: June purchases not used in training or validation model selection.
- July test: purchases `2018-07-01 <= purchase_at < 2018-08-01`; final delivery observed **strictly before** `2018-09-01` to be scored. Later outcomes are *pending*, not labeled negative.

These are **retrospective snapshot eligibility proxies** on the existing **eventually delivered** Olist feature CSVs, not authentic historical snapshots of *all* checkout orders. Neither never-delivered nor cancelled orders are included. Approximate expected July count from earlier local B2 run: **6,156 July purchases; 6,138 labels known before Sep 1; 18 pending**, with the actual new run authoritative.

## Safety and integrity checks

Before any July scoring, the script:

1. Requires B3B lock version and `frozen_validation_decision_test_not_scored` phase.
2. Checks unaltered objective, protocol, features, source cohort, model selected by the frozen validation metrics, and earlier B3A/manifest details.
3. Verifies SHA-256 of the frozen validation report, candidate manifest, both locally trusted candidate model files, and the two current CSVs.
4. Rejects altered artifacts before `joblib.load`. A checksum is only a consistency check against the **locally trusted** lock, not a cryptographic signature establishing provenance; never load unknown `.joblib` files.
5. Scores only the `B2_V1.test.labeled` projection, which includes no delivered/estimated timestamps or pending eventual targets. It does not refit or update models, thresholds, protocol or selection.
6. Writes aggregate JSON with `open('x')` to refuse report overwrites. No raw order IDs appear in reports.

The script can be run again using another `--out`, but this does **not** create an independent additional holdout; do not tune after looking at results.

## Metrics and interpretation

One fixed July scoring pass produces, for the selected HGB and the original LR reference:

- Random-ranking AP baseline (= July observed positive rate), AP, AP lift, ROC-AUC and Brier score;
- Precision/recall and captured positives for **Top 5%** and **Top 10%** scored orders (Top 10% is the already chosen exploratory objective);
- Paired row-bootstrap 95% intervals for HGB-minus-LR AP, ROC-AUC, Top 10% precision and recall; intervals condition on these fitted models and do not include train-time or time-drift uncertainty;
- Difference between selected model's May validation and July test AP/AUC (not a paired causal comparison; cohorts differ).

Performance may deteriorate. If HGB underperforms in July, **report the negative result and preserve the frozen HGB selection**. No 'selection of whichever wins on test' is allowed. The Top 10% review-budget assumption is hypothetical and does not prove actual intervention ROI. The scores are not calibrated event probabilities.

## Windows PowerShell commands

From project root on `feat/v3.1b-model-diagnostics`, after B3B has been completed successfully:

```powershell
# Extract DataPilot_V31B_B3C_Forward_Evaluation_Patch.zip into project root.
python -m pytest tests/test_v31b_evaluate_forward.py -q

# Optional: explicitly view the model name already recorded in the frozen lock.
(Get-Content reports/v31b/b3b_frozen_selection.json -Raw -Encoding UTF8 | ConvertFrom-Json).selected_model

# Run the time-forward test once, using the existing unmodified lock and candidates.
python -m scripts.v31b_evaluate_forward `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --frozen-lock reports/v31b/b3b_frozen_selection.json `
  --candidate-dir models `
  --bootstrap 400 `
  --out reports/v31b/b3c_july_forward.json

python -m pytest tests -q
git status -sb
```

**Expected synthetic test:** `13 passed` for B3C tests. Existing suite reported `622 passed` and `48 subtests passed` before B3C; if unchanged, full suite should show around `635 passed, 48 subtests passed` (depends on local test collection). Heavy deprecation warning volume from `scripts/v31b_compare_models.py` synthetic fixture is currently nonfatal and can be cleaned up *after* preserving B3C results.

If the real CLI stops, do **not** delete/overwrite lock or models to make it pass; inspect the mismatch. Input path and fingerprint mismatch are intentional blockers.

## Source control instructions

New B3C tracked source files only:

- `scripts/v31b_evaluate_forward.py`
- `tests/test_v31b_evaluate_forward.py`
- `docs/V31B_B3C_FORWARD_EVALUATION.md`

Do not `git add .`, and never commit `.joblib`, raw CSV, backup files, `.env` or reports by accident. Commit the prior B3A/B3B code first if still uncommitted; the B3B JSON lock and model binaries remain protected local artifacts. `models/delivery_risk_v31b_b3a_manifest.json` is untracked and need not be committed automatically.
