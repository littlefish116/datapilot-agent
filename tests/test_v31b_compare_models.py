"""Offline, deterministic B3A checks. No Olist files, DeepSeek, or V3 API."""
from __future__ import annotations

import json
import numpy as np
import pandas as pd
import pytest

from scripts.v31b_protocol import B2_V1, FEATURE_COLUMNS, build_snapshot_cohort
from scripts.v31b_compare_models import (
    build_models, synthetic_fixture, score_metrics, bootstrap_validation,
    compare_on_protocol, save_candidates, main,
)


def test_model_families_use_frozen_five_checkout_features():
    models = build_models()
    assert set(models) == {"LR", "HGB"}
    assert tuple(FEATURE_COLUMNS) == (
        "purchase_month", "purchase_weekday", "item_count", "item_value", "customer_state"
    )
    assert models["HGB"].named_steps["classifier"].random_state == 42
    assert models["LR"].named_steps["classifier"].max_iter == 2000


def test_score_metrics_ap_baseline_and_top_k():
    y = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
    p = np.array([0.8, 0.1, 0.1, 0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1])
    m = score_metrics(y, p)
    assert m["positive_rate_random_ap_baseline"] == 0.2
    assert m["ap"] == 1.0 and m["roc_auc"] == 1.0
    assert m["top_k"]["top_10pct"]["selected_rows"] == 1
    assert m["top_k"]["top_10pct"]["precision"] == 1.0
    assert m["top_k"]["top_10pct"]["recall"] == 0.5
    assert m["top_k"]["top_10pct"]["precision_lift"] == 5.0


@pytest.mark.parametrize("y,p", [
    ([0, 0, 0], [0.1, 0.2, 0.3]),
    ([1, 1, 1], [0.1, 0.2, 0.3]),
    ([0, 1], [0.1, np.nan]),
    ([0, 1], [0.1, np.inf]),
    ([0, 1], [-0.1, 0.5]),
    ([0, 1], [0.5]),
])
def test_rejects_undefined_or_corrupt_metrics(y, p):
    with pytest.raises(ValueError):
        score_metrics(y, p)


def test_paired_bootstrap_deterministic_and_same_samples():
    y = np.array([0, 1] * 50)
    lr = np.linspace(.1, .8, len(y))
    hgb = np.linspace(.2, .9, len(y))
    a = bootstrap_validation(y, {"LR": lr, "HGB": hgb}, n_bootstrap=100, seed=7)
    b = bootstrap_validation(y, {"LR": lr, "HGB": hgb}, n_bootstrap=100, seed=7)
    assert a == b
    assert a["valid_repetitions"] == 100
    assert a["hgb_minus_lr"]["roc_auc"]["point_difference"] == pytest.approx(0)
    assert a["hgb_minus_lr"]["ap"]["ci95"] is not None


def test_b3a_uses_train_and_val_only(monkeypatch):
    df = synthetic_fixture()
    # Test orders have labels but B3A must not use them for any score/selection.
    report1, _ = compare_on_protocol(df, bootstrap=5)
    assert report1["phase"] == "validation_only_no_test_label_scoring"
    assert set(report1["sample_counts"]) == {"train", "validation"}
    assert set(report1["metrics"]) == {"LR", "HGB"}
    assert "test" not in json.dumps(report1["metrics"])
    # Corrupting *only* future test feature values cannot affect training or validation.
    future = df.copy()
    mask = future["purchase_at"].ge(pd.Timestamp("2018-07-01"))
    future.loc[mask, "item_value"] = 1e8
    future.loc[mask, "is_late"] = 1 - future.loc[mask, "is_late"]
    report2, _ = compare_on_protocol(future, bootstrap=5)
    assert report1["metrics"] == report2["metrics"]
    assert report1["paired_bootstrap"] == report2["paired_bootstrap"]


def test_candidates_are_opt_in_versioned_and_refuse_overwrite(tmp_path):
    df = synthetic_fixture()
    report, models = compare_on_protocol(df, bootstrap=0)
    paths = save_candidates(models, report, tmp_path)
    assert len(paths) == 3
    assert (tmp_path / "delivery_risk_v31b_b3a_lr.joblib").exists()
    assert (tmp_path / "delivery_risk_v31b_b3a_hgb.joblib").exists()
    manifest = json.loads((tmp_path / "delivery_risk_v31b_b3a_manifest.json").read_text(encoding="utf-8"))
    assert manifest["test_scored"] is False
    assert manifest["calibrated"] is False
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        save_candidates(models, report, tmp_path)
    assert not (tmp_path / "delivery_risk_hgb_v1.joblib").exists()


def test_cli_fixture_generates_report_without_candidate_files(tmp_path):
    out = tmp_path / "b3a.json"
    candidate = tmp_path / "models"
    assert main(["--fixture", "--bootstrap", "5", "--out", str(out),
                 "--candidate-dir", str(candidate)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["phase"] == "validation_only_no_test_label_scoring"
    assert report["source_type"] == "synthetic"
    assert report["sample_counts"]["train"]["labeled_rows"] == 240
    assert report["sample_counts"]["validation"]["labeled_rows"] == 160
    assert not candidate.exists()
    # Output path won't be overwritten by accident.
    assert main(["--fixture", "--bootstrap", "0", "--out", str(out)]) == 1


def test_snapshot_separates_pending_without_future_targets():
    cohort = build_snapshot_cohort(synthetic_fixture(), B2_V1.test)
    assert "is_late" not in cohort.pending.columns
    assert "order_delivered_customer_date" not in cohort.labeled.columns
    assert "order_estimated_delivery_date" not in cohort.labeled.columns


def test_bootstrap_validates_keys_and_limits():
    y = [0, 1, 0, 1]
    with pytest.raises(ValueError):
        bootstrap_validation(y, {"LR": np.array([0.1, .9, .2, .8])})
    with pytest.raises(ValueError):
        bootstrap_validation(y, {"LR": np.array([0.1, .9, .2, .8]),
                                 "HGB": np.array([0.2, .8, .1, .9])}, n_bootstrap=-1)
