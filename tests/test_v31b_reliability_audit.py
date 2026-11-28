"""B4A retrospective reliability tests with tiny synthetic fixtures; no APIs or Olist."""
from __future__ import annotations

import json
import shutil

import numpy as np
import pytest

from scripts.v31b_compare_models import _input_hashes, compare_on_protocol, save_candidates, synthetic_fixture
from scripts.v31b_evaluate_forward import evaluate_frozen_forward
from scripts.v31b_freeze_selection import freeze_from_sources
from scripts.v31b_protocol import FEATURE_COLUMNS
from scripts.v31b_reliability_audit import (
    _check_prior_metrics, build_audit, main, reliability_bins,
)


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("b4a")
    datadir = folder / "sql"
    datadir.mkdir()
    data = synthetic_fixture()
    data.loc[data["order_id"] == "test_0", "order_delivered_customer_date"] = "2018-09-01"
    data.loc[data["order_id"] == "test_0", "is_late"] = 1
    data[["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]].to_csv(
        datadir / "11_order_features.csv", index=False,
    )
    data[["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]].to_csv(
        datadir / "09_delivery_risk_labels.csv", index=False,
    )
    validation, models = compare_on_protocol(data, bootstrap=5)
    validation["source_type"] = "historical_export_csv"
    validation["source_sha256"] = _input_hashes(datadir)
    valpath = folder / "b3a_validation.json"
    valpath.write_text(json.dumps(validation), encoding="utf-8")
    modeldir = folder / "models"
    save_candidates(models, validation, modeldir)
    lock = freeze_from_sources(
        data_dir=datadir, validation_report=valpath, candidate_dir=modeldir, bootstrap=5,
    )
    lockpath = folder / "b3b_frozen_selection.json"
    lockpath.write_text(json.dumps(lock), encoding="utf-8")
    args = {
        "data_dir": datadir, "validation_report": valpath,
        "frozen_lock": lockpath, "candidate_dir": modeldir,
    }
    july = evaluate_frozen_forward(**args, bootstrap=5)
    july_path = folder / "b3c_july_forward.json"
    july_path.write_text(json.dumps(july), encoding="utf-8")
    return {**args, "forward_report": july_path}


def copied(inputs, tmp_path):
    datadir = tmp_path / "sql"
    models = tmp_path / "models"
    shutil.copytree(inputs["data_dir"], datadir)
    shutil.copytree(inputs["candidate_dir"], models)
    paths = {}
    for key in ("validation_report", "frozen_lock", "forward_report"):
        dest = tmp_path / inputs[key].name
        shutil.copyfile(inputs[key], dest)
        paths[key] = dest
    return {"data_dir": datadir, "candidate_dir": models, **paths}


def test_equal_count_calibration_bins_have_no_missing_rows():
    y = [0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 1]
    p = [.1] * len(y)
    result = reliability_bins(y, p, n_bins=5)
    assert sum(g["rows"] for g in result["bins"]) == 11
    assert sum(g["positives"] for g in result["bins"]) == sum(y)
    assert result["bins_used"] == 5
    assert result["ece"] >= 0


def test_perfect_predictions_have_zero_ece():
    r = reliability_bins([0, 0, 1, 1], [0, 0, 1, 1], n_bins=2)
    assert r["ece"] == 0.0


@pytest.mark.parametrize("prob", [[0.2, np.nan], [0.2, 1.2], [0.2]])
def test_invalid_scores_rejected(prob):
    with pytest.raises(ValueError, match="invalid score vector"):
        reliability_bins([0, 1], prob)


@pytest.mark.parametrize("bins", [0, 1, 21, 2.5])
def test_invalid_n_bins_rejected(bins):
    with pytest.raises(ValueError, match="n_bins"):
        reliability_bins([0, 1, 0, 1], [.1, .9, .2, .8], n_bins=bins)


def test_lock_matches_and_no_fit(inputs):
    report = build_audit(**inputs)
    assert report["phase"] == "posthoc_descriptive_reliability_audit_no_refit"
    assert report["model_refitted"] is False
    assert report["probability_calibrator_fitted"] is False
    assert report["selection_changed_after_test"] is False
    assert report["selected_model_locked"] == json.loads(inputs["frozen_lock"].read_text())["selected_model"]
    assert report["cohorts"]["july_forward"]["population"]["pending_rows"] == 1
    assert report["cohorts"]["july_forward"]["population"]["labeled_rows"] == 99
    for segment in report["cohorts"].values():
        for m in ("LR", "HGB"):
            assert segment["models"][m]["frozen_metrics_reproduced"] is True


def test_no_order_ids_or_pending_labels_in_json(inputs):
    content = json.dumps(build_audit(**inputs))
    assert '"order_id"' not in content
    assert "test_pending" not in content
    assert "test_0" not in content


def test_reject_forward_report_modified_metrics(inputs, tmp_path):
    kwargs = copied(inputs, tmp_path)
    report = json.loads(kwargs["forward_report"].read_text())
    report["test_metrics"]["HGB"]["roc_auc"] = 0.98765
    kwargs["forward_report"].write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="july_forward HGB frozen metric mismatch"):
        build_audit(**kwargs)


def test_reject_forward_report_modified_lock_digest(inputs, tmp_path):
    kwargs = copied(inputs, tmp_path)
    report = json.loads(kwargs["forward_report"].read_text())
    report["immutable_input_provenance"]["b3b_lock_sha256"] = "f" * 64
    kwargs["forward_report"].write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="B3C lock hash mismatch"):
        build_audit(**kwargs)


def test_detects_modified_csv_before_model_load(inputs, tmp_path):
    kwargs = copied(inputs, tmp_path)
    with (kwargs["data_dir"] / "11_order_features.csv").open("a", encoding="utf-8") as f:
        f.write("\n")
    with pytest.raises(ValueError, match="hashes disagree|CSV hash mismatch"):
        build_audit(**kwargs)


def test_test_mutation_does_not_reselect_model(inputs, tmp_path):
    kwargs = copied(inputs, tmp_path)
    july = json.loads(kwargs["forward_report"].read_text())
    july["selected_model_locked"] = "HGB" if july["selected_model_locked"] == "LR" else "LR"
    kwargs["forward_report"].write_text(json.dumps(july), encoding="utf-8")
    with pytest.raises(ValueError, match="conflicts with frozen lock"):
        build_audit(**kwargs)


def test_cli_nonoverwrite_and_never_changes_models(inputs, tmp_path, capsys):
    out = tmp_path / "audit.json"
    before = {path.name: path.read_bytes() for path in inputs["candidate_dir"].iterdir()}
    argv = ["--data-dir", str(inputs["data_dir"]),
            "--validation-report", str(inputs["validation_report"]),
            "--frozen-lock", str(inputs["frozen_lock"]),
            "--forward-report", str(inputs["forward_report"]),
            "--candidate-dir", str(inputs["candidate_dir"]),
            "--out", str(out)]
    assert main(argv) == 0
    assert json.loads(out.read_text())["model_refitted"] is False
    assert main(argv) == 1
    assert "refusing to overwrite" in capsys.readouterr().out
    assert {path.name: path.read_bytes() for path in inputs["candidate_dir"].iterdir()} == before
