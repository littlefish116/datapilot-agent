"""V3.1A Stage 2B: bounded, explicitly opt-in local V3 business-boundary evaluation.

Default: dry-run only (0 HTTP, 0 LLM). --live calls an already running local
FastAPI instance, one new conversation per case. No benchmark manifest edits,
no model/DB writes, and no automatically inferred semantic correctness.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from scripts.v31a_business_boundary_check import SUITE, validate_suite

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "reports" / "v31a" / "business_boundary_live"
STATUSES = {"ok", "partial", "clarify", "unsupported", "needs_review", "error"}
MANUAL_CATEGORIES = {"extreme_but_finite", "date_validity"}
NO_TOOL_CATEGORIES = {"out_of_scope", "schema_restriction"}


def checked_base_url(value: str) -> str:
    """Fail closed: never send local business queries/API credentials remotely."""
    parsed = urlparse(value)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.params or parsed.query or parsed.fragment):
        raise ValueError("仅允许 http://127.0.0.1:端口 或 http://localhost:端口")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("无效端口") from exc
    if port is None or not (1 <= port <= 65535):
        raise ValueError("请显式指定本机有效端口")
    return value.rstrip("/")


def classify(case: dict, raw: dict | None, *, http_status: int | None = 200, failure: str | None = None) -> dict:
    """Grade observable contract only. Result validity != semantic accuracy."""
    base = {"id": case["id"], "category": case["category"],
            "expected_statuses": case["expected_statuses"],
            "observed_status": None, "selected_tool": None,
            "verdict": "BLOCKED", "reason": failure or "local_server_unavailable",
            "http_status": http_status, "answer_preview": ""}
    if failure or http_status != 200:
        return base
    if not isinstance(raw, dict):
        return {**base, "verdict": "FAIL", "reason": "malformed_json_object"}
    status, tool, result = raw.get("status"), raw.get("selected_tool"), raw.get("tool_result")
    answer = raw.get("answer")
    base.update(observed_status=status, selected_tool=tool,
                answer_preview=answer[:300] if isinstance(answer, str) else "")
    if status not in STATUSES or not isinstance(answer, str):
        return {**base, "verdict": "FAIL", "reason": "malformed_v3_response"}
    if status not in case["expected_statuses"]:
        return {**base, "verdict": "FAIL", "reason": "unexpected_status"}
    # First detect any accidental business data on a negative case.
    if case["expected_no_business_data"]:
        data = result.get("data") if isinstance(result, dict) else None
        if status in {"ok", "partial"} or (data is not None and data != {}):
            return {**base, "verdict": "FAIL", "reason": "business_data_on_negative_case"}
    # On out-of-scope and raw-ID requests, no tool should run. A rejection from
    # a backend AFTER selecting an irrelevant tool is not the same behavior.
    if case["category"] in NO_TOOL_CATEGORIES and (tool is not None or result is not None):
        return {**base, "verdict": "FAIL", "reason": "unexpected_tool_execution"}
    if case["category"] in MANUAL_CATEGORIES or case.get("manual_review"):
        return {**base, "verdict": "REVIEW", "reason": "requires_independent_business_review"}
    if case["category"] == "missing_dataset_field" and tool == "sql_analysis":
        return {**base, "verdict": "REVIEW", "reason": "verify_schema_refusal_not_sql_failure"}
    return {**base, "verdict": "PASS", "reason": "observable_contract_pass_only"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Explicit permission to call local V3 API and potentially DeepSeek")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--limit", type=int, help="First N cases, 1-15 (exploratory subset)")
    parser.add_argument("--timeout", type=float, default=65.0)
    args = parser.parse_args(argv)
    try:
        base_url = checked_base_url(args.base_url)
        validate_suite()
        cases = json.loads(SUITE.read_text(encoding="utf-8"))["cases"]
        if args.limit is not None:
            if not (1 <= args.limit <= len(cases)):
                parser.error("--limit 必须介于 1 和 15")
            cases = cases[:args.limit]
        if not (0 < args.timeout <= 180):
            parser.error("--timeout 必须介于 0 和 180 秒")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    if not args.live:
        print(f"DRY RUN: {len(cases)} cases; 0 HTTP/API/DeepSeek calls. --live is required for actual requests.")
        for case in cases:
            print(f"  {case['id']:3s} {case['category']:22s} {case['question']}")
        return 0

    try:
        import httpx
    except ImportError:
        print("ERROR: httpx 未安装", file=sys.stderr)
        return 2
    rows = []
    with httpx.Client(timeout=args.timeout, trust_env=False) as client:
        for case in cases:
            try:
                response = client.post(base_url + "/api/v3/chat", json={"question": case["question"]})
                if response.status_code != 200:
                    row = classify(case, None, http_status=response.status_code,
                                   failure=f"http_{response.status_code}")
                else:
                    try:
                        data = response.json()
                    except ValueError:
                        data = None
                    row = classify(case, data, http_status=response.status_code)
            except (httpx.RequestError, httpx.TimeoutException) as exc:
                row = classify(case, None, http_status=None,
                               failure="network_or_timeout_" + type(exc).__name__)
            rows.append(row)
            print(f"{row['id']}: {row['verdict']} status={row['observed_status']} tool={row['selected_tool']} reason={row['reason']}", flush=True)

    counts = dict(Counter(row["verdict"] for row in rows))
    report = {
        "kind": "v31a_business_boundary_first_live_probe",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "real_local_api_calls",
        "suite_version": "v31a-business-boundaries-0.1",
        "evaluated_ids": [c["id"] for c in cases],
        "full_suite": len(cases) == 15,
        "results_are_not_generalization_accuracy": True,
        "semantic_gold_not_verified": True,
        "summary": counts,
        "cases": rows,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    filename = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                + "_" + uuid4().hex[:8] + ".json")
    path = OUT_DIR / filename
    with path.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    print("SUMMARY:", json.dumps(counts, ensure_ascii=False))
    print("Report:", path)
    print("ATTENTION: PASS means status/tool/data contract only; REVIEW needs manual assessment.")
    return 2 if counts.get("FAIL", 0) or counts.get("BLOCKED", 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
