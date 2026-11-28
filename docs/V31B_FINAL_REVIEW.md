# DataPilot V3.1B — B4B Final Review and Release Gate

**Status:** V3.1B experimental development branch pushed at baseline commit `bad9d6f` (2026-11-29); local acceptance: **654 pytest passed, 48 subtests passed**. This file describes the local execution evidence provided through B4A and the known limitations; it is **not** an independent audit of the original Olist raw data.

## 1. Scope and invariants

V3.1B audits an experimental checkout-time **late-delivery ranking model**, using five historical order features: purchase month, weekday, item count, item value and customer state. This is an **offline demonstration**, not a deployed delivery-risk service.

The legacy V3.0.0 model (`models/delivery_risk_hgb_v1.joblib`), its `models/metadata.json`, old SQL files, API and routing are **unchanged**. V3.1B candidate models reside in separately named, locally ignored `.joblib` artifacts. They should **not** replace the V3.0.0 model as a side effect of finishing this work.

## 2. Evidence chain

| Stage | Question | Local result / decision |
|---|---|---|
| B1 | Did old post-delivery filtering distort the May–June validation sample? | Yes. June eventually delivered orders had 71 positive cases, but only 7 remained in the old cutoff-filtered validation cohort; the other 64 had not delivered by the cutoff. |
| B2 | Can label availability be specified without treating future outcomes as known? | Protocol `B2_V1`: Train purchase `< 2018-05-01`, labels `< 2018-05-01`; May validation labels `< 2018-07-01`; June is a maturity gap; July test labels `< 2018-09-01`. All boundaries are left-inclusive/right-exclusive where applicable. |
| B2 actual data | What was the observed coverage? | Train: 68,318 / 71,118; May validation: 6,726 / 6,749; July test: 6,138 / 6,156. Remaining orders are *pending as of cutoff*, **not negatives**. |
| B3A | How do LR/HGB compare on identical rows? | May validation AP LR 0.081914 vs HGB 0.092691, AUC LR 0.588327 vs HGB 0.551053; HGB Top 10% captured 90/427 vs LR 54/427. |
| B3B | Was candidate selection frozen before the new July evaluation? | Yes. HGB selected for the exploratory objective `maximize_captured_late_orders_among_top_10pct_validation_orders`, with hash-locked model/data/report references. Top 10% HGB−LR precision difference 95% paired row-bootstrap CI [+0.02522, +0.08321]. |
| B3C | Did HGB retain an advantage in the historical July time-forward cohort? | HGB vs LR: July AUC 0.607283 vs 0.526341; AP 0.051975 vs 0.049537; Top 10% captured 37/190 vs 20/190 (both review 614/6138 orders). HGB−LR Top 10% precision CI [+0.00814, +0.04560]. |
| B4A | Can model scores safely be called probabilities? | **No.** May HGB mean score 0.03136 vs observed positive rate 0.06348 (substantial aggregate underprediction). July HGB mean 0.03275 vs observed 0.03095, but aggregate alignment and ECE do **not** establish probability calibration. |

**Uncertainty:** May paired AP HGB−LR 95% CI [-0.00024, +0.02205] and July paired AP CI [-0.02036, +0.01699] include zero. July AUC difference CI [+0.05170, +0.11121] excludes zero for the fixed fitted models and evaluation rows. These are conditional *row bootstrap* intervals, not model-retraining, temporal-shift or prospective-deployment uncertainty estimates. Top 10% was chosen after reviewing validation results; it is exploratory, not preregistered.

## 3. Reliability checks (B4A)

| Cohort / model | Mean score | Observed rate | ECE (10 equal-count bins) | Brier | Brier Skill vs frozen train prevalence |
|---|---:|---:|---:|---:|---:|
| May LR | 0.07062 | 0.06348 | 0.01952 | 0.059754 | -0.0037 |
| May HGB | 0.03136 | 0.06348 | 0.03212 | 0.060266 | -0.0123 |
| July LR | 0.06929 | 0.03095 | 0.03834 | 0.032440 | -0.0229 |
| July HGB | 0.03275 | 0.03095 | 0.00756 | 0.029923 | +0.0565 |

