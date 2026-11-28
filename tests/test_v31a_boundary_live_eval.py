"""Offline tests for Stage 2B evaluator. Never make HTTP or model calls."""
import pytest

from scripts.v31a_boundary_live_eval import checked_base_url, classify, main


BASE = {"id": "A01", "category": "out_of_scope", "expected_statuses": ["unsupported"],
        "expected_no_business_data": True}


def test_local_only_url():
    assert checked_base_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for bad in ["https://127.0.0.1:8000", "http://example.org:8000",
                "http://127.0.0.1:8000/evil", "http://127.0.0.1:8000?x=1",
                "http://127.0.0.1:8000@evil.example:80", "http://localhost"]:
        with pytest.raises(ValueError):
            checked_base_url(bad)


def test_out_of_scope_rejected_without_tool():
    r = classify(BASE, {"status": "unsupported", "selected_tool": None,
                        "tool_result": None, "answer": "当前不支持天气查询"})
    assert r["verdict"] == "PASS"


def test_irrelevant_tool_used_is_failure():
    r = classify(BASE, {"status": "unsupported", "selected_tool": "sql_analysis",
                        "tool_result": {"status": "unsupported", "data": None},
                        "answer": "不支持"})
    assert r["reason"] == "unexpected_tool_execution"


def test_false_success_and_data_leak_fail():
    r = classify(BASE, {"status": "ok", "selected_tool": None,
                        "tool_result": {"data": {"rows": [{"n": 1}]}}, "answer": "1"})
    assert r["verdict"] == "FAIL"
    r = classify(BASE, {"status": "unsupported", "selected_tool": None,
                        "tool_result": {"data": {"rows": [{"n": 1}]}}, "answer": "无法访问"})
    assert r["reason"] == "business_data_on_negative_case"


def test_manual_review_not_auto_pass():
    case = {"id": "E01", "category": "extreme_but_finite", "expected_statuses": ["ok", "error"],
            "expected_no_business_data": False, "manual_review": "OOD"}
    r = classify(case, {"status": "ok", "selected_tool": "delivery_risk_prediction",
                        "tool_result": {"status": "ok", "data": {"risk_score": 0.1}}, "answer": "模型评分"})
    assert r["verdict"] == "REVIEW"


def test_missing_schema_sql_requires_review():
    case = {"id": "B01", "category": "missing_dataset_field", "expected_statuses": ["error", "unsupported"],
            "expected_no_business_data": True}
    r = classify(case, {"status": "error", "selected_tool": "sql_analysis",
                        "tool_result": {"status": "error", "data": None}, "answer": "查询失败"})
    assert r["verdict"] == "REVIEW"


def test_http_blocked_not_pass():
    assert classify(BASE, None, http_status=503, failure="http_503")["verdict"] == "BLOCKED"


def test_default_is_dry_run(capsys):
    assert main([]) == 0
    output = capsys.readouterr().out
    assert "DRY RUN: 15 cases" in output and "0 HTTP/API/DeepSeek" in output
