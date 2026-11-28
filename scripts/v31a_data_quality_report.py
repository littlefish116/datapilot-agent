"""V3.1A Stage 4: opt-in read-only Olist data-quality report.

Examples:
  python -m scripts.v31a_data_quality_report --fixture
  python -m scripts.v31a_data_quality_report --db data/processed/olist.db
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from app.v31a_data_quality import audit_connection, audit_file_readonly

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "reports" / "v31a" / "data_quality_report.json"
SCHEMA = ROOT / "sql" / "schema.sql"


def make_fixture() -> sqlite3.Connection:
    """Small realistic fixture; never uses the real database."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO customers (customer_id,customer_state) VALUES (?,?)",
        [("c_sp", "SP"), ("c_invalid", "XX")],
    )
    conn.executemany(
        """INSERT INTO orders (order_id,customer_id,order_status,order_purchase_timestamp,
                               order_delivered_customer_date,order_estimated_delivery_date)
           VALUES (?,?,?,?,?,?)""",
        [
            ("normal", "c_sp", "delivered", "2018-03-01 10:00:00", "2018-03-03", "2018-03-05"),
            ("bad_purchase", "c_sp", "delivered", "not-a-timestamp", "2018-03-06", "2018-03-05"),
            ("bad_state", "c_invalid", "delivered", "2018-03-02 11:00:00", "2018-03-08", "2018-03-06"),
            ("bad_actual", "c_sp", "delivered", "2018-03-03 13:00:00", "not-a-date", "2018-03-05"),
            ("missing_actual", "c_sp", "delivered", "2018-03-04 11:00:00", None, "2018-03-06"),
        ],
    )
    conn.execute("INSERT INTO order_items (order_id,order_item_id,price) VALUES (?,?,?)",
                 ("normal", 1, -10.0))
    conn.commit()
    return conn


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Olist read-only data quality report")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--fixture", action="store_true", help="use isolated in-memory dirty-data example")
    target.add_argument("--db", type=Path, help="explicit local Olist SQLite file; opened read-only")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT,
                        help="JSON output; defaults to ignored reports/v31a/ directory")
    args = parser.parse_args(argv)
    try:
        if args.fixture:
            with closing(make_fixture()) as conn:
                report = audit_connection(conn)
            report["source"] = "in_memory_synthetic_fixture"
        else:
            report = audit_file_readonly(args.db)
            report["source"] = "explicit_local_readonly_db"
        dest = args.out.resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("SOURCE:", report["source"])
        print("METRIC IMPACTS:")
        print(json.dumps(report["metric_impacts"], ensure_ascii=False, indent=2))
        print("ISSUES:")
        for issue in report["issues"]:
            print(f"  {issue['severity']:7} {issue['code']:32} {issue['count']}")
        print("REPORT:", dest)
        return 0
    except (OSError, sqlite3.DatabaseError, ValueError) as exc:
        print(f"Audit stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
