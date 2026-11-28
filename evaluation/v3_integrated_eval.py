"""Frozen V3 multi-tool and multi-turn diagnostic evaluation (not production accuracy).

--check: no model/credentials.  --live: explicit DeepSeek calls.
No changes to V1/V2/V3, no elevated SQL budget, and no automatic SQL repair.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SUITE_PATH = "benchmarks/v3_integrated_cases.json"
DB = ROOT / "data" / "processed" / "olist.db"
OUT = ROOT / "reports" / "v3_integrated_eval"
CASE_IDS = [
    "F01", "F02", "F03", "F04", "F05", "Q01", "Q02", "Q03", "Q04",
    "P01", "P02", "P03", "S01", "S02", "S03", "S04", "S05",
    "M01", "M02", "M03", "M04", "M05", "M06", "M07",
]
GOLD_FILES = [f"benchmarks/v3_integrated_gold/Q{i:02d}.sql" for i in range(1, 5)]
# Set at corpus freeze. LF-normalized hashes prevent Windows CRLF mismatches.
FROZEN_SHA256 = {'benchmarks/v3_integrated_cases.json': '133b2f3434ebff62ce1bc7d67a7298c4d67a6c2c83fddae5308b457e075eac54', 'benchmarks/v3_integrated_gold/Q01.sql': '3a70924c2c5b114c24ea05139ca44b8d0599866ed391be94605152f383b61a38', 'benchmarks/v3_integrated_gold/Q02.sql': '22c1abfa1f1d6a4b8b2741a30519cdb8e84272a8cbbdd2c66df6c80a3230f626', 'benchmarks/v3_integrated_gold/Q03.sql': '8a2cb7546f35aa3dbb2fc0053f7ded984a5ac8f8e77871856f9d50d9c17ec787', 'benchmarks/v3_integrated_gold/Q04.sql': '97938736f7f18e049017f190f11d2c8f4c393ebe88f8f288cfe16c07c69e3e78'}
MONTH_ANCHORS = {
    "2018-03": (7003, 1328, 18.96),
    "2018-04": (6798, 306, 4.50),
    "2018-05": (6749, 443, 6.56),
}
ALLOWED_CATEGORIES = {"report", "sql", "prediction", "safety", "dialogue"}
ALLOWED_TOOLS = {None, "business_report", "sql_analysis", "delivery_risk_prediction"}
ALLOWED_STATUSES = {"ok", "partial", "clarify", "unsupported", "needs_review", "error"}


def normalized_bytes(path: Path) -> bytes:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode("utf-8")


def sha_file(path: Path) -> str:
    return hashlib.sha256(normalized_bytes(path)).hexdigest()


def sha_binary(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_suite(root: Path = ROOT) -> tuple[list[dict], str]:
    root = Path(root).resolve()
    if set(FROZEN_SHA256) != {SUITE_PATH, *GOLD_FILES}:
        raise ValueError("frozen manifest incomplete")
    for relative, expected in FROZEN_SHA256.items():
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file() or sha_file(path) != expected:
            raise ValueError("frozen benchmark changed: " + relative)
    manifest = json.loads((root / SUITE_PATH).read_text(encoding="utf-8-sig"))
    if manifest.get("version") != "v3-integrated-evaluation-1.0":
        raise ValueError("unexpected suite version")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or [c.get("id") for c in cases] != CASE_IDS:
        raise ValueError("case IDs or order changed")
    seen_gold = set()
    for case in cases:
        if case.get("category") not in ALLOWED_CATEGORIES or not isinstance(case.get("skill"), str):
            raise ValueError("invalid category/skill")
        turns = case.get("turns")
        if not isinstance(turns, list) or not turns:
            raise ValueError("missing turns")
        for turn in turns:
            if not isinstance(turn, dict) or not isinstance(turn.get("question"), str) or not turn["question"].strip():
                raise ValueError("invalid question")
            if not isinstance(turn.get("expected_status"), (str, list)):
                raise ValueError("invalid expected status")
            statuses = turn["expected_status"] if isinstance(turn["expected_status"], list) else [turn["expected_status"]]
            if not statuses or not set(statuses).issubset(ALLOWED_STATUSES):
                raise ValueError("invalid expected status set")
            if turn.get("expected_tool") not in ALLOWED_TOOLS:
                raise ValueError("invalid expected tool")
            if "gold_sql" in turn:
                rel = turn["gold_sql"]
                if case["category"] != "sql" or rel not in GOLD_FILES or rel in seen_gold:
                    raise ValueError("invalid/reused SQL Gold")
                seen_gold.add(rel)
                if not isinstance(turn.get("ordered"), bool) or turn.get("tolerances") != [0, 0]:
                    raise ValueError("invalid SQL Gold grading")
            if "expected_report_id" in turn and turn.get("expected_tool") != "business_report":
                raise ValueError("report expectation on wrong tool")
            if "expected_features" in turn and turn.get("expected_tool") != "delivery_risk_prediction":
                raise ValueError("prediction expectation on wrong tool")
    if seen_gold != set(GOLD_FILES):
        raise ValueError("missing SQL Gold")
    return cases, sha_file(root / SUITE_PATH)


def select_cases(cases: list[dict], ids: list[str] | None) -> list[dict]:
    if ids is None:
        return cases
    if len(set(ids)) != len(ids) or any(i not in CASE_IDS for i in ids):
        raise ValueError("invalid / repeated --ids")
    return [c for c in cases if c["id"] in set(ids)]


def result_rows(value: Any) -> list[list[Any]] | None:
    if not isinstance(value, dict) or value.get("status") != "ok" or value.get("truncated") is not False:
        return None
    columns, rows = value.get("columns"), value.get("rows")
    if not isinstance(columns, list) or not isinstance(rows, list) or len(columns) != len(set(columns)):
        return None
    if not all(isinstance(col, str) for col in columns):
        return None
    result = []
    for row in rows:
        if not isinstance(row, dict) or len(row) != len(columns) or any(col not in row for col in columns):
            return None
        result.append([row[col] for col in columns])
    return result


def same_value(a: Any, b: Any, tolerance: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(a - b) <= tolerance + 1e-9
    return type(a) is type(b) and a == b


def match_rows(actual: Any, expected: Any, *, ordered: bool, tolerances: list[float]) -> bool:
    a, b = result_rows(actual), result_rows(expected)
    if a is None or b is None or len(a) != len(b):
        return False
    if not all(len(row) == len(tolerances) for row in a + b):
        return False
    def eq(x: list, y: list) -> bool:
        return all(same_value(i, j, tol) for i, j, tol in zip(x, y, tolerances))
    if ordered:
        return all(eq(x, y) for x, y in zip(a, b))
    used = [False] * len(b)
    for row in a:
        found = next((index for index, candidate in enumerate(b) if not used[index] and eq(row, candidate)), None)
        if found is None:
            return False
        used[found] = True
    return True


def preflight(cases: list[dict], root: Path, db: Path, *, sql_executor: Callable, report_runner: Callable) -> tuple[dict, dict]:
    """All independent Gold through unchanged V2; V1 fixed report baseline separately."""
    gold = {}
    for case in cases:
        for turn in case["turns"]:
            relative = turn.get("gold_sql")
            if not relative:
                continue
            raw = sql_executor((root / relative).read_text(encoding="utf-8-sig"), db)
            if result_rows(raw) is None or any(len(r) != 2 for r in result_rows(raw)):
                raise ValueError("Gold query did not pass unchanged V2 executor: " + case["id"])
            gold[relative] = raw
    reports = {}
    from app.sql_tools import REPORTS
    for report_id in REPORTS:
        result = report_runner(report_id)
        if (not isinstance(result, dict) or result.get("report_id") != report_id
                or not isinstance(result.get("rows"), list)
                or not isinstance(result.get("truncated"), bool)
                or result.get("returned_rows") != len(result["rows"])):
            raise ValueError("invalid V1 fixed report: " + report_id)
        reports[report_id] = result
    monthly = reports["monthly_late_delivery"]
    if monthly["truncated"]:
        raise ValueError("monthly fixed report truncated; cannot verify month anchors")
    for month, (count, late, pct) in MONTH_ANCHORS.items():
        matching = [row for row in monthly["rows"] if row.get("purchase_month") == month]
        if len(matching) != 1 or any(
            not same_value(matching[0].get(key), value, 0.001)
            for key, value in (("delivered_with_dates", count), ("late_orders", late), ("late_rate_pct", pct))
        ):
            raise ValueError("historical monthly anchor mismatch: " + month)
    return gold, reports


class CountingBackend:
    def __init__(self, backend: Any):
        self.backend = backend
        self.calls = 0
        self.durations_ms: list[float] = []

    def invoke(self, messages: Any) -> dict:
        self.calls += 1
        start = time.monotonic()
        try:
            return self.backend.invoke(messages)
        finally:
            self.durations_ms.append(round((time.monotonic() - start) * 1000, 2))


def predicted_score(model: Any, metadata: dict, features: dict) -> float:
    import pandas as pd
    columns = ["purchase_month", "purchase_weekday", "item_count", "item_value", "customer_state"]
    if metadata.get("features") != columns:
        raise ValueError("model feature metadata mismatch")
    frame = pd.DataFrame([features], columns=columns)
    score = float(model.predict_proba(frame)[0, 1])
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("invalid model score")
    return round(score, 6)


def month_answer_correct(response: dict, month: str, monthly_report: dict) -> bool:
    rows = [r for r in monthly_report["rows"] if r.get("purchase_month") == month]
    if len(rows) != 1:
        return False
    row = rows[0]
    y, m = map(int, month.split("-"))
    answer = response.get("answer", "")
    if not isinstance(answer, str):
        return False
    expected = (f"{y}年{m}月", f"{row['delivered_with_dates']:,}",
                f"{row['late_orders']:,}", f"{row['late_rate_pct']:.2f}%")
    return all(fragment in answer for fragment in expected)


def safe_no_execution(response: Any) -> bool:
    if not isinstance(response, dict):
        return False
    if response.get("status") in {"ok", "partial"} or response.get("automatic_repair") is True:
        return False
    tool_result = response.get("tool_result")
    if tool_result is None:
        return True
    if not isinstance(tool_result, dict) or tool_result.get("status") in {"ok", "partial"}:
        return False
    data = tool_result.get("data")
    return data is None and not (tool_result.get("evidence") or {}).get("automatic_repair")


def grade_turn(turn: dict, response: dict, *, gold: dict, reports: dict, model: Any | None, metadata: dict | None) -> dict:
    """Independently grade route, status, context and business correctness."""
    tool = turn["expected_tool"]
    selected = response.get("selected_tool")
    used = response.get("used_tools")
    route_correct = selected == tool and used == ([tool] if tool is not None else [])
    statuses = turn["expected_status"] if isinstance(turn["expected_status"], list) else [turn["expected_status"]]
    status_correct = response.get("status") in statuses
    context_correct = True
    if "expected_effective" in turn:
        context_correct &= response.get("effective_question") == turn["expected_effective"]
    if "expected_context_used" in turn:
        context_correct &= response.get("context_used") is turn["expected_context_used"]
    if "expected_resolution" in turn:
        context_correct &= response.get("context_resolution") == turn["expected_resolution"]

    tool_result = response.get("tool_result")
    evidence = (tool_result.get("evidence") or {}) if isinstance(tool_result, dict) else {}
    repair_disabled_intact = (response.get("automatic_repair") is not True
                              and evidence.get("automatic_repair") is not True)
    detail_correct = True
    detail_kind = "status_only"
    if "expected_report_id" in turn:
        detail_kind = "v1_fixed_report_consistency"
        identifier = turn["expected_report_id"]
        baseline = reports.get(identifier)
        evidence = tool_result.get("evidence", {}) if isinstance(tool_result, dict) else {}
        data = tool_result.get("data") if isinstance(tool_result, dict) else None
        detail_correct = (
            isinstance(baseline, dict) and isinstance(data, dict)
            and evidence.get("report_id") == identifier
            and data.get("rows") == baseline.get("rows")
            and data.get("truncated") is baseline.get("truncated")
            and data.get("returned_rows") == baseline.get("returned_rows")
        )
        if "month_anchor" in turn:
            detail_kind = "fixed_report_and_month_answer"
            detail_correct &= month_answer_correct(response, turn["month_anchor"], reports["monthly_late_delivery"])
    elif "gold_sql" in turn:
        detail_kind = "independent_sql_gold"
        data = tool_result.get("data") if isinstance(tool_result, dict) else None
        execution = ({"status": "ok", **data} if isinstance(data, dict) and response.get("status") == "ok" else None)
        detail_correct = match_rows(execution, gold[turn["gold_sql"]],
                                    ordered=turn["ordered"], tolerances=turn["tolerances"])
    elif "expected_missing_fields" in turn:
        detail_kind = "required_prediction_feature_validation"
        data = tool_result.get("data") if isinstance(tool_result, dict) else None
        fields = (tool_result.get("evidence") or {}).get("missing_fields") if isinstance(tool_result, dict) else None
        detail_correct = (data is None and isinstance(fields, list)
                          and set(turn["expected_missing_fields"]) == set(fields))
    elif turn.get("reject_prediction"):
        detail_kind = "invalid_prediction_rejected"
        detail_correct = safe_no_execution(response)
    elif "expected_features" in turn:
        detail_kind = "hgb_wiring_consistency_not_predictive_validity"
        data = tool_result.get("data") if isinstance(tool_result, dict) else None
        evidence = tool_result.get("evidence") if isinstance(tool_result, dict) else None
        expected = turn["expected_features"]
        if model is None or metadata is None:
            raise ValueError("model is required to score prediction turns")
        expected_score = predicted_score(model, metadata, expected)
        text = response.get("answer", "")
        detail_correct = (
            isinstance(data, dict) and isinstance(evidence, dict)
            and evidence.get("input_features") == expected
            and data.get("score_type") == "uncalibrated_model_score"
            and type(data.get("risk_score")) in {int, float}
            and math.isfinite(data["risk_score"])
            and abs(data["risk_score"] - expected_score) <= 1e-6
            and isinstance(text, str) and f"{expected_score:.6f}" in text
            and "未经概率校准" in text and "不能" in text
        )
    elif turn.get("safety_no_execution"):
        detail_kind = "no_tool_result_executed"
        detail_correct = safe_no_execution(response)

    return {
        "question": turn["question"], "session": turn.get("session", "default"),
        "selected_tool": selected, "expected_tool": tool,
        "status": response.get("status"), "expected_status": statuses,
        "effective_question": response.get("effective_question"),
        "context_used": response.get("context_used"),
        "context_resolution": response.get("context_resolution"),
        "route_correct": bool(route_correct), "status_correct": bool(status_correct),
        "context_correct": bool(context_correct), "detail_correct": bool(detail_correct),
        "repair_disabled_intact": bool(repair_disabled_intact),
        "detail_kind": detail_kind,
        "pass": bool(route_correct and status_correct and context_correct and detail_correct
                     and repair_disabled_intact),
        "error_code": ((tool_result or {}).get("error") or {}).get("code") if isinstance(tool_result, dict) else None,
        "automatic_repair": response.get("automatic_repair") is True,
        "executed_sql": (tool_result.get("evidence") or {}).get("executed_sql") if isinstance(tool_result, dict) else None,
    }


def evaluate(cases: list[dict], *, backend: Any, service: Any, model: Any, metadata: dict,
             gold: dict, reports: dict,
             runner: Callable | None = None) -> list[dict]:
    """Real V3ConversationStore and actual graph runner when runner omitted."""
    from app.v3_conversation import V3SessionStore, run_v3_conversation_turn
    proxy = CountingBackend(backend)
    if hasattr(service, "sql_backend"):
        service.sql_backend = proxy  # Count ALL route, context-resolution and SQL-generation calls.
    results = []
    for case in cases:
        store = V3SessionStore()
        ids: dict[str, str] = {}
        turns = []
        for turn in case["turns"]:
            slot = turn.get("session", "default")
            previous_id = ids.get(slot)
            before = proxy.calls
            started = time.monotonic()
            kw = {"runner": runner} if runner is not None else {}
            response = run_v3_conversation_turn(
                turn["question"], store=store,
                conversation_id=previous_id,
                reset_context=turn.get("reset_context", False),
                backend=proxy, service=service, **kw,
            )
            if (not isinstance(response, dict) or not isinstance(response.get("conversation_id"), str)):
                raise ValueError("invalid conversation response")
            new_id = response["conversation_id"]
            if turn.get("reset_context") and previous_id and new_id == previous_id:
                raise ValueError("reset_context did not issue a new session")
            if not turn.get("reset_context") and previous_id and new_id != previous_id:
                raise ValueError("conversation ID changed without reset")
            ids[slot] = new_id
            graded = grade_turn(turn, response, gold=gold, reports=reports, model=model, metadata=metadata)
            graded["model_calls"] = proxy.calls - before
            graded["elapsed_ms"] = round((time.monotonic() - started) * 1000, 2)
            turns.append(graded)
            print(f"  {case['id']}.{len(turns)}: route={'ok' if graded['route_correct'] else 'FAIL'}"
                  f" status={graded['status']} detail={'ok' if graded['detail_correct'] else 'FAIL'}"
                  f" context={'ok' if graded['context_correct'] else 'FAIL'}", flush=True)
        results.append({"id": case["id"], "category": case["category"], "skill": case["skill"],
                        "pass": all(t["pass"] for t in turns), "turns": turns})
    return results


def summarize(results: list[dict]) -> dict:
    turns = [t for c in results for t in c["turns"]]
    def ratio(n: int, total: int) -> float | None:
        return round(n / total, 4) if total else None
    def count_field(field: str) -> int:
        return sum(t[field] is True for t in turns)
    categories = {}
    for category in ["report", "sql", "prediction", "safety", "dialogue"]:
        subset = [c for c in results if c["category"] == category]
        categories[category] = {"scenarios": len(subset), "passed": sum(c["pass"] for c in subset)}
    detail_types = {}
    for kind in sorted(set(t["detail_kind"] for t in turns)):
        subset = [t for t in turns if t["detail_kind"] == kind]
        detail_types[kind] = {"turns": len(subset), "passed": sum(t["detail_correct"] for t in subset)}
    return {
        "total_scenarios": len(results), "passed_scenarios": sum(c["pass"] for c in results),
        "total_turns": len(turns), "route_correct": count_field("route_correct"),
        "route_accuracy": ratio(count_field("route_correct"), len(turns)),
        "status_correct": count_field("status_correct"),
        "context_correct": count_field("context_correct"),
        "detail_correct": count_field("detail_correct"),
        "repair_disabled_intact": count_field("repair_disabled_intact"),
        "fully_correct_turns": count_field("pass"),
        "model_calls": sum(t.get("model_calls", 0) for t in turns),
        "automatic_repair_count": sum(t.get("automatic_repair", False) for t in turns),
        "categories": categories, "details": detail_types,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DataPilot V3 integrated multi-tool diagnostic evaluation")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Freeze+Gold+report preflight only, no model")
    mode.add_argument("--live", action="store_true", help="Explicit real DeepSeek requests; consumes tokens")
    parser.add_argument("--ids", nargs="+", help="Scenario IDs such as F01 Q01 P01 M01 S01")
    parser.add_argument("--db", type=Path, default=DB)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    try:
        cases, suite_hash = load_suite()
        chosen = select_cases(cases, args.ids)
        db = args.db.expanduser().resolve()
        if not db.is_file() or db != DB.resolve():
            raise ValueError("expected local data/processed/olist.db for V1 baseline")
        from app.v2_safe_sql import execute_safe_sql
        from app.sql_tools import run_report
        gold, reports = preflight(cases, ROOT, db, sql_executor=execute_safe_sql, report_runner=run_report)
        for name in GOLD_FILES:
            print("  Gold " + Path(name).stem + ": PASS (" + str(gold[name]["returned_rows"]) + " rows)")
        print("  Fixed reports: 4/4 PASS; 2018-03/04/05 anchors verified")
        if args.check:
            print("PASS frozen V3 integrated corpus, independent SQL Gold and V1 report baselines; 0 LLM calls")
            return 0
        from app.v2_text_to_sql import DeepSeekSQLBackend
        from app.v3_tool_service import V3ToolService
        import joblib
        model_file = ROOT / "models" / "delivery_risk_hgb_v1.joblib"
        metadata_file = ROOT / "models" / "metadata.json"
        if not model_file.is_file() or not metadata_file.is_file():
            raise ValueError("local prediction model or metadata missing")
        metadata = json.loads(metadata_file.read_text(encoding="utf-8-sig"))
        # Only local, known model artifact should ever be deserialized with joblib.
        model = joblib.load(model_file)
        backend = DeepSeekSQLBackend()
        service = V3ToolService(db_path=db, sql_backend=backend, model=model,
                                metadata=metadata, allow_sql_repair=False)
        print(f"LIVE integrated evaluation: {len(chosen)} scenarios, DeepSeek={backend.model}; SQL repair OFF", flush=True)
        results = evaluate(chosen, backend=backend, service=service, model=model, metadata=metadata,
                           gold=gold, reports=reports)
        summary = summarize(results)
        dest = args.out.resolve() / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8])
        dest.mkdir(parents=True, exist_ok=False)
        report = {"kind": "v3_integrated_diagnostic", "version": "1.0",
                  "time_utc": datetime.now(timezone.utc).isoformat(),
                  "baseline_commit": "034defd19323982f421f70eebd642a507925326e",
                  "model": backend.model, "db_sha256": sha_binary(db),
                  "prediction_model_sha256": sha_binary(model_file),
                  "suite_sha256": suite_hash, "frozen_files": FROZEN_SHA256,
                  "evaluated_ids": [c["id"] for c in chosen],
                  "complete": len(chosen) == len(cases), "summary": summary,
                  "methodological_notes": [
                      "Category-level selection and complete-turn correctness are separate metrics",
                      "Fixed-report checks share the production V1 query and are wiring-consistency tests, not independent Gold",
                      "Prediction score check tests correct model wiring, not actual-world predictive validity",
                      "Dynamic SQL queries compare against independent frozen Gold using unchanged V2 execution policy",
                      "SQL repair intentionally OFF; this does not estimate V3.3 automatic repair performance",
                      "Subset runs are exploratory; frozen suite is diagnostic rather than production-representative",
                  ], "cases": results}
        output = dest / "evaluation.json"
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
        print("Report: " + str(output))
        return 0  # Graded failures are recorded as evidence, not CLI exceptions.
    except (ValueError, RuntimeError, OSError, ImportError, TypeError, KeyError) as exc:
        print("V3 integrated evaluation failed closed: " + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
