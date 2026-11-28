"""DataPilot V3.1B/B3B: validation-only Top-10% selection and immutable artifact lock.

Reads B3A validation report, its locally saved LR/HGB candidates, and the
historical CSVs. Scores *May validation only*, never the July test cohort.

Usage:
 python -m scripts.v31b_freeze_selection --data-dir reports/sql \
   --validation-report reports/v31b/b3a_validation.json \
   --candidate-dir models --bootstrap 800 \
   --out reports/v31b/b3b_frozen_selection.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from scripts.v31b_protocol import (
    B2_V1, FEATURE_COLUMNS, SCOPE, build_snapshot_cohort, load_historical_csv,
)
from scripts.v31b_compare_models import _input_hashes, score_metrics, _checked_labels, _checked_scores

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "reports" / "v31b" / "b3b_frozen_selection.json"
EXPECTED_MODELS = {
    "LR": "delivery_risk_v31b_b3a_lr.joblib",
    "HGB": "delivery_risk_v31b_b3a_hgb.joblib",
}
MANIFEST = "delivery_risk_v31b_b3a_manifest.json"
SEED = 20261129


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError(f"expected JSON object: {path}")
    return obj


def verify_b3a_report(report: dict, manifest: dict, *, data_dir: Path) -> dict:
    """Reject synthetic or mismatched artifacts before unpickling any model."""
    if report.get("version") != "v31b-b3a-v1" or report.get("phase") != "validation_only_no_test_label_scoring":
        raise ValueError("unexpected B3A report version or phase")
    if report.get("source_type") != "historical_export_csv" or report.get("source_scope") != SCOPE:
        raise ValueError("only real historical-export validation report may be frozen")
    if report.get("frozen_protocol") != "B2_V1" or report.get("feature_names") != list(FEATURE_COLUMNS):
        raise ValueError("B3A report protocol/features mismatch")
    if report.get("decision_status") != "NOT_SELECTED_VALIDATE_BEFORE_TEST":
        raise ValueError("B3A report was not in undecided state")
    if not isinstance(report.get("metrics"), dict) or set(report["metrics"]) != set(EXPECTED_MODELS):
        raise ValueError("exactly LR and HGB metrics required")
    if manifest.get("model_release") != "experimental_v31b_b3a_not_deployed":
        raise ValueError("unexpected candidate manifest")
    if manifest.get("phase") != report["phase"] or manifest.get("calibrated") is not False or manifest.get("test_scored") is not False:
        raise ValueError("candidate manifest status mismatch")
    if manifest.get("models") != EXPECTED_MODELS:
        raise ValueError("candidate model names mismatch")
    if manifest.get("feature_names") != report["feature_names"] or manifest.get("protocol") != report["protocol_boundaries"]:
        raise ValueError("candidate model protocol/features mismatch")
    for key in ("train", "validation"):
        if manifest.get(f"{key}ing_counts" if key == "train" else "validation_counts") != report["sample_counts"][key]:
            raise ValueError("candidate manifest sample counts mismatch")
    hashes = _input_hashes(data_dir)
    if report.get("source_sha256") != hashes or manifest.get("source_sha256") != hashes:
        raise ValueError("validation report, model manifest and current CSV hashes disagree")
    return hashes


def _top_k(y: np.ndarray, p: np.ndarray, frac: float = 0.1) -> tuple[float, float, int]:
    k = max(1, math.ceil(len(y) * frac))
    idx = np.argsort(-p, kind="stable")[:k]
    found = int(y[idx].sum())
    return found / k, found / int(y.sum()), found


def paired_top10_bootstrap(y, lr, hgb, *, repeats: int = 800, seed: int = SEED) -> dict:
    """Paired row bootstrap, conditional on fixed fitted model scores."""
    y = _checked_labels(y)
    lr = _checked_scores(lr, len(y))
    hgb = _checked_scores(hgb, len(y))
    if not 1 <= repeats <= 5000:
        raise ValueError("bootstrap repetitions must be in [1,5000]")
    rng = np.random.default_rng(seed)
    precisions, recalls = [], []
    skipped = 0
    for _ in range(repeats):
        ix = rng.integers(0, len(y), size=len(y))
        yy = y[ix]
        if yy.sum() == 0 or yy.sum() == len(yy):
            skipped += 1
            continue
        pl, rl, _ = _top_k(yy, lr[ix])
        ph, rh, _ = _top_k(yy, hgb[ix])
        precisions.append(ph - pl)
        recalls.append(rh - rl)
    if not precisions:
        raise ValueError("no valid paired bootstrap draws")
    def interval(a):
        return [float(v) for v in np.quantile(a, [0.025, 0.975])]
    pl, rl, fl = _top_k(y, lr)
    ph, rh, fh = _top_k(y, hgb)
    return {
        "method": "paired_row_bootstrap_top10_fixed_models_percentile_95pc",
        "seed": seed,
        "requested_repetitions": repeats,
        "valid_repetitions": repeats - skipped,
        "skipped_single_class": skipped,
        "lr_captured_positives": fl,
        "hgb_captured_positives": fh,
        "hgb_minus_lr_precision": {"point": ph-pl, "ci95": interval(precisions)},
        "hgb_minus_lr_recall": {"point": rh-rl, "ci95": interval(recalls)},
    }


def freeze_from_sources(*, data_dir: Path, validation_report: Path, candidate_dir: Path,
                        bootstrap: int = 800, seed: int = SEED) -> dict:
    report, manifest = read_json(validation_report), read_json(candidate_dir / MANIFEST)
    input_hashes = verify_b3a_report(report, manifest, data_dir=data_dir)
    # joblib.load is only safe for trusted models we created locally, never remote/untrusted files.
    models = {}
    model_hashes = {}
    for name, filename in EXPECTED_MODELS.items():
        path = candidate_dir / filename
        model_hashes[name] = digest(path)
        models[name] = joblib.load(path)
        if not hasattr(models[name], "predict_proba"):
            raise ValueError("candidate model lacks predict_proba")
    df = load_historical_csv(data_dir)
    val = build_snapshot_cohort(df, B2_V1.validation)
    if val.report != report["sample_counts"]["validation"]:
        raise ValueError("validation cohort counts differ from frozen B3A report")
    y = _checked_labels(val.labeled["is_late"].to_numpy())
    scores, rechecked = {}, {}
    for name, model in models.items():
        prob = model.predict_proba(val.labeled[list(FEATURE_COLUMNS)])[:, 1]
        scores[name] = _checked_scores(prob, len(y))
        rechecked[name] = score_metrics(y, scores[name])
        old = report["metrics"][name]
        for metric in ("ap", "roc_auc", "brier_score"):
            if not np.isclose(rechecked[name][metric], old[metric], rtol=0, atol=1e-9):
                raise ValueError(f"saved {name} model disagrees with original validation {metric}")
        for key in ("top_5pct", "top_10pct"):
            if rechecked[name]["top_k"][key]["positive_rows"] != old["top_k"][key]["positive_rows"]:
                raise ValueError(f"saved {name} model disagrees with original validation {key}")
    paired_ci = paired_top10_bootstrap(y, scores["LR"], scores["HGB"], repeats=bootstrap, seed=seed)
    # Fixed decision rule: business review capacity 10%, secondary AP, guardrail ROC-AUC > 0.5.
    eligible = [name for name in ("LR", "HGB") if rechecked[name]["roc_auc"] > .5]
    if not eligible:
        raise ValueError("no model passes the validation ROC-AUC > 0.5 guardrail")
    winner = max(eligible, key=lambda name: (
        rechecked[name]["top_k"]["top_10pct"]["positive_rows"],
        rechecked[name]["ap"], rechecked[name]["roc_auc"],
    ))
    return {
        "version": "v31b-b3b-v1",
        "phase": "frozen_validation_decision_test_not_scored",
        "status": "EXPLORATORY_RESEARCH_CANDIDATE_NOT_DEPLOYED",
        "frozen_protocol": "B2_V1",
        "feature_names": list(FEATURE_COLUMNS),
        "evaluation_population": SCOPE,
        "source_type": "historical_export_csv",
        "selection_objective": {
            "primary": "maximize_captured_late_orders_among_top_10pct_validation_orders",
            "secondary_tie_breakers": ["average_precision", "roc_auc"],
            "guardrail": "validation_roc_auc > 0.5",
            "objective_declared_after_reviewing_B3A_validation": True,
            "business_assumption": "human_review_budget_at_most_10_percent_of_evaluated_orders",
            "not_inferential_evidence_of_model_superiority": True,
        },
        "selected_model": winner,
        "validation_counts": val.report,
        "validation_metrics": rechecked,
        "paired_top10_bootstrap": paired_ci,
        "artifacts": {
            "validation_report_file": validation_report.name,
            "validation_report_sha256": digest(validation_report),
            "candidate_manifest_file": MANIFEST,
            "candidate_manifest_sha256": digest(candidate_dir / MANIFEST),
            "candidate_model_filenames": EXPECTED_MODELS,
            "candidate_model_sha256": model_hashes,
            "input_csv_sha256": input_hashes,
        },
        "limitations": [
            "Selection objective chosen after inspection of validation results (exploratory)",
            "Top-10 paired CI is conditional on these fixed fitted models and this validation period",
            "No independent test or deployment success has been established",
            "July test period was examined in earlier project iterations; not a never-seen blind holdout",
            "Historical CSV population excludes orders never eventually delivered",
            "Training/validation label availability is a historical proxy, not a real as-of snapshot",
            "Model scores remain uncalibrated; no automatic production deployment",
        ],
        "july_test_scored": False,
        "created_utc": datetime.now(timezone.utc).isoformat(),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--validation-report", type=Path, required=True)
    p.add_argument("--candidate-dir", type=Path, default=ROOT / "models")
    p.add_argument("--bootstrap", type=int, default=800)
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)
    try:
        if args.out.exists():
            raise FileExistsError(f"refusing to overwrite existing lock: {args.out}")
        result = freeze_from_sources(data_dir=args.data_dir, validation_report=args.validation_report,
                                     candidate_dir=args.candidate_dir, bootstrap=args.bootstrap, seed=args.seed)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        print("B3B selection frozen:", result["selected_model"])
        print("Objective:", result["selection_objective"]["primary"])
        ci = result["paired_top10_bootstrap"]
        print("Top10 captured positives LR / HGB:", ci["lr_captured_positives"], "/", ci["hgb_captured_positives"])
        print("Top10 HGB-LR precision difference:", ci["hgb_minus_lr_precision"])
        print("Top10 HGB-LR recall difference:", ci["hgb_minus_lr_recall"])
        print("July test evaluated:", result["july_test_scored"])
        print("Frozen lock:", args.out.resolve())
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
        print(f"B3B stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
