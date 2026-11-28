"""B3B offline tests: no Olist files, July scoring, or network dependency."""
import json
from pathlib import Path

import numpy as np
import pytest

from scripts.v31b_freeze_selection import (
    EXPECTED_MODELS, freeze_from_sources, paired_top10_bootstrap,
    verify_b3a_report, main,
)
from scripts.v31b_compare_models import (
    _input_hashes, compare_on_protocol, save_candidates, synthetic_fixture,
)
from scripts.v31b_protocol import FEATURE_COLUMNS, SCOPE


def make_environment(tmp_path):
    df = synthetic_fixture()
    data_dir = tmp_path / "sql"
    data_dir.mkdir()
    feat_cols = ["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]
    del_cols = ["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]
    df[feat_cols].to_csv(data_dir / "11_order_features.csv", index=False)
    df[del_cols].to_csv(data_dir / "09_delivery_risk_labels.csv", index=False)
    report, models = compare_on_protocol(df, bootstrap=5)
    report["source_type"] = "historical_export_csv"
    report["source_sha256"] = _input_hashes(data_dir)
    report_file = tmp_path / "validation.json"
    report_file.write_text(json.dumps(report), encoding="utf-8")
    model_dir = tmp_path / "models"
    save_candidates(models, report, model_dir)
    return data_dir, report_file, model_dir


def test_paired_top10_output_and_reproducibility():
    y = np.array([1, 0] * 100)
    p_lr = np.linspace(0.9, 0.1, len(y))
    p_hgb = p_lr[::-1]
    a = paired_top10_bootstrap(y, p_lr, p_hgb, repeats=30, seed=123)
    assert a == paired_top10_bootstrap(y, p_lr, p_hgb, repeats=30, seed=123)
    assert a["valid_repetitions"] == 30
    assert a["hgb_minus_lr_precision"]["ci95"] is not None
    assert a["hgb_minus_lr_recall"]["ci95"] is not None


@pytest.mark.parametrize("repeats", [-1, 0, 5001])
def test_bootstrap_invalid_repeat(repeats):
    with pytest.raises(ValueError, match="bootstrap repetitions"):
        paired_top10_bootstrap([0, 1]*5, np.arange(10)/10, np.arange(10)/10,
                               repeats=repeats)


def test_report_and_manifest_validation(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    report = json.loads(rep_file.read_text())
    manifest = json.loads((model_dir / "delivery_risk_v31b_b3a_manifest.json").read_text())
    assert verify_b3a_report(report, manifest, data_dir=data_dir) == _input_hashes(data_dir)
    report["source_type"] = "synthetic"
    with pytest.raises(ValueError, match="real historical"):
        verify_b3a_report(report, manifest, data_dir=data_dir)


def test_csv_hash_mismatch_rejected(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    path = data_dir / "11_order_features.csv"
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError, match="hashes disagree"):
        freeze_from_sources(data_dir=data_dir, validation_report=rep_file,
                            candidate_dir=model_dir, bootstrap=5)


def test_candidate_hashes_and_metrics_lock(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    result = freeze_from_sources(data_dir=data_dir, validation_report=rep_file,
                                 candidate_dir=model_dir, bootstrap=5)
    assert result["phase"] == "frozen_validation_decision_test_not_scored"
    assert result["july_test_scored"] is False
    assert result["selected_model"] in EXPECTED_MODELS
    assert result["selection_objective"]["objective_declared_after_reviewing_B3A_validation"] is True
    assert set(result["artifacts"]["candidate_model_sha256"]) == {"LR", "HGB"}
    assert result["validation_metrics"]["LR"]["rows"] == 160
    assert result["validation_metrics"]["HGB"]["rows"] == 160


def test_cannot_freeze_with_tampered_candidate_manifest(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    path = model_dir / "delivery_risk_v31b_b3a_manifest.json"
    manifest = json.loads(path.read_text())
    manifest["feature_names"] = ["bad"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="protocol/features mismatch"):
        freeze_from_sources(data_dir=data_dir, validation_report=rep_file,
                            candidate_dir=model_dir, bootstrap=5)


def test_cannot_freeze_with_tampered_metric(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    report = json.loads(rep_file.read_text())
    report["metrics"]["LR"]["ap"] = 0.999
    rep_file.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="disagrees with original validation"):
        freeze_from_sources(data_dir=data_dir, validation_report=rep_file,
                            candidate_dir=model_dir, bootstrap=5)


def test_cli_creates_lock_once_without_test_scoring(tmp_path, capsys):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    out = tmp_path / "frozen.json"
    argv = ["--data-dir", str(data_dir), "--validation-report", str(rep_file),
            "--candidate-dir", str(model_dir), "--bootstrap", "5", "--out", str(out)]
    assert main(argv) == 0
    lock = json.loads(out.read_text())
    assert lock["july_test_scored"] is False
    assert "test" not in lock["validation_metrics"]
    assert main(argv) == 1
    assert "refusing to overwrite existing lock" in capsys.readouterr().out


def test_source_scope_mismatch_rejected(tmp_path):
    data_dir, rep_file, model_dir = make_environment(tmp_path)
    r = json.loads(rep_file.read_text())
    r["source_scope"] = "all_new_orders"
    rep_file.write_text(json.dumps(r))
    with pytest.raises(ValueError, match="real historical"):
        freeze_from_sources(data_dir=data_dir, validation_report=rep_file,
                            candidate_dir=model_dir, bootstrap=5)
