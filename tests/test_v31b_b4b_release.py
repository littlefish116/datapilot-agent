"""V3.1B/B4B warning-cleanup regression checks; no Olist data or model training."""
from __future__ import annotations

import warnings

import pandas as pd

from scripts.v31b_compare_models import synthetic_fixture
from scripts.v31b_protocol import B2_V1, build_snapshot_cohort


def test_synthetic_fixture_has_no_numpy_generic_timedelta_deprecation():
    # Narrow failure condition.  Do not suppress unrelated dependency warnings.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error", category=DeprecationWarning,
            message=r".*generic.*unit.*NumPy timedelta.*",
        )
        frame = synthetic_fixture()
    assert len(frame) == 520
    assert frame["order_id"].is_unique


def test_synthetic_fixture_dates_and_labels_unchanged():
    frame = synthetic_fixture()
    first = frame.set_index("order_id").loc["train_0"]
    assert first["purchase_at"] == pd.Timestamp("2018-01-01")
    assert first["delivered_at"] == pd.Timestamp("2018-01-08")
    assert first["estimated_at"] == pd.Timestamp("2018-01-12")
    assert first["is_late"] == 0
    assert set(frame["is_late"].unique()) == {0, 1}


def test_fixture_snapshot_counts_unchanged():
    frame = synthetic_fixture()
    for spec, expected_labeled in (
        (B2_V1.train, 240),
        (B2_V1.validation, 160),
    ):
        cohort = build_snapshot_cohort(frame, spec)
        assert len(cohort.labeled) == expected_labeled
        assert len(cohort.pending) == 0
    test_cohort = build_snapshot_cohort(frame, B2_V1.test)
    assert len(test_cohort.labeled) == 100
