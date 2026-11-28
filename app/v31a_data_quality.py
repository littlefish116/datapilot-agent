"""V3.1A Stage 4: read-only quality audit for Olist business data.

Records observable anomalies and affected existing-report input rows.
Does not mutate the DB, silently clean data, change business SQL, or invoke LLMs.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

VALID_STATES = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)?\Z")
REQUIRED_COLUMNS = {
    "orders": {"order_id", "customer_id", "order_status", "order_purchase_timestamp",
               "order_delivered_customer_date", "order_estimated_delivery_date"},
    "customers": {"customer_id", "customer_state"},
    "order_items": {"order_id", "order_item_id", "price"},
}


def strict_date_valid(value: Any) -> bool:
    """Validate a known Olist ISO-like date/timestamp without rollover.

    This deliberately does not accept arbitrary timezone, locale or date formats.
    """
    if not isinstance(value, str) or not _DATE_TIME.fullmatch(value):
        return False
    try:
        if len(value) == 10:
            datetime.strptime(value, "%Y-%m-%d")
        else:
            datetime.fromisoformat(value.replace(" ", "T", 1))
        return True
    except ValueError:
        return False


def validate_schema(conn: sqlite3.Connection) -> None:
    """Explicitly stop if the expected analytical schema is unavailable."""
    for table, required in REQUIRED_COLUMNS.items():
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        missing = sorted(required - cols)
        if missing:
            raise ValueError(f"Required table/columns unavailable: {table}: {', '.join(missing)}")


def _issue(code: str, count: int, denominator: int, *, severity: str,
           meaning: str, disposition: str) -> dict:
    return {
        "code": code,
        "count": count,
        "denominator": denominator,
        "rate_pct": round(count * 100 / denominator, 3) if denominator else None,
        "severity": severity,
        "meaning": meaning,
        "disposition": disposition,
    }


def audit_connection(conn: sqlite3.Connection) -> dict:
    """Audit known Olist tables; does not claim data are correct in general."""
    validate_schema(conn)
    counts = {
        "orders": 0, "delivered_orders": 0,
        "missing_purchase_time": 0, "invalid_purchase_time": 0,
        "delivered_missing_actual_date": 0, "delivered_invalid_actual_date": 0,
        "delivered_missing_estimated_date": 0, "delivered_invalid_estimated_date": 0,
        "monthly_sql_eligible": 0, "monthly_sql_eligible_invalid_purchase": 0,
        "monthly_sql_eligible_invalid_calendar_date": 0,
        "monthly_sql_eligible_invalid_any": 0,
        "customers": 0, "invalid_customer_state": 0,
        "delivered_orders_with_invalid_customer_state": 0,
        "order_items": 0, "negative_price_items": 0,
        "missing_price_items": 0, "nonfinite_or_nonnumeric_price_items": 0,
    }
    # Each delivered order belongs to exactly one SQL eligibility bucket.
    # This mirrors sql/queries/03_monthly_late_delivery.sql, whose purchase
    # condition is only IS NOT NULL; strictly invalid, non-NULL purchase dates
    # may still be included (tracked by the existing strict-date counters).
    sql_coverage_reasons = {
        "included": 0,
        "missing_purchase": 0,
        "missing_actual": 0,
        "invalid_actual": 0,
        "missing_estimated": 0,
        "invalid_estimated": 0,
    }
    # The DATE() projections reproduce the eligibility test used by
    # sql/queries/03_monthly_late_delivery.sql. Strict checks are separate.
    sql = """SELECT order_status, order_purchase_timestamp,
                    order_delivered_customer_date, order_estimated_delivery_date,
                    DATE(order_delivered_customer_date), DATE(order_estimated_delivery_date)
             FROM orders"""
    for status, purchase, actual, estimated, sql_actual, sql_estimated in conn.execute(sql):
        counts["orders"] += 1
        purchase_valid = strict_date_valid(purchase)
        if purchase is None or (isinstance(purchase, str) and not purchase.strip()):
            counts["missing_purchase_time"] += 1
        elif not purchase_valid:
            counts["invalid_purchase_time"] += 1
        if status != "delivered":
            continue
        counts["delivered_orders"] += 1
        actual_valid = strict_date_valid(actual)
        estimated_valid = strict_date_valid(estimated)
        if actual is None or (isinstance(actual, str) and not actual.strip()):
            counts["delivered_missing_actual_date"] += 1
        elif not actual_valid:
            counts["delivered_invalid_actual_date"] += 1
        if estimated is None or (isinstance(estimated, str) and not estimated.strip()):
            counts["delivered_missing_estimated_date"] += 1
        elif not estimated_valid:
            counts["delivered_invalid_estimated_date"] += 1
        # Exclusive exclusion reasons are assigned in the same precedence
        # as the SQL predicate: purchase NULL, actual DATE NULL, estimated DATE NULL.
        # Empty date strings count as missing for the quality report, while a
        # nonempty string that DATE() cannot parse counts as invalid.
        if purchase is None:
            reason = "missing_purchase"
        elif sql_actual is None:
            reason = ("missing_actual" if actual is None or
                      (isinstance(actual, str) and not actual.strip())
                      else "invalid_actual")
        elif sql_estimated is None:
            reason = ("missing_estimated" if estimated is None or
                      (isinstance(estimated, str) and not estimated.strip())
                      else "invalid_estimated")
        else:
            reason = "included"
        sql_coverage_reasons[reason] += 1

        # Existing monthly SQL requires purchase IS NOT NULL (not DATE(purchase) valid).
        if reason == "included":
            counts["monthly_sql_eligible"] += 1
            if not purchase_valid:
                counts["monthly_sql_eligible_invalid_purchase"] += 1
            if not actual_valid or not estimated_valid:
                counts["monthly_sql_eligible_invalid_calendar_date"] += 1
            if not (purchase_valid and actual_valid and estimated_valid):
                counts["monthly_sql_eligible_invalid_any"] += 1

    for (state,) in conn.execute("SELECT customer_state FROM customers"):
        counts["customers"] += 1
        if state not in VALID_STATES:
            counts["invalid_customer_state"] += 1

    placeholders = ",".join("?" for _ in VALID_STATES)
    counts["delivered_orders_with_invalid_customer_state"] = conn.execute(
        f"""SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id=c.customer_id
             WHERE o.order_status='delivered'
               AND (c.customer_state IS NULL OR c.customer_state NOT IN ({placeholders}))""",
        tuple(sorted(VALID_STATES)),
    ).fetchone()[0]

    for (price,) in conn.execute("SELECT price FROM order_items"):
        counts["order_items"] += 1
        if price is None:
            counts["missing_price_items"] += 1
        elif isinstance(price, bool) or not isinstance(price, (float, int)) or not math.isfinite(price):
            counts["nonfinite_or_nonnumeric_price_items"] += 1
        elif price < 0:
            counts["negative_price_items"] += 1

    duplicate_orders = conn.execute(
        "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM orders"
    ).fetchone()[0]
    counts["duplicate_order_ids"] = duplicate_orders
    issues = [
        _issue("INVALID_PURCHASE_TIME", counts["invalid_purchase_time"], counts["orders"],
               severity="warning", meaning="Nonempty purchase timestamp cannot be parsed as a strict ISO-like date",
               disposition="Review source data; do not silently drop orders"),
        _issue("MISSING_PURCHASE_TIME", counts["missing_purchase_time"], counts["orders"],
               severity="warning", meaning="Purchase timestamp missing or blank",
               disposition="Flag the absent value before monthly grouping"),
        _issue("INVALID_CUSTOMER_STATE", counts["invalid_customer_state"], counts["customers"],
               severity="warning", meaning="Customer state not in 27 Brazilian state/DF codes",
               disposition="Keep the record and flag potential contamination of state ranking"),
        _issue("MISSING_DELIVERED_ACTUAL_DATE", counts["delivered_missing_actual_date"], counts["delivered_orders"],
               severity="warning", meaning="Delivered order is missing its actual delivery date (NULL or blank)",
               disposition="Keep the order; exclude from the late-rate denominator if SQLite DATE() is NULL; disclose coverage"),
        _issue("INVALID_DELIVERED_ACTUAL_DATE", counts["delivered_invalid_actual_date"], counts["delivered_orders"],
               severity="warning", meaning="Delivered order has a nonempty, invalid actual delivery date",
               disposition="Check exclusion from the late-rate denominator"),
        _issue("MISSING_DELIVERED_ESTIMATED_DATE", counts["delivered_missing_estimated_date"], counts["delivered_orders"],
               severity="warning", meaning="Delivered order is missing its estimated delivery date (NULL or blank)",
               disposition="Keep the order; exclude from the late-rate denominator if SQLite DATE() is NULL; disclose coverage"),
        _issue("INVALID_DELIVERED_ESTIMATED_DATE", counts["delivered_invalid_estimated_date"], counts["delivered_orders"],
               severity="warning", meaning="Delivered order has a nonempty, invalid estimated date",
               disposition="Check exclusion from the late-rate denominator"),
        _issue("NEGATIVE_ITEM_PRICE", counts["negative_price_items"], counts["order_items"],
               severity="review", meaning="Order item price is negative",
               disposition="Determine whether adjustment/refund semantics exist; do not auto-correct"),
        _issue("NONFINITE_OR_NONNUMERIC_PRICE", counts["nonfinite_or_nonnumeric_price_items"], counts["order_items"],
               severity="warning", meaning="Price is not a finite numeric value",
               disposition="Quarantine from financial aggregations only after approving a data policy"),
        _issue("DUPLICATE_ORDER_ID", duplicate_orders, counts["orders"],
               severity="warning", meaning="Duplicate order_id; typically impossible under the tracked primary key",
               disposition="Investigate import/schema rather than masking duplicates"),
    ]
    return {
        "version": "v31a-quality-audit-2",
        "mode": "read_only_data_quality_audit",
        "counts": counts,
        "issues": issues,
        "metric_impacts": {
            "monthly_late_delivery": {
                "delivered_orders": counts["delivered_orders"],
                "sql_eligible_rows": counts["monthly_sql_eligible"],
                "excluded_from_sql_rows": counts["delivered_orders"] - counts["monthly_sql_eligible"],
                "sql_sample_coverage_pct": (round(100 * counts["monthly_sql_eligible"] /
                                                  counts["delivered_orders"], 4)
                                            if counts["delivered_orders"] else None),
                "exclusive_sql_reasons": sql_coverage_reasons,
                "coverage_note": ("Exclusive buckets explain the current SQL denominator; "
                                  "the purchase field is checked for NULL only. "
                                  "Strictly invalid but SQL-parseable dates may remain eligible."),
                "sql_eligible_rows": counts["monthly_sql_eligible"],
                "included_invalid_purchase_time_rows": counts["monthly_sql_eligible_invalid_purchase"],
                "included_invalid_actual_or_estimated_date_rows": counts["monthly_sql_eligible_invalid_calendar_date"],
                "included_any_strictly_invalid_date_rows": counts["monthly_sql_eligible_invalid_any"],
                "note": "Potential denominator/month-bucket contamination, not a recomputed late rate. Overlaps are deduplicated in included_any_strictly_invalid_date_rows.",
            },
            "top_states": {
                "delivered_orders_joining_invalid_customer_state": counts["delivered_orders_with_invalid_customer_state"],
                "note": "Only counts affected joined delivered orders; ranking impact depends on other groups and LIMIT 10.",
            },
            "top_categories": {
                "negative_price_item_rows": counts["negative_price_items"],
                "note": "Review business meaning before excluding negative amounts; no financial totals recomputed.",
            },
        },
        "limitations": [
            "Audit is non-destructive; no business SQL or dataset records are changed.",
            "Only known quality rules are checked; absence of issues does not prove data correctness.",
            "Strict date validator accepts ISO-like Olist dates only; different source formats need a deliberate policy.",
            "Counts of issues can overlap and should not be added as unique bad rows.",
            "This is data-level auditing, not a live Agent or ML validation.",
        ],
    }


def audit_file_readonly(path: str | Path) -> dict:
    db = Path(path).expanduser().resolve()
    if not db.is_file():
        raise FileNotFoundError(f"SQLite database not found: {db}")
    uri = db.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
        conn.execute("PRAGMA query_only=ON")
        return audit_connection(conn)