The Brier Skill reference uses the **train label prevalence** (~0.072411), fixed without seeing July labels, not an oracle July-prevalence constant. ECE changes with binning, sample mix and time, and is not a calibration certificate. No calibrator was fit, no threshold optimized on July, and model selection was not revised after July outcomes.

## 4. Interpretation and boundaries

1. **Target population:** Only **eventually delivered orders contained in the two historical CSV exports**, not all placed orders; canceled/never-delivered orders are absent. Retrospective sources cannot fully recreate what was visible on each historical day.
2. **Label availability:** The delivery date is never a model feature; it is used solely for label maturity. Pending labels are not assumed negative, and missing/invalid inputs must fail closed.
3. **Model usefulness:** HGB improves capacity-constrained retrospective ranking on this dataset; absolute July Top 10% precision is only 37/614 = ~6.03%. Production value requires intervention cost/benefit, prospective data, monitoring and a new untouched holdout.
4. **Test integrity:** July outcomes had already been inspected in earlier project work. B3C is a *historical time-forward comparison after a recorded freeze*, **not a genuinely untouched blind test**.
5. **No deployment:** Do not replace `models/delivery_risk_hgb_v1.joblib` or `models/metadata.json`, or modify V3.0.0 routes as part of this release. Do not call uncalibrated scores validated probabilities.

## 5. B4B change and verification

B4B changes only the **synthetic fixture's time arithmetic** in `scripts/v31b_compare_models.py`, replacing three `pd.Timedelta(days=...)` calls with Python `datetime.timedelta(days=int(...))`, plus adds `tests/test_v31b_b4b_release.py` and this document. The synthetic fixture contents were compared in a local isolation check and found identical before/after (520 rows, same columns and cell values). Model training, validation logic, metrics, existing reports and candidate model files are intentionally unchanged.

On Windows PowerShell in the project root:

```powershell
python -m pytest tests/test_v31b_b4b_release.py -q
python -m pytest tests -q
git diff -- scripts/v31b_compare_models.py
git status -sb
```

Expected after the B4B patch: **654 passed, 48 subtests passed**, if the prior 651-test baseline is otherwise unchanged. The synthetic pandas/NumPy timedelta warnings should no longer appear; up to ~17 LangSmith third-party deprecation warnings may remain, depending on environment. Do not globally suppress warnings to force a green result.

The previously generated B3A/B3B/B3C/B4A report files and candidate models should **not** be regenerated or overwritten after these cosmetic fixture changes. Confirm the hash-locked B3B selection and B3C records remain available and unchanged.

## 6. Git and artifact state (updated after B4B)

The V3.1B development branch was pushed to GitHub as `feat/v3.1b-model-diagnostics`, reaching commit `bad9d6f` after five V3.1B development commits. The user's post-push `git status -sb` showed the local branch tracking the remote at that commit, with only historical backups and a generated model manifest untracked. **This is not a merge into the default branch or a new V3.0.0 release.** A later B5 documentation-only commit may advance the development branch.

Stage reviewed sources/docs/tests by **explicit path**. `reports/` and candidate `.joblib` files are ignored; `models/delivery_risk_v31b_b3a_manifest.json` and historical `.bak`/temporary files are local and may be untracked. Do **not** use `git add .` or `git add -A`. Candidate artifacts, original CSVs, private `.env` and full local reports are not published. The V3.0.0 serving model and metadata remain unchanged.

## 7. V3.1B deliverable claims (for README / interview)

- Identified a **label-maturity-based evaluation selection effect** in a historical delivered-order risk project; documented a time-aware validation and test protocol.
- Built reproducible LR/HGB evaluations on identical training/validation rows, with versioned artifacts, selection freeze, paired bootstrap uncertainty, and forward-time diagnostics.
- Demonstrated HGB historical July Top 10% risk capture of **37** late orders versus **20** for LR among 614 inspected orders per model; disclosed low absolute precision, non-blind holdout and lack of production-grade probability calibration.

**Do not describe** this as an online A/B test, validated real-world production model, statistically significant AP improvement, prospective generalization guarantee, or complete coverage of placed orders.
