"""Offline tests for V3.1A Stage 4 quality audit; no Olist data or network required."""
from contextlib import closing
import json
import sqlite3

import pytest

from app.v31a_data_quality import (
    audit_connection, audit_file_readonly, strict_date_valid, validate_schema,
)
from scripts.v31a_data_quality_report import SCHEMA, make_fixture, main


@pytest.mark.parametrize("value,valid", [
    ("2018-03-01", True), ("2018-03-01 10:00:00", True),
    ("2018-02-30", False), ("2018-02-29", False),
    ("2018-03-01 25:10:00", False), ("not-a-date", False),
    (None, False), (" 2018-03-01", False),
])
def test_strict_iso_dates(value, valid):
    assert strict_date_valid(value) is valid


def test_quality_fixture_counts_and_individual_metric_impacts():
    with closing(make_fixture()) as conn:
        report = audit_connection(conn)
    counts = report["counts"]
    assert counts["orders"] == 5
    assert counts["invalid_purchase_time"] == 1
    assert counts["invalid_customer_state"] == 1
    assert counts["delivered_missing_actual_date"] == 1
    assert counts["delivered_invalid_actual_date"] == 1
    assert counts["negative_price_items"] == 1
    assert report["metric_impacts"]["monthly_late_delivery"]["sql_eligible_rows"] == 3
    assert report["metric_impacts"]["monthly_late_delivery"]["included_invalid_purchase_time_rows"] == 1
    assert report["metric_impacts"]["top_states"]["delivered_orders_joining_invalid_customer_state"] == 1
    assert report["metric_impacts"]["top_categories"]["negative_price_item_rows"] == 1
    assert {r["code"]: r for r in report["issues"]}["NEGATIVE_ITEM_PRICE"]["severity"] == "review"
    # Report may name the order_id field in a rule, but should not expose record IDs.
    assert "bad_purchase" not in json.dumps(report, ensure_ascii=False)
    assert "bad_state" not in json.dumps(report, ensure_ascii=False)


def test_calendar_rollover_is_reported_not_silently_accepted():
    with closing(make_fixture()) as conn:
        conn.execute("UPDATE orders SET order_delivered_customer_date='2018-02-30' WHERE order_id='normal'")
        result = audit_connection(conn)
    assert result["counts"]["delivered_invalid_actual_date"] == 2
    # SQLite versions differ in DATE() rollover behavior. The audit must expose
    # any mismatch if SQLite accepts the invalid date for the monthly denominator.
    sql_accepted = result["counts"]["monthly_sql_eligible_invalid_calendar_date"]
    assert sql_accepted in (0, 1)


def test_unknown_schema_fails_closed():
    with closing(sqlite3.connect(":memory:")) as conn:
        with pytest.raises(ValueError, match="Required table/columns unavailable"):
            validate_schema(conn)


def test_invalid_state_null_and_lowercase_are_reported():
    with closing(make_fixture()) as conn:
        conn.execute("UPDATE customers SET customer_state=NULL WHERE customer_id='c_sp'")
        report = audit_connection(conn)
    assert report["counts"]["invalid_customer_state"] == 2
    assert report["counts"]["delivered_orders_with_invalid_customer_state"] == 5


def test_original_database_not_modified_when_readonly(tmp_path):
    path = tmp_path / "mini.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO customers (customer_id, customer_state) VALUES ('a','SP')")
        conn.commit()
    before = path.read_bytes()
    result = audit_file_readonly(path)
    assert result["counts"]["customers"] == 1
    assert path.read_bytes() == before
    with pytest.raises(FileNotFoundError):
        audit_file_readonly(tmp_path / "does_not_exist.db")
    assert not (tmp_path / "does_not_exist.db").exists()


def test_cli_fixture_emits_json(tmp_path):
    dest = tmp_path / "quality.json"
    assert main(["--fixture", "--out", str(dest)]) == 0
    obj = json.loads(dest.read_text(encoding="utf-8"))
    assert obj["source"] == "in_memory_synthetic_fixture"
    assert obj["counts"]["invalid_purchase_time"] == 1


def test_cli_missing_db_fails_no_report(tmp_path):
    dest = tmp_path / "no-report.json"
    assert main(["--db", str(tmp_path / "missing.db"), "--out", str(dest)]) == 1
    assert not dest.exists()
