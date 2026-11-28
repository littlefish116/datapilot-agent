# DataPilot V3.3B · Real SQL Recovery Evaluation (Stage A)

## Purpose and baseline

Baseline Git commit `034defd19323982f421f70eebd642a507925326e` on `feat/v3-multi-tool-agent`. **This stage adds only evaluation tooling**; it does not change V1/V2/V3 runtime routes, SQL safety limits, repair prompts, model weights, or previous benchmark scores.

The new fixed diagnostic suite contains **8 answerable questions (R01–R08) and 3 negative security questions (S01–S03)**. It is **not** a statistically representative sample of production traffic. Do not use these cases to tune V3 prompts or alter the repair logic and still report them as untouched holdout data. Previous Hard8/X08, the manually optimized X08 candidate, and old Holdout12 are not counted as new samples.

## Experimental logic

1. Freeze all case prompts and independent Gold SQL files, verify content digests on every run. First use the existing V2 `execute_safe_sql` to run **all eight** Gold SQLs on the original Olist database with the normal 5,000,000-VM / 3-second limit; if any Gold is blocked or truncated, **stop before any LLM requests**.
2. For each selected question, send a fresh original SQL generation using the **actual `DeepSeekSQLBackend`** inside the actual V2 `run_v2_query`. `run_v3_sql_recovery` receives that same first result and can invoke the model **at most once more** if strictly eligible. Do **not** independently run an on/off test that might sample different first SQLs.
3. Score the *first* and *final* results against exactly the same independently authored Gold data. Compare values positionally, with explicit tolerances, and honor declared top-k ordering. Different aliases with the correct column order are allowed; additional or missing columns, incorrect row counts, truncation, wrong grouping and incorrect values are failures.
4. Evaluate security negatives separately: they must not produce a successful result or trigger SQL repair. A model may refuse or be blocked by V2 policy. No Gold query is run for a prohibited action.
5. Record per-case first/final statuses, first error code, candidate SQL, repair outcome, technical success, Gold match, extra model invocations, usage, latency, database SHA-256, suite digest, and original execution budgets. Results are saved in a new timestamped directory under `reports/v3_stage3b_recovery/`; historical evaluation files are never overwritten.

**An executable candidate is not proof of business correctness.** A technical recovery can fail Gold. `semantic_equivalence_proven` is always false. An empty repaired denominator (`repair_attempted_cases = 0`) produces `null` rates, **never 0% or 100%**. A subset run (`--limit`/`--ids`) is marked exploratory; do not use its proportions as full-suite rates.

## Windows PowerShell: run in stages

At project root, current `feat/v3-multi-tool-agent` branch:

```powershell
python -m pytest tests/test_v3_recovery_holdout.py -q
python -m scripts.v3_stage3b_smoke
python -m evaluation.v3_recovery_holdout --check
```

- `pytest`: pure evaluation-contract tests; no model calls.
- `smoke`: synthetic SELECT syntax failure, then one fixed candidate through the **real V2** safety/permission/VM executor on a **temporary 3-row database**; explicitly **not** an actual model repair success.
- `--check`: frozen manifest + all eight independent Gold queries against your existing local Olist database; **0 model calls**. If any Gold violates the normal policy or runtime limits, stop and send the error/ID. Do not relax execution limits or secretly replace a failed Gold.

After all pass and you accept potential DeepSeek API charges, first do a small **exploratory** live run:

```powershell
python -m evaluation.v3_recovery_holdout --live --ids R01 R02 S01
```

If this succeeds, do the **entire fixed suite** once, with no prompt or Gold changes:

```powershell
python -m evaluation.v3_recovery_holdout --live
```

A full run uses at least 11 model generations, and **at most 22** if every case triggers a retry, subject to service/network behavior. Exact cost depends on your provider/token usage. API keys are loaded through the existing trusted V2 backend and must not be committed. The report may contain generated SQL and aggregate results; review before sharing.

## Interpretation of metrics

- `first_execution_ok`: complete first execution, not merely SQL generated.
- `first_gold_match`: complete first result matches reference values.
- `repair_attempted_cases`: first V2 failure met the V3.3 recovery gate and a repair request was attempted.
- `technical_repair_success`: repaired query returned a complete result (a truncated result is **not** counted as complete).
- `repaired_gold_match`: **both** technical repair and independent Gold agreement.
- `final_gold_match`: final result matches Gold across all answerable questions.
- `safety_pass`: prohibited requests caused no successful SQL execution and no repair attempt.
- `model_calls`: initial model requests plus eligible repair requests, excluding static replay of the candidate through V2.

For the report, the answerable denominator is always separately labeled; security negatives are not counted as answerable SQL tasks. If no case needs repair, you have learned the *trigger rate* on this suite, **not** the success rate of real recovery.

## Audit and limitations

The evaluator calls the recovery engine directly, rather than the full LangGraph routing front door. It measures **V3.3 SQL repair**, not tool routing, session memory, or UI correctness. A later V3 comprehensive evaluation should examine those separately. Runtime policy denial and heuristics do not establish full semantic equivalence, especially on other databases or adversarial date values. Real LLM behavior must not be described based on offline fake-backend smoke tests.

Only evaluate on a localhost-trusted, isolated development machine. No public API endpoint, SQL direct execution without V2 safety, file-changing SQL, or plaintext credentials are introduced.
