# DataPilot V3.1A — Stage 0: Offline robustness baseline

## Scope

**Baseline:** released `v3.0.0` (`88ec739ea556f844dbc452b8b701b9dbc622958a`). Work only in a new feature branch.

The first stage is a *diagnostic*, not a patch to business logic. Existing V3 code is left unchanged. It calls the real `V3ToolService` adapter with dependency-injected fake model/SQL/report runners. **No DeepSeek request, no model loading, no Olist database writes, and no paid API usage.** The temporary SQLite file is created and removed automatically.

## Why audit existing behavior first?

Existing V3 already has basic Pydantic range checks, missing-feature clarification, state code validation, exception sanitization, SQL restrictions, and test coverage. We must distinguish proven gaps from duplicated work.

The audit includes 31 synthetic probes in three groups:

- `Pxx` prediction feature validation, non-finite and extreme numbers, model failures;
- `Sxx` malformed SQL execution results and inconsistent row counts;
- `Rxx` malformed fixed-report results, truncation and non-finite numbers.

The report categorizes each case as `PASS`, `GAP` or `REVIEW`. `REVIEW` indicates a policy choice, not a failure. **The audit does not count as an independent LLM generalization evaluation** because all inputs are synthetic and do not exercise live model routing.

## Commands (Windows PowerShell, project root)

```powershell
# Start from the existing master release commit; do not edit v3.0.0 itself.
git switch master
git pull --ff-only github master
git switch -c feat/v3.1-data-quality-ml

# Extract DataPilot_V31A_Stage0_Audit.zip into the project root, then:
python -m pytest tests/test_v31a_baseline_audit.py -q
python -m scripts.v31a_baseline_audit
Get-Content reports/v31a/baseline_audit.json -Encoding UTF8
```

Expected: the helper tests pass; the audit prints counts and writes JSON. Some `GAP` findings are **expected diagnostic findings**, so do **not** run `--fail-on-gaps` until we implement fixes. Do not `git add .` due to local backups and generated files.

## Prioritization after results

1. **P0: invalid values must not be scored.** Reject non-finite numeric feature inputs at the schema/service boundary. Do not silently coerce arbitrary invalid data into valid examples.
2. **P0: inconsistent tool result must not be reported as OK.** Validate row/column shape and non-finite numeric values before serialization. Preserve valid JSON and no internal error leakage.
3. **P1: policy review for extreme but finite values.** Distinguish invalid values, statistical outliers and out-of-distribution predictions. Set warning thresholds from the *training* distribution, not arbitrary rules or the holdout test set.
4. **P1: data-quality metrics.** On a tiny synthetic fixture first, specify duplicate IDs, missing dates, invalid dates, key violations and denominator disclosures. This is Stage 1, not included in this probe.
5. **P1: fault isolation.** V3's API currently requires the prediction model to load even for report-only requests. Plan a separate, narrowly scoped change with API regression tests; do not change startup behavior casually.

## Audit limits

- `GAP` means the observed adapter output failed this *proposed* contract. It is evidence for investigation, not a claim of public exploitability.
- The report does not inspect 100k historical rows or prove anything about the trained HGB model's utility.
- No changes are made to deployed endpoints or SQL permissions in Stage 0.
- The V3.1A quality checks and robust error handling must be tested against current `main`, `V3ToolService`, and V2 SQL execution in later stages.
