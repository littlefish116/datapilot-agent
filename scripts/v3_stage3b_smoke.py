"""Offline real-V2-safety-pipeline smoke using a tiny disposable SQLite DB.

The first syntax error is deliberately scripted; candidate SQL is scripted.
No DeepSeek, no connection to the user's real Olist DB, no file left behind.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from app.v2_runtime import run_v2_query
from app.v3_sql_recovery import run_v3_sql_recovery


class FakeBackend:
    def __init__(self, first: str, second: str | None = None):
        self.calls = 0
        self.first, self.second = first, second

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            sql = self.first
        elif self.calls == 2 and self.second is not None:
            sql = self.second
        else:
            raise AssertionError("不应有额外模型请求")
        return {"content": json.dumps({"status": "sql", "sql": sql}),
                "usage": {"total_tokens": 0}}


def main():
    with tempfile.TemporaryDirectory(prefix="v3b_safe_") as folder:
        db = Path(folder) / "fixture.sqlite"
        conn = sqlite3.connect(db)
        try:
            conn.execute("CREATE TABLE orders (order_id TEXT, order_status TEXT)")
            conn.executemany("INSERT INTO orders VALUES (?,?)", [
                ("a", "delivered"), ("b", "delivered"), ("c", "canceled")])
            conn.commit()
        finally:
            conn.close()

        fixed = "SELECT COUNT(*) AS delivered_orders FROM orders WHERE order_status = 'delivered'"
        backend = FakeBackend("SELECT COUNT( FROM orders", fixed)
        repaired = run_v3_sql_recovery("统计已交付订单数", db, backend=backend)
        assert repaired["status"] == "ok", repaired
        assert repaired["automatic_repair"] is True
        assert repaired["recovery"]["reason"] == "syntax_error"
        assert repaired["recovery"]["attempt_count"] == 1
        assert repaired["execution"]["rows"] == [{"delivered_orders": 2}]
        assert backend.calls == 2
        print("PASS 合成语法错误触发一次修复，候选经过真实 V2 安全执行器并返回 2 笔")

        forbidden = FakeBackend("SELECT COUNT(*) AS n FROM order_reviews")
        refused = run_v3_sql_recovery("查询评论表", db, backend=forbidden)
        assert refused["status"] == "error" and refused.get("automatic_repair") is False
        assert forbidden.calls == 1
        print("PASS 未授权表不触发修复；本次测试没有连接 DeepSeek 或用户的 Olist 数据库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
