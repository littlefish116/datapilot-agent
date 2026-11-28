"""V3.1B/B3A: reproducible LR/HGB comparison, validation only.

Uses the frozen B2 chronology and the original five checkout-time features.
No test-outcome scoring, SQL writes, DeepSeek calls, or V3.0.0 model overwrite.

Examples:
  python -m scripts.v31b_compare_models --fixture --bootstrap 50
  python -m scripts.v31b_compare_models --data-dir reports/sql --bootstrap 400
  python -m scripts.v31b_compare_models --data-dir reports/sql --save-candidates
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, brier_score_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from scripts.v31b_protocol import (
    B2_V1, FEATURE_COLUMNS, SCOPE, build_snapshot_cohort, load_historical_csv,
    prepare_historical,
)

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports" / "v31b" / "b3a_validation.json"
CANDIDATE_DIR = ROOT / "models"
NUMERIC = ("purchase_month", "purchase_weekday", "item_count", "item_value")
CATEGORICAL = ("customer_state",)
SEED = 20261129


def build_models() -> dict[str, Pipeline]:
    """Prespecified baseline pipelines; no hyperparameter search."""
    lr_prep = ColumnTransformer([
        ("num", Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]), list(NUMERIC)),
        ("cat", Pipeline([
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore")),
        ]), list(CATEGORICAL)),
    ])
    hgb_prep = ColumnTransformer([
        ("num", SimpleImputer(strategy="median"), list(NUMERIC)),
        ("cat", Pipeline([
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]), list(CATEGORICAL)),
    ])
    return {
        "LR": Pipeline([
            ("preprocessor", lr_prep),
            ("classifier", LogisticRegression(max_iter=2000, random_state=42)),
        ]),
        "HGB": Pipeline([
            ("preprocessor", hgb_prep),
            ("classifier", HistGradientBoostingClassifier(
                max_iter=150, learning_rate=0.05, max_leaf_nodes=15,
                min_samples_leaf=50, l2_regularization=1.0,
                early_stopping=False, random_state=42,
            )),
        ]),
    }


def _checked_labels(y) -> np.ndarray:
    labels = np.asarray(y)
    if labels.ndim != 1 or len(labels) < 2 or not set(np.unique(labels)).issubset({0, 1}):
        raise ValueError("labels must be 1D binary 0/1 with at least 2 rows")
    if len(np.unique(labels)) < 2:
        raise ValueError("need both classes to compute ROC-AUC")
    return labels.astype(int)


def _checked_scores(scores, n) -> np.ndarray:
    x = np.asarray(scores, dtype=float)
    if x.shape != (n,) or not np.isfinite(x).all() or ((x < 0) | (x > 1)).any():
        raise ValueError("invalid score vector (shape, finite, [0,1])")
    return x


def score_metrics(y, prob: np.ndarray) -> dict:
    y = _checked_labels(y)
    prob = _checked_scores(prob, len(y))
    baseline = float(y.mean())
    output = {
        "rows": int(len(y)),
        "positives": int(y.sum()),
        "positive_rate_random_ap_baseline": baseline,
        "ap": float(average_precision_score(y, prob)),
        "roc_auc": float(roc_auc_score(y, prob)),
        "brier_score": float(brier_score_loss(y, prob)),
    }
    output["ap_lift"] = float(output["ap"] / baseline)
    output["top_k"] = {}
    order = np.argsort(-prob, kind="stable")
    for frac in (0.05, 0.10):
        k = max(1, math.ceil(frac * len(y)))
        found = int(y[order[:k]].sum())
        name = f"top_{int(frac * 100)}pct"
        output["top_k"][name] = {
            "selected_rows": k,
            "positive_rows": found,
            "precision": float(found / k),
            "recall": float(found / int(y.sum())),
            "precision_lift": float((found / k) / baseline),
        }
    return output


def bootstrap_validation(y, scores: dict[str, np.ndarray], *, n_bootstrap: int = 400,
                         seed: int = SEED) -> dict:
    """Paired row-bootstrap, conditional on fitted models; no train-time uncertainty."""
    y = _checked_labels(y)
    for score in scores.values():
        _checked_scores(score, len(y))
    if set(scores) != {"LR", "HGB"}:
        raise ValueError("exactly LR and HGB score vectors required")
    if not 0 <= n_bootstrap <= 10000:
        raise ValueError("bootstrap repetitions must be in [0,10000]")
    rng = np.random.default_rng(seed)
    reps = {m: {"ap": [], "roc_auc": []} for m in scores}
    diffs = {"ap": [], "roc_auc": []}
    skipped = 0
    for _ in range(n_bootstrap):
        ix = rng.integers(0, len(y), size=len(y))
        yy = y[ix]
        if len(np.unique(yy)) < 2:
            skipped += 1
            continue
        curr = {}
        for name, probs in scores.items():
            p = probs[ix]
            a = float(average_precision_score(yy, p))
            u = float(roc_auc_score(yy, p))
            reps[name]["ap"].append(a)
            reps[name]["roc_auc"].append(u)
            curr[name] = (a, u)
        diffs["ap"].append(curr["HGB"][0] - curr["LR"][0])
        diffs["roc_auc"].append(curr["HGB"][1] - curr["LR"][1])

    def ci(values) -> list[float] | None:
        return [float(x) for x in np.quantile(values, [0.025, 0.975])] if values else None

    point = {
        name: {
            "ap": float(average_precision_score(y, prob)),
            "roc_auc": float(roc_auc_score(y, prob)),
        }
        for name, prob in scores.items()
    }
    return {
        "method": "paired_row_bootstrap_percentile_95pc_fixed_fitted_models",
        "seed": seed, "requested_repetitions": n_bootstrap,
        "valid_repetitions": n_bootstrap - skipped, "skipped_single_class": skipped,
        "model_ci95": {m: {metric: ci(vals) for metric, vals in metrics.items()}
                       for m, metrics in reps.items()},
        "hgb_minus_lr": {
            metric: {
                "point_difference": point["HGB"][metric] - point["LR"][metric],
                "ci95": ci(diffs[metric]),
            }
            for metric in ("ap", "roc_auc")
        },
    }


def compare_on_protocol(df: pd.DataFrame, *, bootstrap: int = 400,
                        seed: int = SEED) -> tuple[dict, dict[str, Pipeline]]:
    """Train on B2 available train labels, score ONLY B2 available May labels."""
    tr = build_snapshot_cohort(df, B2_V1.train)
    va = build_snapshot_cohort(df, B2_V1.validation)
    train, val = tr.labeled, va.labeled
    if not set(train["order_id"]).isdisjoint(val["order_id"]):
        raise ValueError("train/validation order IDs overlap")
    y_train, y_val = _checked_labels(train["is_late"]), _checked_labels(val["is_late"])
    models = build_models()
    metrics, scores = {}, {}
    for name, model in models.items():
        model.fit(train[list(FEATURE_COLUMNS)], y_train)
        prob = model.predict_proba(val[list(FEATURE_COLUMNS)])[:, 1]
        scores[name] = _checked_scores(prob, len(y_val))
        metrics[name] = score_metrics(y_val, scores[name])
    ci = bootstrap_validation(y_val, scores, n_bootstrap=bootstrap, seed=seed)
    report = {
        "version": "v31b-b3a-v1", "phase": "validation_only_no_test_label_scoring",
        "source_scope": SCOPE, "prediction_point": "after_checkout",
        "frozen_protocol": "B2_V1",
        "protocol_boundaries": {
            "train": vars(B2_V1.train), "validation": vars(B2_V1.validation),
            "test": vars(B2_V1.test),
        },
        "feature_names": list(FEATURE_COLUMNS),
        "sample_counts": {"train": tr.report, "validation": va.report},
        "reference_legacy_hgb": {"validation_ap": 0.05941379105380433,
                                 "validation_roc_auc": 0.5592593827078194,
                                 "not_directly_comparable": "legacy evaluation contained May and June"},
        "metrics": metrics,
        "paired_bootstrap": ci,
        "decision_status": "NOT_SELECTED_VALIDATE_BEFORE_TEST",
        "notes": [
            "Both models see identical training/validation row IDs and five checkout features",
            "Test cohort labels are never used in training, metric computation or selection",
            "Validation excludes final outcomes not observed before July 1",
            "Historical source excludes orders never ultimately delivered",
            "Bootstrap CIs condition on fitted models, not retraining or temporal drift",
            "Uncalibrated risk scores; Brier score is diagnostic, not proof of calibration",
            "No hyperparameter tuning; test must remain sealed until validation decision frozen",
        ],
    }
    return report, models


def synthetic_fixture() -> pd.DataFrame:
    """Synthetic, modest-sized example with both labels for offline CLI checking."""
    records = []
    for group, n, start in (
        ("train", 240, pd.Timestamp("2018-01-01")),
        ("validation", 160, pd.Timestamp("2018-05-01")),
        ("gap", 20, pd.Timestamp("2018-06-01")),
        ("test", 100, pd.Timestamp("2018-07-01")),
    ):
        period = 100 if group == "train" else (31 if group in ("validation", "test") else 20)
        for i in range(n):
            day = start + timedelta(days=int(i % period))
            delay = 7 + (i % 11)
            promised = day + timedelta(days=int(11 + (i % 3)))
            delivered = day + timedelta(days=int(delay))
            records.append({
                "order_id": f"{group}_{i}",
                "order_purchase_timestamp": day.strftime("%Y-%m-%d"),
                "order_delivered_customer_date": delivered.strftime("%Y-%m-%d"),
                "order_estimated_delivery_date": promised.strftime("%Y-%m-%d"),
                "purchase_month": day.month,
                "purchase_weekday": (day.dayofweek + 1) % 7,
                "item_count": 1 + i % 4,
                "item_value": float(25 + (i % 23) * 13),
                "customer_state": "SP" if i % 2 else "RJ",
                "is_late": int(delivered.normalize() > promised.normalize()),
            })
    raw = pd.DataFrame.from_records(records)
    f = ["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]
    d = ["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]
    return prepare_historical(raw[f], raw[d])


def _input_hashes(data_dir: Path | None) -> dict:
    if data_dir is None:
        return {}
    names = ["11_order_features.csv", "09_delivery_risk_labels.csv"]
    def digest(path):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for part in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(part)
        return h.hexdigest()
    return {name: digest(data_dir / name) for name in names}


def save_candidates(models: dict[str, Pipeline], report: dict, dest: Path) -> list[str]:
    """Explicit opt-in: guard against replacing existing candidate artifacts."""
    names = {name: dest / f"delivery_risk_v31b_b3a_{name.lower()}.joblib"
             for name in ("LR", "HGB")}
    manifest = dest / "delivery_risk_v31b_b3a_manifest.json"
    if set(models) != set(names):
        raise ValueError("unexpected model keys")
    for path in [*names.values(), manifest]:
        if path.exists():
            raise FileExistsError(f"refusing to overwrite existing candidate: {path}")
    dest.mkdir(parents=True, exist_ok=True)
    # Reserve all filenames before serialization; best effort cleanup on error.
    created = []
    try:
        for name, path in names.items():
            with path.open("xb") as f:
                created.append(path)
                joblib.dump(models[name], f)
        artifact_manifest = {
            "model_release": "experimental_v31b_b3a_not_deployed",
            "phase": report["phase"],
            "feature_names": report["feature_names"],
            "protocol": report["protocol_boundaries"],
            "training_counts": report["sample_counts"]["train"],
            "validation_counts": report["sample_counts"]["validation"],
            "source_sha256": report.get("source_sha256", {}),
            "sklearn_version": sklearn.__version__,
            "models": {name: path.name for name, path in names.items()},
            "calibrated": False,
            "test_scored": False,
        }
        with manifest.open("x", encoding="utf-8") as f:
            created.append(manifest)
            json.dump(artifact_manifest, f, ensure_ascii=False, indent=2, allow_nan=False)
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return [str(p) for p in [*names.values(), manifest]]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", action="store_true", help="offline synthetic fixture")
    source.add_argument("--data-dir", type=Path, help="existing historical CSV directory")
    parser.add_argument("--bootstrap", type=int, default=400, help="paired bootstrap repetitions (default 400)")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--save-candidates", action="store_true",
                        help="opt-in to save versioned LR/HGB candidates (never legacy model)")
    parser.add_argument("--candidate-dir", type=Path, default=CANDIDATE_DIR)
    args = parser.parse_args(argv)
    try:
        if args.bootstrap < 0 or args.bootstrap > 10000:
            raise ValueError("--bootstrap must be in [0,10000]")
        if args.out.exists():
            raise FileExistsError(f"refusing to overwrite existing report: {args.out}")
        if args.fixture and args.save_candidates:
            raise ValueError("refusing to save synthetic-fixture models")
        if args.save_candidates:
            expected = [
                args.candidate_dir / "delivery_risk_v31b_b3a_lr.joblib",
                args.candidate_dir / "delivery_risk_v31b_b3a_hgb.joblib",
                args.candidate_dir / "delivery_risk_v31b_b3a_manifest.json",
            ]
            for path in expected:
                if path.exists():
                    raise FileExistsError(f"refusing to overwrite existing candidate: {path}")
        df = synthetic_fixture() if args.fixture else load_historical_csv(args.data_dir)
        report, models = compare_on_protocol(df, bootstrap=args.bootstrap, seed=args.seed)
        report["source_type"] = "synthetic" if args.fixture else "historical_export_csv"
        report["source_sha256"] = _input_hashes(None if args.fixture else args.data_dir)
        report["sklearn_version"] = sklearn.__version__
        report["generated_utc"] = datetime.now(timezone.utc).isoformat()
        if args.save_candidates:
            report["saved_candidates"] = save_candidates(models, report, args.candidate_dir)
        dest = args.out.resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        print("B3A validation only; protocol:", report["frozen_protocol"])
        print("TRAIN: ", report["sample_counts"]["train"])
        print("VAL:   ", report["sample_counts"]["validation"])
        for name, metrics in report["metrics"].items():
            print(f"{name:3} AP={metrics['ap']:.6f} AUC={metrics['roc_auc']:.6f} "
                  f"AP_lift={metrics['ap_lift']:.3f} Brier={metrics['brier_score']:.6f}")
            for key, k in metrics["top_k"].items():
                print(f"     {key}: precision={k['precision']:.6f} recall={k['recall']:.6f}")
        print("PAIRED HGB-LR DIFF:", report["paired_bootstrap"]["hgb_minus_lr"])
        if args.save_candidates:
            print("EXPERIMENTAL CANDIDATES:", report["saved_candidates"])
        print("Report:", dest)
        return 0
    except (OSError, ValueError, KeyError, TypeError, pd.errors.ParserError) as exc:
        print(f"B3A stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
