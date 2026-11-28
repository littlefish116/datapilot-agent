"""Stage 5: SQL denominator coverage and missing-date audit contract (offline)."""
from __future__ import annotations

import json
from contextlib import closing

import pytest

from app.v31a_data_quality import audit_connection
from scripts.v31a_data_quality_report import make_fixture


def _monthly(report):
    return report["metric_impacts"]["monthly_late_delivery"]


def _issues(report):
    return {issue["code"]: issue for issue in report["issues"]}


def test_fixture_reports_missing_actual_and_sql_coverage():
    with closing(make_fixture()) as conn:
        report = audit_connection(conn)
    metric = _monthly(report)
    assert report["version"] == "v31a-quality-audit-2"
    assert metric["delivered_orders"] == 5
    assert metric["sql_eligible_rows"] == 3
    assert metric["excluded_from_sql_rows"] == 2
    assert metric["sql_sample_coverage_pct"] == 60.0
    assert metric["exclusive_sql_reasons"] == {
        "included": 3, "missing_purchase": 0, "missing_actual": 1,
        "invalid_actual": 1, "missing_estimated": 0, "invalid_estimated": 0,
    }
    assert _issues(report)["MISSING_DELIVERED_ACTUAL_DATE"]["count"] == 1
    assert _issues(report)["MISSING_DELIVERED_ACTUAL_DATE"]["severity"] == "warning"
    assert _issues(report)["MISSING_DELIVERED_ESTIMATED_DATE"]["count"] == 0
    assert sum(metric["exclusive_sql_reasons"].values()) == metric["delivered_orders"]


def test_exclusive_reasons_follow_existing_sql_instead_of_strict_date_policy():
    with closing(make_fixture()) as conn:
        conn.executemany("""INSERT INTO orders
            (order_id,customer_id,order_status,order_purchase_timestamp,
             order_delivered_customer_date,order_estimated_delivery_date)
            VALUES (?,?,?,?,?,?)""", [
            ("m_purchase", "c_sp", "delivered", None, None, None),
            ("m_estimate", "c_sp", "delivered", "2018-03-01", "2018-03-03", None),
            ("i_estimate", "c_sp", "delivered", "2018-03-01", "2018-03-03", "not-a-date"),
            ("blank_actual", "c_sp", "delivered", "2018-03-01", "", "2018-03-05"),
            ("blank_purchase", "c_sp", "delivered", "", "2018-03-03", "2018-03-05"),
        ])
        conn.commit()
        report = audit_connection(conn)
        actual_sql_eligible = conn.execute("""SELECT COUNT(*) FROM orders
            WHERE order_status='delivered'
              AND order_purchase_timestamp IS NOT NULL
              AND DATE(order_delivered_customer_date) IS NOT NULL
              AND DATE(order_estimated_delivery_date) IS NOT NULL""").fetchone()[0]
    metric = _monthly(report)
    assert metric["delivered_orders"] == 10
    assert metric["sql_eligible_rows"] == actual_sql_eligible == 4
    assert metric["excluded_from_sql_rows"] == 6
    assert metric["exclusive_sql_reasons"] == {
        "included": 4, "missing_purchase": 1, "missing_actual": 2,
        "invalid_actual": 1, "missing_estimated": 1, "invalid_estimated": 1,
    }
    assert sum(metric["exclusive_sql_reasons"].values()) == 10
    # Missing-date issues can overlap other missing fields; the exclusion buckets cannot.
    assert _issues(report)["MISSING_DELIVERED_ACTUAL_DATE"]["count"] == 3
    assert _issues(report)["MISSING_DELIVERED_ESTIMATED_DATE"]["count"] == 2
    assert report["counts"]["monthly_sql_eligible_invalid_purchase"] == 2


def test_zero_delivered_yields_no_division_by_zero():
    with closing(make_fixture()) as conn:
        conn.execute("UPDATE orders SET order_status='canceled'")
        report = audit_connection(conn)
    metric = _monthly(report)
    assert metric["delivered_orders"] == 0
    assert metric["sql_eligible_rows"] == 0
    assert metric["excluded_from_sql_rows"] == 0
    assert metric["sql_sample_coverage_pct"] is None
    assert all(v == 0 for v in metric["exclusive_sql_reasons"].values())
    assert _issues(report)["MISSING_DELIVERED_ACTUAL_DATE"]["rate_pct"] is None


def test_report_does_not_expose_order_ids():
    with closing(make_fixture()) as conn:
        report = audit_connection(conn)
    output = json.dumps(report, ensure_ascii=False)
    assert "bad_purchase" not in output
    assert "missing_actual" in output


def test_installer_roundtrip_crlf_and_idempotence(tmp_path):
    from scripts import install_v31a_stage5 as mod
    updated = (mod.ROOT / "app" / "v31a_data_quality.py").read_text(encoding="utf-8")
    stage4 = updated
    for old, new in reversed(mod.PATCHES):
        assert stage4.count(new) == 1
        stage4 = stage4.replace(new, old, 1)
    assert mod._sha(stage4.encode("utf-8")) == mod.STAGE4_SHA
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    target = project / "app" / "v31a_data_quality.py"
    raw = stage4.encode("utf-8").replace(b"\n", b"\r\n")
    target.write_bytes(raw)
    assert "Installed" in mod.install(project)
    assert target.read_text(encoding="utf-8") == updated
    assert (project / "app" / "v31a_data_quality.py.before_v31a_stage5.bak").read_bytes() == raw
    assert "Already installed" in mod.install(project)


def test_installer_rejects_unknown_source_without_backup(tmp_path):
    from scripts import install_v31a_stage5 as mod
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    target = project / "app" / "v31a_data_quality.py"
    target.write_text("unrelated", encoding="utf-8")
    with pytest.raises(RuntimeError, match="fingerprint mismatch"):
        mod.install(project)
    assert target.read_text(encoding="utf-8") == "unrelated"
    assert not list((project / "app").glob("*.bak"))
