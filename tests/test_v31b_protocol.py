"""V3.1B/B2: offline and deterministic protocol tests (no API, Olist, model)."""
import json

import pandas as pd
import pytest

from scripts.v31b_protocol import (
    B2_V1, FEATURE_COLUMNS, CohortSpec, Protocol, audit_protocol,
    build_retrospective_cohort, build_snapshot_cohort, main,
    prepare_historical, synthetic_fixture,
)


def test_frozen_temporal_boundaries():
    assert B2_V1.train.label_asof == "2018-05-01"
    assert B2_V1.validation.purchase_end == "2018-06-01"
    assert B2_V1.validation.label_asof == B2_V1.test.purchase_start == "2018-07-01"
    assert B2_V1.test.label_asof == "2018-09-01"


def test_fixture_counts_gap_and_inclusion():
    df = synthetic_fixture()
    report = audit_protocol(df)
    assert report["input_rows"] == 7
    assert report["unassigned_rows_including_gap_and_future"] == 1
    train = report["cohorts"]["train"]
    val = report["cohorts"]["validation"]
    test = report["cohorts"]["test"]
    assert (train["purchase_rows"], train["labeled_rows"], train["pending_rows"]) == (2, 1, 1)
    assert (val["purchase_rows"], val["labeled_rows"], val["pending_rows"]) == (2, 1, 1)
    assert (test["purchase_rows"], test["labeled_rows"], test["pending_rows"]) == (2, 1, 1)
    assert (train["observed_positives"], val["observed_positives"], test["observed_positives"]) == (0, 0, 0)
    assert train["label_coverage_pct"] == 50.0


def test_exact_cutoff_delivery_is_pending_and_boundaries_are_half_open():
    df = synthetic_fixture()
    df.loc[df["order_id"] == "v_ok", "delivered_at"] = pd.Timestamp("2018-07-01")
    r = build_snapshot_cohort(df, B2_V1.validation)
    assert len(r.labeled) == 0
    assert set(r.pending.order_id) == {"v_ok", "v_pending"}
    # May 1 belongs to validation, July 1 belongs to test.
    assert "v_ok" not in set(build_snapshot_cohort(df, B2_V1.train).labeled.order_id)
    assert "test_ok" in set(build_snapshot_cohort(df, B2_V1.test).labeled.order_id)


def test_no_future_labels_or_delivery_dates_in_pending_and_labeled():
    df = synthetic_fixture()
    for spec in (B2_V1.train, B2_V1.validation, B2_V1.test):
        r = build_snapshot_cohort(df, spec)
        assert "is_late" not in r.pending.columns
        assert "delivered_at" not in r.pending.columns
        assert "order_delivered_customer_date" not in r.pending.columns
        assert "order_estimated_delivery_date" not in r.pending.columns
        assert set(r.labeled.columns) == {"order_id", "purchase_at", "is_late", *FEATURE_COLUMNS}
        assert r.labeled.order_id.is_unique
        assert r.pending.order_id.is_unique
        assert not set(r.labeled.order_id) & set(r.pending.order_id)
    assert all(v not in json.dumps(audit_protocol(df)) for v in ("t_ok", "v_pending", "test_ok"))


def test_retrospective_has_final_labels_but_snapshot_does_not():
    df = synthetic_fixture()
    retro = build_retrospective_cohort(df, B2_V1.validation)
    snap = build_snapshot_cohort(df, B2_V1.validation)
    assert len(retro) == 2
    assert len(snap.labeled) == 1
    assert "is_late" in retro.columns
    assert "is_late" not in snap.pending.columns


def test_reject_future_validation_and_overlapping_windows():
    with pytest.raises(ValueError, match="label_asof cannot precede"):
        CohortSpec("impossible", "2018-05-01", "2018-06-01", "2018-05-31")
    with pytest.raises(ValueError, match="validation labels would not be available"):
        Protocol(
            B2_V1.train,
            CohortSpec("val", "2018-05-01", "2018-06-01", "2018-07-02"),
            B2_V1.test,
        )
    with pytest.raises(ValueError, match="overlap"):
        Protocol(
            B2_V1.train,
            CohortSpec("val", "2018-04-15", "2018-06-01", "2018-07-01"),
            B2_V1.test,
        )
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        CohortSpec("wrong", None, "2018-5-1", "2018-07-01")


def test_label_and_join_validation_fail_closed():
    df = synthetic_fixture()
    feature_cols = ["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]
    delivery_cols = ["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]
    features = df[feature_cols].copy()
    delivery = df[delivery_cols].copy()
    dup = pd.concat([features, features.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicate"):
        prepare_historical(dup, delivery)
    with pytest.raises(ValueError, match="no matching"):
        prepare_historical(features, delivery.iloc[1:])
    corrupt = features.copy()
    corrupt.loc[0, "is_late"] = 1 - int(corrupt.loc[0, "is_late"])
    with pytest.raises(ValueError, match="disagrees"):
        prepare_historical(corrupt, delivery)
    bad = features.copy()
    bad.loc[0, "order_purchase_timestamp"] = "not-a-date"
    with pytest.raises(ValueError, match="invalid datetimes"):
        prepare_historical(bad, delivery)


def test_empty_cohort_no_division_by_zero():
    df = synthetic_fixture()
    result = build_snapshot_cohort(df, CohortSpec("empty", "2017-11-01", "2017-12-01", "2018-01-01"))
    assert result.report["purchase_rows"] == 0
    assert result.report["label_coverage_pct"] is None
    assert result.report["observed_positive_rate"] is None


def test_cli_synthetic_fixture_does_not_touch_project_model(tmp_path):
    out = tmp_path / "b2_protocol.json"
    assert main(["--fixture", "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["data_source"] == "synthetic_fixture"
    assert report["source_scope"].startswith("eventually_delivered")
    assert "test" in report["cohorts"]
    assert main(["--data-dir", str(tmp_path / "missing"), "--out", str(tmp_path / "bad.json")]) == 1
    assert not (tmp_path / "bad.json").exists()
