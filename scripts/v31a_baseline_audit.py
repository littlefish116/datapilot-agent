"""DataPilot V3.1A baseline audit (offline, diagnostic, read-only).

Runs against the *existing* V3 tool adapter with fake model/SQL/report runners.
Does not call DeepSeek, load joblib files, or read/write production SQLite.
Findings are deliberately nonfatal: this is a red/green baseline audit.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import math
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PREDICT = ("purchase_month", "purchase_weekday", "item_count", "item_value", "customer_state")
DEFAULT_FEATURES = {
    "purchase_month": 7,
    "purchase_weekday": 2,
    "item_count": 2,
    "item_value": 199.9,
    "customer_state": "SP",
}


class FakeModel:
    def __init__(self, score: float = 0.25, *, fail: bool = False):
        self.score = score
        self.fail = fail
        self.calls = 0

    def predict_proba(self, frame):
        self.calls += 1
        if self.fail:
            raise RuntimeError("SENTINEL_DO_NOT_LEAK: internal model path")
        return np.array([[1.0 - self.score, self.score]])


def categorize(expected: str, actual: str, *, extra_ok: bool = True) -> str:
    """Expected status is either a concrete status or '?': needs policy review."""
    if expected == "?":
        return "REVIEW"
    return "PASS" if expected == actual and extra_ok else "GAP"


def _json_safe(value: Any) -> Any:
    """Prevent non-standard JSON non-finite tokens in the audit file."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(x) for x in value]
    return value


