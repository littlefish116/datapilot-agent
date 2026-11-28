"""B4A: post-freeze descriptive reliability and temporal score-shift audit.

Does NOT fit/calibrate models, select another model, or change thresholds.
Rechecks B3B hashes and B3A/B3C score metrics before publishing a new JSON.
July outcomes were previously viewed: this is a post-hoc diagnostic, NOT a blind test.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import brier_score_loss

from scripts.v31b_compare_models import _checked_labels, _checked_scores, score_metrics
from scripts.v31b_evaluate_forward import verify_frozen_inputs
from scripts.v31b_freeze_selection import EXPECTED_MODELS, digest, read_json
from scripts.v31b_protocol import B2_V1, FEATURE_COLUMNS, build_snapshot_cohort, load_historical_csv

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "reports" / "v31b" / "b4a_reliability_audit.json"


def reliability_bins(y, scores, n_bins: int = 10) -> dict:
    """Equal-count risk-score bins, deterministic even with tied scores.

    The ECE is a descriptive, bin-dependent statistic, not a calibration guarantee.
    """
    y = _checked_labels(y)
    p = _checked_scores(scores, len(y))
    if not isinstance(n_bins, int) or not 2 <= n_bins <= 20:
        raise ValueError("n_bins must be between 2 and 20")
    n = len(y)
    count = min(n_bins, n)
    order = np.argsort(p, kind="stable")
    slices = np.array_split(order, count)
    groups = []
    ece = 0.0
    for i, ix in enumerate(slices, 1):
        avg_score = float(p[ix].mean())
        rate = float(y[ix].mean())
        gap = abs(avg_score - rate)
        ece += len(ix) / n * gap
        groups.append({
            "bin": i, "rows": int(len(ix)), "positives": int(y[ix].sum()),
            "mean_score": avg_score, "observed_rate": rate,
            "abs_gap": float(gap),
        })
    return {
        "method": "equal_count_score_bins_posthoc_descriptive",
        "bins_requested": n_bins,
        "bins_used": count,
        "ece": float(ece),
        "mean_score": float(p.mean()),
        "observed_rate": float(y.mean()),
        "mean_score_minus_observed_rate": float(p.mean() - y.mean()),
        "score_percentiles": {
            str(k): float(np.quantile(p, q))
            for k, q in (("p10", .10), ("p50", .50), ("p90", .90), ("p99", .99))
        },
        "bins": groups,
    }


def _check_prior_metrics(observed: dict, recorded: dict, *, name: str, cohort: str) -> None:
    """Reject inconsistent or modified upstream performance records."""
    for key in ("rows", "positives", "ap", "roc_auc", "brier_score"):
        if key not in recorded or not np.isclose(observed[key], recorded[key], rtol=0, atol=1e-9):
            raise ValueError(f"{cohort} {name} frozen metric mismatch: {key}")
    for key in ("top_5pct", "top_10pct"):
        for field in ("selected_rows", "positive_rows"):
            if observed["top_k"][key][field] != recorded.get("top_k", {}).get(key, {}).get(field):
                raise ValueError(f"{cohort} {name} frozen Top-K mismatch: {key}.{field}")


def _check_b3c_provenance(report: dict, lock: dict, frozen_lock: Path, data_dir: Path) -> None:
    if report.get("version") != "v31b-b3c-v1" or report.get("july_test_scored") is not True:
        raise ValueError("B3C evaluation report missing or invalid")
    if report.get("selection_changed_after_test") is not False:
        raise ValueError("B3C reports modified model choice")
    if report.get("selected_model_locked") != lock["selected_model"]:
        raise ValueError("B3C selected model conflicts with frozen lock")
    provenance = report.get("immutable_input_provenance") or {}
    if provenance.get("b3b_lock_sha256") != digest(frozen_lock):
        raise ValueError("B3C lock hash mismatch")
    if provenance.get("source_csv_sha256") != lock["artifacts"]["input_csv_sha256"]:
        raise ValueError("B3C CSV hash mismatch")
    if provenance.get("candidate_model_sha256") != lock["artifacts"]["candidate_model_sha256"]:
        raise ValueError("B3C model hash mismatch")
    if report.get("frozen_protocol") != "B2_V1":
        raise ValueError("B3C protocol mismatch")


def build_audit(*, data_dir: Path, validation_report: Path, frozen_lock: Path,
                forward_report: Path, candidate_dir: Path, n_bins: int = 10) -> dict:
    """Only side effects are reading verified local files and computing arrays."""
    lock = verify_frozen_inputs(data_dir=data_dir, validation_report=validation_report,
                                frozen_lock=frozen_lock, candidate_dir=candidate_dir)
    b3a = read_json(validation_report)
    b3c = read_json(forward_report)
    _check_b3c_provenance(b3c, lock, frozen_lock, data_dir)

    # Candidate bytes verified through the B3B lock before deserialization.
    models = {name: joblib.load(candidate_dir / filename)
              for name, filename in EXPECTED_MODELS.items()}
    df = load_historical_csv(data_dir)
    cohorts = {
        "may_validation": build_snapshot_cohort(df, B2_V1.validation),
        "july_forward": build_snapshot_cohort(df, B2_V1.test),
    }
    train = build_snapshot_cohort(df, B2_V1.train)
    reference = float(train.labeled["is_late"].mean())
    if not np.isclose(reference, b3a["sample_counts"]["train"]["observed_positive_rate"], atol=1e-6):
        raise ValueError("training prevalence mismatch")
    if cohorts["may_validation"].report != b3a["sample_counts"]["validation"]:
        raise ValueError("validation cohort changed")
    if cohorts["july_forward"].report != b3c["test_population"]:
        raise ValueError("forward cohort changed")

    audit = {}
    for cohort_name, cohort in cohorts.items():
        labeled = cohort.labeled
        y = _checked_labels(labeled["is_late"].to_numpy())
        features = labeled[list(FEATURE_COLUMNS)]
        cohort_out = {"population": cohort.report, "models": {}}
        recorded = b3a["metrics"] if cohort_name == "may_validation" else b3c["test_metrics"]
        for model_name, model in models.items():
            p = _checked_scores(model.predict_proba(features)[:, 1], len(y))
            metrics = score_metrics(y, p)
            _check_prior_metrics(metrics, recorded[model_name],
                                 name=model_name, cohort=cohort_name)
            bin_audit = reliability_bins(y, p, n_bins)
            ref_brier = float(brier_score_loss(y, np.full(len(y), reference)))
            cohort_out["models"][model_name] = {
                "frozen_metrics_reproduced": True,
                "brier_score": metrics["brier_score"],
                "training_prevalence_constant_reference": reference,
                "constant_reference_brier": ref_brier,
                "brier_skill_against_constant_training_prevalence": float(
                    1.0 - metrics["brier_score"] / ref_brier
                ) if ref_brier > 0 else None,
                "reliability": bin_audit,
            }
        audit[cohort_name] = cohort_out

    shifts = {}
    for name in EXPECTED_MODELS:
        may = audit["may_validation"]["models"][name]["reliability"]
        july = audit["july_forward"]["models"][name]["reliability"]
        shifts[name] = {
            "mean_score_july_minus_may": float(july["mean_score"] - may["mean_score"]),
            "observed_rate_july_minus_may": float(july["observed_rate"] - may["observed_rate"]),
            "p90_score_july_minus_may": float(july["score_percentiles"]["p90"] - may["score_percentiles"]["p90"]),
            "brier_july_minus_may": float(
                audit["july_forward"]["models"][name]["brier_score"]
                - audit["may_validation"]["models"][name]["brier_score"]
            ),
        }
    return {
        "version": "v31b-b4a-v1",
        "phase": "posthoc_descriptive_reliability_audit_no_refit",
        "selected_model_locked": lock["selected_model"],
        "selection_changed_after_test": False,
        "model_refitted": False,
        "probability_calibrator_fitted": False,
        "test_previously_viewed": True,
        "frozen_protocol": "B2_V1",
        "cohorts": audit,
        "score_shift": shifts,
        "provenance": {
            "validation_report_sha256": digest(validation_report),
            "frozen_lock_sha256": digest(frozen_lock),
            "forward_report_sha256": digest(forward_report),
            "candidate_model_sha256": lock["artifacts"]["candidate_model_sha256"],
            "csv_sha256": lock["artifacts"]["input_csv_sha256"],
        },
        "limitations": [
            "Descriptive ECE depends on binning and is NOT proof of calibration",
            "Brier skill uses pre-specified May-1 known training prevalence constant, not July prevalence",
            "No probability calibrator was fitted or selected; no threshold or model selection was changed",
            "May-to-July score shifts are observational, not proof of concept drift",
            "July outcomes were reviewed in earlier project work; NOT a blind holdout",
            "Only eventually delivered orders are present in the historical feature export",
            "Pending outcomes are not scored; temporal snapshot is retrospective approximation",
            "One historical time window; not representative of prospective deployment",
            "No production-readiness or business cost benefit validated",
        ],
        "generated_utc": datetime.now(timezone.utc).isoformat(),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--validation-report", type=Path, required=True)
    p.add_argument("--frozen-lock", type=Path, required=True)
    p.add_argument("--forward-report", type=Path, required=True)
    p.add_argument("--candidate-dir", type=Path, default=ROOT / "models")
    p.add_argument("--bins", type=int, default=10)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)
    try:
        if args.out.exists():
            raise FileExistsError(f"refusing to overwrite existing B4A report: {args.out}")
        result = build_audit(
            data_dir=args.data_dir,
            validation_report=args.validation_report,
            frozen_lock=args.frozen_lock,
            forward_report=args.forward_report,
            candidate_dir=args.candidate_dir,
            n_bins=args.bins,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False, allow_nan=False)
        print("B4A read-only reliability audit; selected candidate:", result["selected_model_locked"])
        for cohort, report in result["cohorts"].items():
            print(f"{cohort}: labeled={report['population']['labeled_rows']}, "
                  f"pending={report['population']['pending_rows']}")
            for model, detail in report["models"].items():
                rel = detail["reliability"]
                print(f"  {model:3} Brier={detail['brier_score']:.6f}, "
                      f"Brier-skill-vs-train-prior={detail['brier_skill_against_constant_training_prevalence']:.4f}, "
                      f"mean-score={rel['mean_score']:.5f}, observed={rel['observed_rate']:.5f}, "
                      f"ECE={rel['ece']:.5f}")
        print("Selection changed:", result["selection_changed_after_test"])
        print("Report:", args.out.resolve())
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError) as exc:
        print(f"B4A stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
