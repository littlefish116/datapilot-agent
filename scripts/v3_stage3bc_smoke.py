"""Offline suite smoke using an independent tiny SQLite fixture (0 model calls)."""
from __future__ import annotations

import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path

from evaluation.v3_recovery_challenge import ROOT, load_challenge_suite


def main() -> int:
    cases, suite_sha = load_challenge_suite()
    assert len(cases) == 9 and len(suite_sha) == 64
    from app.v2_safe_sql import execute_safe_sql

    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "fixture.sqlite"
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE orders (order_id TEXT, order_status TEXT, order_purchase_timestamp TEXT, order_delivered_customer_date TEXT, order_estimated_delivery_date TEXT)")
            conn.executemany("INSERT INTO orders VALUES(?,?,?,?,?)", [
                ("1", "delivered", "2017-02-10", "2017-02-16", "2017-02-15"),
                ("2", "delivered", "2017-02-12", "2017-02-13", "2017-02-15"),
                ("3", "delivered", "2017-03-10", "2017-03-13", "2017-03-13"),
                ("4", "canceled", "2017-02-10", None, None),
            ])
        c06 = (ROOT / "benchmarks/v3_stage3bc_gold/C06.sql").read_text(encoding="utf-8")
        executed = execute_safe_sql(c06, db)
        assert executed.get("status") == "ok", executed.get("error")
        assert executed["rows"] == [
            {"purchase_month": "2017-02", "valid_delivered_orders": 2, "late_orders": 1},
            {"purchase_month": "2017-03", "valid_delivered_orders": 1, "late_orders": 0},
        ], executed
        unsafe = execute_safe_sql("SELECT order_id FROM orders", db)
        assert unsafe.get("status") == "error", unsafe
        print("PASS 冻结挑战题集与 C06 Gold：真实 V2 安全执行器 + 合成小数据库")
        print("PASS 原始订单标识符无法直接导出；0 DeepSeek 调用，不修改真实 Olist 数据库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
