# DataPilot V3.1A — Stage 1: Invalid input & output contract hardening

**Baseline:** `v3.0.0`; do not modify the published tag. Use branch `feat/v3.1-data-quality-ml`.

## Evidence

Offline Stage 0 audit against V3's real `V3ToolService` with injected fake model/SQL/report runners:
`PASS=21, GAP=7, REVIEW=3` (31 synthetic probes). These are *contract* checks,
not a finding that real Olist records were corrupted.

- P11: `item_value=+Infinity` was accepted despite being non-finite.
- P13: `item_count=True` was coerced to integer 1.
- S02–S04: malformed SQL result rows/column names/counts accepted.
- R01–R02: malformed report row/non-finite report metric accepted.

## Changes

1. Tighten the existing Pydantic `OrderInput` schema (used by V1 and V3):
   `item_value` forbids NaN and infinity; boolean values are invalid for all
   numeric inputs. This is before model invocation.
2. The V1 `/api/predict` path rejects non-finite, out-of-range or failing model
   scores with a sanitized 503. V3 already provided this failure behavior.
3. Add a **V3-only** output contract (`app/v31a_contracts.py`) rejecting invalid
   row type, non-string column, non-JSON-scalar/non-finite cell, bad count, or
   non-boolean truncation metadata, with existing `invalid_*_result` error codes.
   No changes to V2 SQL safety or query generation.

### Deliberate policy deferments

- P14: numeric string `"199.9"` is still parsed by Pydantic and accepted; choosing
  strict typing is a separate compatibility decision.
- P15/P16: extreme but finite values are not artificially clipped or blocked.
  Future distribution-aware warnings require train-only quantile evidence.
- Result cell values are limited to JSON scalar values; current V1 reports
  and V2 read-only SQLite query responses return JSON scalar cells. A future
  nested-JSON use case must define its own schema.

## Local installation (Windows PowerShell)

Extract the patch ZIP at repository root, then:

```powershell
# First verify you are on the new feature branch.
git branch --show-current
python -m scripts.install_v31a_stage1

# Sanity: no live LLM, no Olist DB reads are needed for these checks.
python -m pytest tests/test_v31a_stage1_installer.py tests/test_v31a_stage1.py -q
python -m scripts.v31a_baseline_audit
```

**Expected Stage 0 repeat:** `PASS=28, GAP=0, REVIEW=3`. This number must be
verified in the user's full project; it is not claimed as an observed outcome
until the test is actually run. Do not use `--fail-on-gaps` until then.

Finally run existing regression (`python -m pytest tests -q`) using your
existing locally rebuilt data/model. Compare any failures with the V3
baseline. This patch does not require DeepSeek API calls.

## Rollback

The installer writes `app/main.py.before_v31a_stage1.bak` and
`app/v3_tool_service.py.before_v31a_stage1.bak` before patching. If necessary,
restore each original from its backup; do not delete the standalone contract
helper or tests until you have verified no imports remain.

## Release policy

Do not stage backups, experiment output `reports/`, `.env`, DB files or model
files. Do not push to `master` or retag v3.0.0 in Stage 1. Only commit after
both targeted tests and full regression pass, inspecting the exact staged files.
