"""V3.1A Stage 3: offline dirty-data injection against tracked SQL queries.

Read project query files but run them ONLY on isolated SQLite :memory: fixtures.
Does not open Olist database, call an LLM, or modify production code.
"""
from __future__ import annotations

import json
from contextlib import closing
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SQL_DIR = ROOT / "sql" / "queries"
REPORT_PATHS = {
    "monthly": SQL_DIR / "03_monthly_late_delivery.sql",
    "states": SQL_DIR / "05_top_states.sql",
    "categories": SQL_DIR / "04_top_categories.sql",
}


def build_connection() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE orders (
            order_id TEXT PRIMARY KEY,
            customer_id TEXT,
            order_status TEXT,
            order_purchase_timestamp TEXT,
            order_delivered_customer_date TEXT,
            order_estimated_delivery_date TEXT
        );
        CREATE TABLE customers (
            customer_id TEXT PRIMARY KEY,
            customer_state TEXT
        );
        CREATE TABLE products (
            product_id TEXT PRIMARY KEY,
            product_category_name TEXT
        );
        CREATE TABLE category_translation (
            product_category_name TEXT PRIMARY KEY,
            product_category_name_english TEXT
        );
        CREATE TABLE order_items (
            order_id TEXT,
            order_item_id INTEGER,
            product_id TEXT,
            price REAL,
            PRIMARY KEY(order_id, order_item_id)
        );
        CREATE TABLE order_payments (
            order_id TEXT,
            payment_sequential INTEGER,
            payment_value REAL,
            PRIMARY KEY(order_id, payment_sequential)
        );
    """)
    return db


def add_order(db: sqlite3.Connection, oid: str, *, purchase: str | None = "2018-03-01 10:00:00",
              delivered: str | None = "2018-03-06", estimated: str | None = "2018-03-05",
              status: str = "delivered", customer: str = "c1") -> None:
    db.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)",
               (oid, customer, status, purchase, delivered, estimated))


def report(db: sqlite3.Connection, key: str) -> list[dict[str, Any]]:
    # Important: SQL read from repository, execution strictly on the in-memory db.
    sql = REPORT_PATHS[key].read_text(encoding="utf-8-sig")
    return [dict(row) for row in db.execute(sql)]


def _case(cid: str, category: str, result: str, explanation: str, observed: Any) -> dict:
    return {"id": cid, "category": category, "result": result,
            "explanation": explanation, "observed": observed}


def evaluate() -> list[dict]:
    for key, filename in REPORT_PATHS.items():
        if not filename.is_file():
            raise FileNotFoundError(f"Required tracked {key} SQL not found: {filename}")
    results = []

    with closing(build_connection()) as db:
        add_order(db, "late")
        add_order(db, "ontime", delivered="2018-03-03", estimated="2018-03-05")
        add_order(db, "cancelled", status="canceled")
        rows = report(db, "monthly")
        matched = (len(rows) == 1 and rows[0]["purchase_month"] == "2018-03"
                   and rows[0]["delivered_with_dates"] == 2
                   and rows[0]["late_orders"] == 1 and rows[0]["late_rate_pct"] == 50.0)
        results.append(_case("Q01", "baseline", "PASS" if matched else "GAP",
                             "正常延期率应为 1/2；取消订单不能进入分母", rows))

    with closing(build_connection()) as db:
        add_order(db, "good")
        add_order(db, "invalid_actual", delivered="not-a-date")
        rows = report(db, "monthly")
        ok = len(rows) == 1 and rows[0]["delivered_with_dates"] == 1
        results.append(_case("Q02", "date_validity", "PASS" if ok else "GAP",
                             "无效实际送达日期应排除在延期率分母外", rows))

    with closing(build_connection()) as db:
        add_order(db, "good")
        add_order(db, "invalid_estimated", estimated="not-a-date")
        rows = report(db, "monthly")
        ok = len(rows) == 1 and rows[0]["delivered_with_dates"] == 1
        results.append(_case("Q03", "date_validity", "PASS" if ok else "GAP",
                             "无效预计送达日期应排除在延期率分母外", rows))

    with closing(build_connection()) as db:
        add_order(db, "good")
        add_order(db, "missing_actual", delivered=None)
        add_order(db, "missing_estimated", estimated=None)
        rows = report(db, "monthly")
        ok = len(rows) == 1 and rows[0]["delivered_with_dates"] == 1
        results.append(_case("Q04", "missing_date", "PASS" if ok else "GAP",
                             "日期 NULL 不得误算为有效交付日期", rows))

    with closing(build_connection()) as db:
        add_order(db, "good")
        add_order(db, "bad_purchase", purchase="not-a-timestamp")
        rows = report(db, "monthly")
        invalid_buckets = [x for x in rows if x["purchase_month"] != "2018-03"]
        results.append(_case("Q05", "invalid_purchase_time", "GAP" if invalid_buckets else "PASS",
                             "按 SUBSTR 分组可能把非法购买时间误当月份；候选质量规则缺口", rows))

    with closing(build_connection()) as db:
        add_order(db, "duplicate")
        blocked = False
        try:
            add_order(db, "duplicate")
        except sqlite3.IntegrityError:
            blocked = True
        results.append(_case("Q06", "duplicate_pk", "PASS" if blocked else "GAP",
                             "该隔离样例有主键约束，应阻止重复订单ID；不代表真实导入已验证", blocked))

    with closing(build_connection()) as db:
        db.executemany("INSERT INTO customers VALUES (?,?)", [("c1", "SP"), ("c2", "XX")])
        add_order(db, "good", customer="c1")
        add_order(db, "bad_state", customer="c2")
        rows = report(db, "states")
        invalid = any(x["customer_state"] == "XX" for x in rows)
        results.append(_case("Q07", "invalid_state", "GAP" if invalid else "PASS",
                             "无效巴西州代码进入固定统计；建议质量审计提示，勿直接静默丢弃", rows))

    with closing(build_connection()) as db:
        db.execute("INSERT INTO products VALUES ('p1','beauty')")
        db.execute("INSERT INTO category_translation VALUES ('beauty','health_beauty')")
        add_order(db, "o1")
        db.execute("INSERT INTO order_items VALUES ('o1',1,'p1',-99.0)")
        rows = report(db, "categories")
        # Negative prices need an explicit business rule; neither auto-accept nor auto-exclude.
        results.append(_case("Q08", "negative_price", "REVIEW",
                             "负价格进入类别金额汇总；是否属于退款/脏数据需先定义业务规则", rows))

    with closing(build_connection()) as db:
        db.execute("INSERT INTO products VALUES ('p1','beauty')")
        db.execute("INSERT INTO category_translation VALUES ('beauty','health_beauty')")
        add_order(db, "o1")
        db.executemany("INSERT INTO order_items VALUES (?,?,?,?)",
                       [("o1", 1, "p1", 100.0), ("o1", 2, "p1", 50.0)])
        db.executemany("INSERT INTO order_payments VALUES (?,?,?)",
                       [("o1", 1, 80.0), ("o1", 2, 70.0)])
        rows = report(db, "categories")
        ok = (len(rows) == 1 and rows[0]["item_rows"] == 2
              and rows[0]["orders_containing_category"] == 1
              and rows[0]["delivered_item_value_brl"] == 150.0)
        results.append(_case("Q09", "join_fanout", "PASS" if ok else "GAP",
                             "双商品+双支付时类别金额不得按 items×payments 错误放大", rows))

    with closing(build_connection()) as db:
        db.execute("INSERT INTO products VALUES ('p_missing',NULL)")
        add_order(db, "o1")
        db.execute("INSERT INTO order_items VALUES ('o1',1,'p_missing',15.0)")
        rows = report(db, "categories")
        ok = len(rows) == 1 and rows[0]["category"] == "unknown"
        results.append(_case("Q10", "missing_category", "PASS" if ok else "GAP",
                             "缺失商品类别应进入 unknown 分组而非丢失金额", rows))

    return results


def main() -> int:
    cases = evaluate()
    counts = {name: sum(x["result"] == name for x in cases)
              for name in ("PASS", "GAP", "REVIEW")}
    payload = {"mode": "isolated_in_memory_sqlite", "live_db_access": False,
               "llm_calls": 0, "counts": counts, "cases": cases}
    dest = ROOT / "reports" / "v31a" / "data_quality_fixture.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    for item in cases:
        print(f"{item['id']}: {item['result']:6} {item['category']} - {item['explanation']}")
    print("SUMMARY:", json.dumps(counts, ensure_ascii=False))
    print("Report:", dest)
    return 0  # GAP means a candidate quality rule to investigate, not script failure.


if __name__ == "__main__":
    raise SystemExit(main())