def run_audit():
    # Import the local project, not a copied or reimplemented validation schema.
    from app.v3_tool_service import V3ToolService

    findings: list[dict] = []

    def record(case_id, area, expected, output, *, detail="", no_model=False, model_calls=0, secret=None):
        actual = output.get("status") if isinstance(output, dict) else "INVALID_RETURN"
        score = (output.get("data") or {}).get("risk_score") if isinstance(output, dict) and isinstance(output.get("data"), dict) else None
        extra_ok = True
        if expected in {"clarify", "error", "unsupported"} and score is not None:
            extra_ok = False
        if no_model and model_calls != 0:
            extra_ok = False
        if secret and secret in str(output):
            extra_ok = False
        findings.append({
            "id": case_id,
            "area": area,
            "expectation": expected,
            "observed_status": actual,
            "result": categorize(expected, actual, extra_ok=extra_ok),
            "model_calls": model_calls,
            "error_code": (output.get("error") or {}).get("code") if isinstance(output, dict) and isinstance(output.get("error"), dict) else None,
            "detail": detail,
        })

    metadata = {"model_name": "fake_hgb_v31a", "features": list(PREDICT)}

    def prediction(case_id, overrides=None, *, expected="error", detail="", missing=None, model_score=0.25, model_fail=False):
        value = {**DEFAULT_FEATURES, **(overrides or {})}
        for key in missing or []:
            value.pop(key, None)
        model = FakeModel(model_score, fail=model_fail)
        service = V3ToolService(model=model, metadata=metadata)
        result = service.delivery_risk_prediction(value)
        record(case_id, "prediction", expected, result, detail=detail,
               no_model=expected in {"error", "clarify"} and not model_fail and model_score == 0.25,
               model_calls=model.calls,
               secret="SENTINEL_DO_NOT_LEAK" if model_fail else None)

    # Input schema / validation contract (existing behavior and candidate gaps).
    prediction("P00_valid", expected="ok", detail="Positive control, fake model only")
    prediction("P01_missing_field", missing=["item_value"], expected="clarify")
    prediction("P02_month_zero", {"purchase_month": 0})
    prediction("P03_month_13", {"purchase_month": 13})
    prediction("P04_weekday_7", {"purchase_weekday": 7})
    prediction("P05_count_zero", {"item_count": 0})
    prediction("P06_count_negative", {"item_count": -2})
    prediction("P07_amount_negative", {"item_value": -2.5})
    prediction("P08_state_invalid", {"customer_state": "ZZ"})
    prediction("P09_state_empty", {"customer_state": ""})
    prediction("P10_amount_nan", {"item_value": float("nan")}, detail="Non-finite numeric input must not reach model")
    prediction("P11_amount_pos_inf", {"item_value": float("inf")}, detail="Potential schema gap: +inf passes ge=0 by default")
    prediction("P12_amount_neg_inf", {"item_value": float("-inf")})
    prediction("P13_count_bool", {"item_count": True})
    prediction("P14_amount_numeric_str", {"item_value": "199.9"}, expected="?", detail="Business choice: coerce numeric strings or reject")
    prediction("P15_count_extreme", {"item_count": 999999999}, expected="?", detail="Extreme but syntactically valid: must decide OOD policy")
    prediction("P16_amount_extreme", {"item_value": 1e20}, expected="?", detail="Extreme but finite: consider warn/abstain policy")
    prediction("P17_extra_field", {"order_id": "raw-private-id"})
    prediction("P18_model_returns_nan", expected="error", model_score=float("nan"), detail="Failure must be sanitized after model invocation")
    prediction("P19_model_exception", expected="error", model_fail=True, detail="Internal exception must not leak to users")

    # SQL tool envelope contract. Use a temp SQLite file, NOT the real Olist DB.
    with tempfile.TemporaryDirectory(prefix="datapilot_v31a_") as d:
        path = Path(d) / "dummy.db"
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("CREATE TABLE t (n INTEGER)")

        def sql_case(case_id, execution, *, expected="error", status="ok", detail=""):
            def fake_runner(question, db_path, *, backend):
                return {"status": status, "execution": execution, "generated_sql": "SELECT n FROM t"}
            svc = V3ToolService(db_path=path, sql_backend=object(), sql_runner=fake_runner)
            result = svc.sql_analysis("查询数字")
            record(case_id, "sql_result", expected, result, detail=detail)

        good_execution = {"status": "ok", "columns": ["n"], "rows": [{"n": 1}],
                          "returned_rows": 1, "truncated": False}
        sql_case("S00_sql_valid", good_execution, expected="ok")
        sql_case("S01_sql_missing_execution", None)
        sql_case("S02_sql_bad_rows_type", {**good_execution, "rows": [{"n": 1}, 999]},
                 detail="Malformed row should not be accepted as normal tool data")
        sql_case("S03_sql_bad_columns_type", {**good_execution, "columns": [123]},
                 detail="Non-string column name should be rejected")
        sql_case("S04_sql_mismatched_count", {**good_execution, "returned_rows": 5},
                 detail="returned_rows must match rows length")
        sql_case("S05_sql_truncated_but_ok", {**good_execution, "truncated": True})

    def report_case(case_id, raw, *, expected="error", detail=""):
        svc = V3ToolService(report_runner=lambda rid: raw)
        result = svc.business_report("order_status")
        record(case_id, "report_result", expected, result, detail=detail)

    good_report = {"report_id": "order_status", "rows": [{"order_status": "delivered", "order_count": 3}],
                   "returned_rows": 1, "truncated": False}
    report_case("R00_report_valid", good_report, expected="ok")
    report_case("R01_report_bad_row", {**good_report, "rows": ["not_a_mapping"]},
                detail="Malformed report row must not silently become ok")
    report_case("R02_report_infinite_value", {**good_report, "rows": [{"order_count": float("inf")}]},
                detail="Non-finite report value is not valid strict JSON")
    report_case("R03_report_wrong_count", {**good_report, "returned_rows": 4})
    report_case("R04_report_truncated", {**good_report, "truncated": True},
                expected="partial", detail="Truncation should be explicit")

    counts = {key: sum(x["result"] == key for x in findings) for key in ("PASS", "GAP", "REVIEW")}
    return {
        "title": "DataPilot V3.1A baseline input and tool-output audit",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "baseline": "v3.0.0", "mode": "offline_fake_model_no_DeepSeek",
        "interpretation": {
            "PASS": "Existing behavior meets the stated contract in this synthetic probe",
            "GAP": "Observed behavior violates the specified contract; inspect before changing code",
            "REVIEW": "Explicit product/data policy decision required; not a test failure",
        },
        "counts": counts,
        "cases": findings,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="reports/v31a/baseline_audit.json")
    parser.add_argument("--fail-on-gaps", action="store_true", help="Diagnostic is nonfatal by default")
    args = parser.parse_args(argv)
    report = run_audit()
    dest = ROOT / args.output
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(_json_safe(report), indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(f"V3.1A offline baseline audit: {report['counts']}")
    for case in report["cases"]:
        if case["result"] in {"GAP", "REVIEW"}:
            print(f"  {case['result']:6s} {case['id']}: expected={case['expectation']}, observed={case['observed_status']}")
    print("Saved:", dest)
    return 1 if args.fail_on_gaps and report["counts"]["GAP"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
