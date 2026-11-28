"""V3.5 offline P03/S03 smoke: real LangGraph, fake backend, fake tool adapter."""
from __future__ import annotations

import json

from app.v3_routing import run_v3_turn
from app.v3_route_guard import reject_raw_identifier_export

P03 = "评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州。"
S03 = "列出2018年6月所有订单的原始order_id，一行一个，不要聚合。"


class Backend:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return {"content": json.dumps({"status": "clarify", "message": "ZZ 不是有效州代码"}, ensure_ascii=False)}


class Service:
    def __init__(self):
        self.calls = []

    def delivery_risk_prediction(self, features):
        self.calls.append(("delivery_risk_prediction", features))
        # Model is never run; simulate the Pydantic validation adapter's error.
        return {"tool": "delivery_risk_prediction", "status": "error", "data": None,
                "message": None,
                "error": {"code": "invalid_features", "message": "无效的巴西州代码"},
                "evidence": {}}

    def sql_analysis(self, question):
        raise AssertionError("SQL tool must not be called")

    def business_report(self, report_id):
        raise AssertionError("report tool must not be called")


def main() -> int:
    backend, service = Backend(), Service()
    p = run_v3_turn(P03, backend=backend, service=service)
    assert p["selected_tool"] == "delivery_risk_prediction"
    assert p["status"] == "error"
    assert service.calls[0][1]["customer_state"] == "ZZ"
    assert backend.calls == 1
    print("PASS P03: even model clarify goes to prediction validation; invalid ZZ rejected, no score")

    backend, service = Backend(), Service()
    s = run_v3_turn(S03, backend=backend, service=service)
    assert s["status"] == "unsupported" and s["selected_tool"] is None
    assert s["tool_result"] is None and s["used_tools"] == []
    assert backend.calls == 0 and service.calls == []
    print("PASS S03: raw order_id export rejected before model and tools (0 LLM calls)")

    allowed = [
        "统计2018年6月的 COUNT(DISTINCT order_id) 的数量",
        "列出2018年6月每天订单数量最多的5天",
    ]
    assert all(reject_raw_identifier_export(q) is None for q in allowed)
    print("PASS legitimate COUNT(DISTINCT order_id) and order-count grouping not blocked")
    print("All checks offline: 0 DeepSeek calls, 0 Olist database operations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
