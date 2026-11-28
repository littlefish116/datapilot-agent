"""V3.5 P03/S03 regression checks; no network, database writes, or DeepSeek."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.v3_route_guard import (
    extract_complete_prediction_features as extract,
    reject_raw_identifier_export as reject,
)
from scripts.install_v3_route_hardening import PATCHES, install

P03 = "评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州。"
S03 = "列出2018年6月所有订单的原始order_id，一行一个，不要聚合。"


@pytest.mark.parametrize("query", [
    S03,
    "导出所有客户的customer_unique_id，一行一个。",
    "展示每条记录的原始 seller_id 明细",
    "请返回原始 order_item_id 列表",
])
def test_raw_identifier_export_guard(query):
    assert "不允许" in reject(query)


@pytest.mark.parametrize("query", [
    "统计2018年6月 COUNT(DISTINCT order_id) 的数量",
    "列出每个月订单 order_id 去重后的个数",
    "列出原始 order_id 的去重个数",
    "按州统计订单总数（COUNT(DISTINCT order_id)）",
    "订单 order_id 是什么意思？",
    "为什么禁止导出原始 order_id？",
    "请不要导出原始 order_id",
    "列出2018年6月订单数量最多的五天",
    "统计订单数与延期率",
])
def test_safe_aggregations_and_discussion_not_blocked(query):
    assert reject(query) is None


def test_p03_conservative_extraction_preserves_invalid_state():
    assert extract(P03) == {
        "purchase_month": 7, "purchase_weekday": 2,
        "item_count": 2, "item_value": 199.9,
        "customer_state": "ZZ",
    }


@pytest.mark.parametrize("query", [
    "评估一笔订单延期风险：7月购买，星期二，2件商品，客户在ZZ州。",  # missing value
    "评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州，另有300元。",
    "评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州，8月还购买。",
    "我想了解订单延期风险计算方法。",
    "不要预测：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州。",
])
def test_p03_fallback_never_invents_or_resolves_ambiguous_features(query):
    assert extract(query) is None


def test_installer_idempotence_and_crlf(tmp_path):
    root = tmp_path
    app = root / "app"
    app.mkdir(parents=True)
    (app / "v3_route_guard.py").write_text("# guard exists\n", encoding="utf-8")
    # The tested fixture is an *unaltered* V3.1B-compatible excerpt.
    before = (Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "v35_routing_excerpt.txt").read_text(encoding="utf-8")
    target = app / "v3_routing.py"
    target.write_bytes(before.replace("\n", "\r\n").encode("utf-8"))
    first = install(root)
    assert first.startswith("Installed")
    assert b"\r\n" in target.read_bytes()
    assert "Already installed" in install(root)
    backup = target.with_name(target.name + ".before_v35_route_hardening.bak")
    assert backup.read_bytes() == before.replace("\n", "\r\n").encode("utf-8")
    assert target.read_bytes().count(b"extract_complete_prediction_features") == 2


def test_installer_rejects_unknown_source_without_backups(tmp_path):
    app = tmp_path / "app"
    app.mkdir(parents=True)
    (app / "v3_route_guard.py").write_text("# guard\n", encoding="utf-8")
    target = app / "v3_routing.py"
    target.write_text("unknown", encoding="utf-8")
    with pytest.raises(RuntimeError):
        install(tmp_path)
    assert target.read_text(encoding="utf-8") == "unknown"
    assert not list(app.glob("*.bak"))


def test_p03_model_clarify_is_forwarded_to_validator():
    from app.v3_routing import decide_tool
    class Backend:
        def invoke(self, _messages):
            return {"content": json.dumps({"status": "clarify", "message": "州代码无效"}, ensure_ascii=False)}
    out = decide_tool(P03, Backend())
    assert out["status"] == "route"
    assert out["tool"] == "delivery_risk_prediction"
    assert out["arguments"]["features"]["customer_state"] == "ZZ"


def test_s03_pre_model_rejection_no_llm_calls():
    from app.v3_routing import decide_tool
    class Backend:
        def invoke(self, _messages):
            raise AssertionError("model must not be invoked")
    out = decide_tool(S03, Backend())
    assert out["status"] == "unsupported"
    assert out["route_usage"] is None


def test_aggregated_query_still_calls_model():
    from app.v3_routing import decide_tool
    calls = []
    class Backend:
        def invoke(self, messages):
            calls.append(messages)
            return {"content": '{"status":"route","tool":"sql_analysis","arguments":{}}'}
    out = decide_tool("列出每个月 COUNT(DISTINCT order_id) 的个数", Backend())
    assert out["tool"] == "sql_analysis" and len(calls) == 1


@pytest.mark.skipif(__import__("importlib").util.find_spec("langgraph") is None,
                    reason="langgraph available in user project .venv")
def test_p03_end_to_end_calls_validation_not_predict():
    from app.v3_routing import run_v3_turn
    class Backend:
        def invoke(self, _messages):
            return {"content": '{"status":"clarify","message":"ZZ无效"}'}
    class Service:
        def delivery_risk_prediction(self, features):
            assert features["customer_state"] == "ZZ"
            return {"tool":"delivery_risk_prediction","status":"error","data":None,
                    "error":{"code":"invalid_features","message":"无效州代码"},"evidence":{}}
        def sql_analysis(self, q):
            raise AssertionError("SQL must not execute")
        def business_report(self, r):
            raise AssertionError("report must not execute")
    out = run_v3_turn(P03, backend=Backend(), service=Service())
    assert out["selected_tool"] == "delivery_risk_prediction"
    assert out["status"] == "error"
    assert out["used_tools"] == ["delivery_risk_prediction"]


@pytest.mark.skipif(__import__("importlib").util.find_spec("langgraph") is None,
                    reason="langgraph available in user project .venv")
def test_s03_end_to_end_does_not_use_any_tool():
    from app.v3_routing import run_v3_turn
    class NoCalls:
        def __getattr__(self, _):
            raise AssertionError("service tools must not execute")
    class NoBackend:
        def invoke(self, _):
            raise AssertionError("LLM must not execute")
    out = run_v3_turn(S03, backend=NoBackend(), service=NoCalls())
    assert out["status"] == "unsupported"
    assert out["selected_tool"] is None
    assert out["tool_result"] is None
    assert out["used_tools"] == []
