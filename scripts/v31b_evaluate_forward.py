"""V3.1B/B3C: one-time time-forward July evaluation of B3B-frozen candidates.

No refitting, hyperparameter changes, threshold search, SQL write or API calls.
Scores ONLY July labeled-before-2018-09-01 eventually-delivered orders.
Reference LR score is contextual; frozen selected candidate NEVER changes.

Example:
 python -m scripts.v31b_evaluate_forward \
   --data-dir reports/sql --validation-report reports/v31b/b3a_validation.json \
   --frozen-lock reports/v31b/b3b_frozen_selection.json \
   --candidate-dir models --bootstrap 400 \
   --out reports/v31b/b3c_july_forward.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from scripts.v31b_protocol import (
    B2_V1, FEATURE_COLUMNS, SCOPE, build_snapshot_cohort, load_historical_csv,
)
from scripts.v31b_compare_models import (
    _checked_labels, _checked_scores, _input_hashes, score_metrics, bootstrap_validation,
)
from scripts.v31b_freeze_selection import (
    EXPECTED_MODELS, MANIFEST, SEED, digest, read_json,
    paired_top10_bootstrap, verify_b3a_report,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "reports" / "v31b" / "b3c_july_forward.json"


def verify_frozen_inputs(*, data_dir: Path, validation_report: Path,
                         frozen_lock: Path, candidate_dir: Path) -> dict:
    """Fail closed on mismatched lock/report/manifest/CSV/model bytes BEFORE scoring.

    A SHA-256 hash is a file-integrity check relative to locally trusted lock,
    not a digital signature or proof of model origin.
    """
    lock = read_json(frozen_lock)
    report = read_json(validation_report)
    manifest_path = candidate_dir / MANIFEST
    manifest = read_json(manifest_path)
    if (lock.get("version"), lock.get("phase"), lock.get("july_test_scored")) != (
        "v31b-b3b-v1", "frozen_validation_decision_test_not_scored", False
    ):
        raise ValueError("not an unscored B3B selection lock")
    if lock.get("status") != "EXPLORATORY_RESEARCH_CANDIDATE_NOT_DEPLOYED":
        raise ValueError("frozen candidate release status mismatch")
    if lock.get("frozen_protocol") != "B2_V1" or lock.get("feature_names") != list(FEATURE_COLUMNS):
        raise ValueError("frozen protocol/features mismatch")
    if lock.get("evaluation_population") != SCOPE or lock.get("source_type") != "historical_export_csv":
        raise ValueError("unexpected test population")
    objective = lock.get("selection_objective", {})
    if (objective.get("primary") != "maximize_captured_late_orders_among_top_10pct_validation_orders"
            or objective.get("guardrail") != "validation_roc_auc > 0.5"
            or objective.get("objective_declared_after_reviewing_B3A_validation") is not True):
        raise ValueError("frozen selection objective changed")
    artifacts = lock.get("artifacts", {})
    if artifacts.get("validation_report_file") != validation_report.name:
        raise ValueError("validation report filename mismatch")
    if artifacts.get("validation_report_sha256") != digest(validation_report):
        raise ValueError("validation report hash mismatch")
    if (artifacts.get("candidate_manifest_file") != MANIFEST
            or artifacts.get("candidate_manifest_sha256") != digest(manifest_path)):
        raise ValueError("candidate manifest hash mismatch")
    if artifacts.get("candidate_model_filenames") != EXPECTED_MODELS:
        raise ValueError("candidate model filenames mismatch")
    hashes = verify_b3a_report(report, manifest, data_dir=data_dir)
    if hashes != artifacts.get("input_csv_sha256") or hashes != _input_hashes(data_dir):
        raise ValueError("source CSV hash mismatch")
    if report.get("protocol_boundaries") != {
        "train": vars(B2_V1.train), "validation": vars(B2_V1.validation),
        "test": vars(B2_V1.test),
    }:
        raise ValueError("protocol boundary mismatch")
    if lock.get("validation_counts") != report["sample_counts"]["validation"]:
        raise ValueError("frozen validation counts mismatch")
    old_metrics = report.get("metrics", {})
    frozen_metrics = lock.get("validation_metrics", {})
    if set(frozen_metrics) != set(EXPECTED_MODELS):
        raise ValueError("invalid frozen validation metrics")
    for name in EXPECTED_MODELS:
        for metric in ("ap", "roc_auc", "brier_score"):
            if not np.isclose(frozen_metrics[name][metric], old_metrics[name][metric], atol=1e-9, rtol=0):
                raise ValueError("frozen validation metrics differ from B3A")
        for k in ("top_5pct", "top_10pct"):
            if frozen_metrics[name]["top_k"][k]["positive_rows"] != old_metrics[name]["top_k"][k]["positive_rows"]:
                raise ValueError("frozen Top-K metrics differ from B3A")
    eligible = [name for name in EXPECTED_MODELS if frozen_metrics[name]["roc_auc"] > .5]
    if not eligible:
        raise ValueError("no eligible frozen model")
    winner = max(eligible, key=lambda name: (
        frozen_metrics[name]["top_k"]["top_10pct"]["positive_rows"],
        frozen_metrics[name]["ap"], frozen_metrics[name]["roc_auc"],
    ))
    if lock.get("selected_model") != winner:
        raise ValueError("selected model is inconsistent with frozen decision")
    model_hashes = artifacts.get("candidate_model_sha256", {})
    if set(model_hashes) != set(EXPECTED_MODELS):
        raise ValueError("frozen model hashes incomplete")
    for name, filename in EXPECTED_MODELS.items():
        if digest(candidate_dir / filename) != model_hashes[name]:
            raise ValueError(f"{name} candidate model hash mismatch")
    return lock


def evaluate_frozen_forward(*, data_dir: Path, validation_report: Path,
                            frozen_lock: Path, candidate_dir: Path,
                            bootstrap: int = 400, seed: int = SEED) -> dict:
    if not 1 <= bootstrap <= 5000:
        raise ValueError("bootstrap repetitions must be in [1,5000]")
    lock = verify_frozen_inputs(data_dir=data_dir, validation_report=validation_report,
                                frozen_lock=frozen_lock, candidate_dir=candidate_dir)
    # Only trusted local joblib files are loaded, after verifying their frozen bytes.
    models = {name: joblib.load(candidate_dir / filename)
              for name, filename in EXPECTED_MODELS.items()}
    df = load_historical_csv(data_dir)
    cohort = build_snapshot_cohort(df, B2_V1.test)
    labeled = cohort.labeled
    y = _checked_labels(labeled["is_late"].to_numpy())
    features = labeled[list(FEATURE_COLUMNS)]
    scores = {
        name: _checked_scores(model.predict_proba(features)[:, 1], len(y))
        for name, model in models.items()
    }
    metrics = {name: score_metrics(y, p) for name, p in scores.items()}
    paired_auc_ap = bootstrap_validation(y, scores, n_bootstrap=bootstrap, seed=seed)
    paired_top10 = paired_top10_bootstrap(y, scores["LR"], scores["HGB"],
                                          repeats=bootstrap, seed=seed)
    chosen = lock["selected_model"]
    comparison = {
        "selected_model": chosen,
        "reference_model": "LR" if chosen == "HGB" else "HGB",
        "selected_validation_metrics": lock["validation_metrics"][chosen],
        "selected_july_metrics": metrics[chosen],
        "selected_ap_change_july_minus_may": float(metrics[chosen]["ap"] - lock["validation_metrics"][chosen]["ap"]),
        "selected_auc_change_july_minus_may": float(metrics[chosen]["roc_auc"] - lock["validation_metrics"][chosen]["roc_auc"]),
    }
    return {
        "version": "v31b-b3c-v1",
        "phase": "post_freeze_historical_time_forward_test_scored",
        "source_type": "historical_export_csv",
        "evaluation_population": SCOPE,
        "selected_model_locked": chosen,
        "selection_changed_after_test": False,
        "selected_model_release": "EXPERIMENTAL_NOT_DEPLOYED",
        "frozen_protocol": "B2_V1",
        "test_purchase_window": vars(B2_V1.test),
        "test_population": cohort.report,
        "test_metrics": metrics,
        "paired_bootstrap_ap_auc": paired_auc_ap,
        "paired_bootstrap_top10": paired_top10,
        "validation_to_test_diagnostic": comparison,
        "immutable_input_provenance": {
            "b3b_lock_file": frozen_lock.name,
            "b3b_lock_sha256": digest(frozen_lock),
            "candidate_model_sha256": lock["artifacts"]["candidate_model_sha256"],
            "source_csv_sha256": lock["artifacts"]["input_csv_sha256"],
        },
        "july_test_scored": True,
        "limitations": [
            "July outcomes were inspected in earlier project stages: NOT an untouched independent blind holdout",
            "This is one historical time-forward evaluation; no post-test model reselection permitted",
            "Original CSV includes only eventually delivered orders, not all checkouts",
            "Only test labels known strictly before 2018-09-01 enter metrics; pending outcomes are not treated as negatives",
            "Historical as-of eligibility is a retrospective proxy, not actual online snapshots",
            "Paired row-bootstrap conditional on fixed models and July cohort; temporal drift and retraining uncertainty excluded",
            "Top 10% reflects a hypothetical manual-review budget, not a cost-benefit validated intervention",
            "Model output remains uncalibrated; Brier score alone is not proof of probability calibration",
            "Not a production deployment or evidence of prospective performance",
        ],
        "generated_utc": datetime.now(timezone.utc).isoformat(),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--validation-report", type=Path, required=True)
    p.add_argument("--frozen-lock", type=Path, required=True)
    p.add_argument("--candidate-dir", type=Path, default=ROOT / "models")
    p.add_argument("--bootstrap", type=int, default=400)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)
    try:
        if args.out.exists():
            raise FileExistsError(f"refusing to overwrite existing July report: {args.out}")
        result = evaluate_frozen_forward(
            data_dir=args.data_dir, validation_report=args.validation_report,
            frozen_lock=args.frozen_lock, candidate_dir=args.candidate_dir,
            bootstrap=args.bootstrap, seed=args.seed,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
        test = result["test_population"]
        print("B3C time-forward evaluation; selected model remains:", result["selected_model_locked"])
        print("July cohort: purchase={purchase_rows}, labeled={labeled_rows}, pending={pending_rows}, coverage={label_coverage_pct}%".format(**test))
        print("July AP baseline:", round(result["test_metrics"][result["selected_model_locked"]]["positive_rate_random_ap_baseline"], 6))
        for name, m in result["test_metrics"].items():
            t = m["top_k"]["top_10pct"]
            print(f"{name:3} AP={m['ap']:.6f} AUC={m['roc_auc']:.6f} AP_lift={m['ap_lift']:.3f} "
                  f"Brier={m['brier_score']:.6f} Top10={t['positive_rows']}/{t['selected_rows']} "
                  f"precision={t['precision']:.6f} recall={t['recall']:.6f}")
        print("HGB-LR Top10 precision CI:", result["paired_bootstrap_top10"]["hgb_minus_lr_precision"])
        print("HGB-LR AP/AUC CI:", result["paired_bootstrap_ap_auc"]["hgb_minus_lr"])
        print("Selection changed after test:", result["selection_changed_after_test"])
        print("Test evaluated before in earlier project work: YES (not a blind holdout)")
        print("Saved:", args.out.resolve())
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
        print(f"B3C stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
