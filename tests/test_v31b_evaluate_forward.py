"""B3C offline tests using synthetic CSVs and fitted local toy models; no Olist/API."""
from __future__ import annotations

import json
import shutil

import pytest

from scripts.v31b_compare_models import (
    _input_hashes, compare_on_protocol, save_candidates, synthetic_fixture,
)
from scripts.v31b_protocol import FEATURE_COLUMNS
from scripts.v31b_freeze_selection import freeze_from_sources
from scripts.v31b_evaluate_forward import (
    evaluate_frozen_forward, main, verify_frozen_inputs,
)


@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    base = tmp_path_factory.mktemp("b3c")
    data_dir = base / "sql"
    data_dir.mkdir()
    df = synthetic_fixture()
    # One July order is eventually delivered on Sep 1: outcome unknown at test cutoff.
    df.loc[df["order_id"] == "test_0", "order_delivered_customer_date"] = "2018-09-01"
    df.loc[df["order_id"] == "test_0", "is_late"] = 1
    df[["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]].to_csv(
        data_dir / "11_order_features.csv", index=False)
    df[["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]].to_csv(
        data_dir / "09_delivery_risk_labels.csv", index=False)
    report, models = compare_on_protocol(df, bootstrap=5)
    report["source_type"] = "historical_export_csv"
    report["source_sha256"] = _input_hashes(data_dir)
    validation = base / "b3a_validation.json"
    validation.write_text(json.dumps(report), encoding="utf-8")
    candidate_dir = base / "models"
    save_candidates(models, report, candidate_dir)
    lock = freeze_from_sources(
        data_dir=data_dir, validation_report=validation, candidate_dir=candidate_dir, bootstrap=5)
    frozen = base / "b3b_frozen_selection.json"
    frozen.write_text(json.dumps(lock), encoding="utf-8")
    return {"data_dir": data_dir, "validation_report": validation,
            "candidate_dir": candidate_dir, "frozen_lock": frozen}


def make_copy(scenario, tmp_path):
    """Copy frozen inputs so corruption tests never alter shared test data."""
    shutil.copytree(scenario["data_dir"], tmp_path / "sql")
    shutil.copytree(scenario["candidate_dir"], tmp_path / "models")
    shutil.copyfile(scenario["validation_report"], tmp_path / "b3a_validation.json")
    shutil.copyfile(scenario["frozen_lock"], tmp_path / "b3b_frozen_selection.json")
    return {"data_dir": tmp_path / "sql", "candidate_dir": tmp_path / "models",
            "validation_report": tmp_path / "b3a_validation.json",
            "frozen_lock": tmp_path / "b3b_frozen_selection.json"}


def test_frozen_fixture_scores_both_models_without_reselection(scenario):
    result = evaluate_frozen_forward(**scenario, bootstrap=10)
    lock = json.loads(scenario["frozen_lock"].read_text())
    assert result["selected_model_locked"] == lock["selected_model"]
    assert result["selection_changed_after_test"] is False
    assert result["july_test_scored"] is True
    assert result["test_population"]["purchase_rows"] == 100
    assert result["test_population"]["labeled_rows"] == 99
    assert result["test_population"]["pending_rows"] == 1
    for key in ("LR", "HGB"):
        assert result["test_metrics"][key]["rows"] == 99
        assert result["test_metrics"][key]["ap_lift"] > 0
        assert result["test_metrics"][key]["top_k"]["top_10pct"]["selected_rows"] == 10


def test_fixed_seed_is_reproducible(scenario):
    first = evaluate_frozen_forward(**scenario, bootstrap=10, seed=33)
    again = evaluate_frozen_forward(**scenario, bootstrap=10, seed=33)
    for key in ("test_metrics", "paired_bootstrap_ap_auc", "paired_bootstrap_top10"):
        assert first[key] == again[key]


def test_no_order_ids_or_final_pending_labels_in_report(scenario):
    result = evaluate_frozen_forward(**scenario, bootstrap=5)
    raw = json.dumps(result)
    assert "test_pending" not in raw
    assert "test_ok" not in raw
    assert "order_id" not in raw


def test_cannot_substitute_a_different_selected_model(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    lock = json.loads(arg["frozen_lock"].read_text())
    lock["selected_model"] = "LR" if lock["selected_model"] == "HGB" else "HGB"
    arg["frozen_lock"].write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="selected model is inconsistent"):
        verify_frozen_inputs(**arg)


def test_rejects_report_changes(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    arg["validation_report"].write_text(arg["validation_report"].read_text() + "\n")
    with pytest.raises(ValueError, match="validation report hash mismatch"):
        verify_frozen_inputs(**arg)


def test_rejects_model_changes_before_load(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    m = arg["candidate_dir"] / "delivery_risk_v31b_b3a_hgb.joblib"
    m.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="HGB candidate model hash mismatch"):
        verify_frozen_inputs(**arg)


def test_rejects_csv_changes(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    p = arg["data_dir"] / "11_order_features.csv"
    p.write_text(p.read_text() + "\n")
    with pytest.raises(ValueError, match="hashes disagree|CSV hash mismatch"):
        verify_frozen_inputs(**arg)


def test_rejects_changed_protocol(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    lock = json.loads(arg["frozen_lock"].read_text())
    lock["frozen_protocol"] = "B2_V2"
    arg["frozen_lock"].write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="protocol/features mismatch"):
        verify_frozen_inputs(**arg)


def test_rejects_scored_before_freeze(scenario, tmp_path):
    arg = make_copy(scenario, tmp_path)
    lock = json.loads(arg["frozen_lock"].read_text())
    lock["july_test_scored"] = True
    arg["frozen_lock"].write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="unscored B3B selection lock"):
        verify_frozen_inputs(**arg)


@pytest.mark.parametrize("repeats", [0, -1, 5001])
def test_rejects_invalid_bootstrap(scenario, repeats):
    with pytest.raises(ValueError, match="bootstrap repetitions"):
        evaluate_frozen_forward(**scenario, bootstrap=repeats)


def test_cli_non_overwriting_and_does_not_mutate_candidates(scenario, tmp_path, capsys):
    out = tmp_path / "result.json"
    files = [scenario["frozen_lock"], scenario["validation_report"],
             *scenario["candidate_dir"].iterdir()]
    before = {p: p.read_bytes() for p in files}
    cli = ["--data-dir", str(scenario["data_dir"]),
           "--validation-report", str(scenario["validation_report"]),
           "--frozen-lock", str(scenario["frozen_lock"]),
           "--candidate-dir", str(scenario["candidate_dir"]),
           "--bootstrap", "5", "--out", str(out)]
    assert main(cli) == 0
    assert json.loads(out.read_text())["selection_changed_after_test"] is False
    assert main(cli) == 1
    assert "refusing to overwrite existing July report" in capsys.readouterr().out
    assert all(p.read_bytes() == original for p, original in before.items())
