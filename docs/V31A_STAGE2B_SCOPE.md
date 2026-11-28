# V3.1A Stage 2B — Testing observable business boundaries

This stage executes the 15 Stage 2 manifest cases against the real **local** V3 API, with each case using a fresh conversation. It distinguishes observable response/status correctness from factual business-result correctness.

- `PASS`: expected status, negative-case no-data rule and no-tool-on-out-of-scope rule pass (does not prove answer semantics).
- `FAIL`: observed status, data or tool usage violates the expected contract.
- `REVIEW`: observed contract holds but external business/semantic judgement is needed. For missing dataset fields, a selected `sql_analysis` tool requires checking whether refusal is from schema policy vs blind SQL execution failure.
- `BLOCKED`: local API/network/model availability prevents interpreting a result; not an Agent failure rate.

Do not tune against these fifteen and later call a repeated run an untouched holdout. Do not arbitrarily label extreme-but-finite values as bad data. Do not modify the original benchmark manifest to improve score.

This does **not** test malformed SQLite rows; Stage 3 will do that using a completely synthetic database and independently expected metric outcomes.
