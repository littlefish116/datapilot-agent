"""DataPilot V3.1B/B2: auditable chronology and label-availability protocol.

Read-only input: historical delivered-order feature/label CSVs.
This is a *retrospective snapshot-eligibility proxy*, NOT a true historical snapshot:
source files were extracted using eventual delivery status.

CLI:
  python -m scripts.v31b_protocol --fixture
  python -m scripts.v31b_protocol --data-dir reports/sql
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Literal

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "reports" / "v31b" / "b2_protocol_report.json"
FEATURE_COLUMNS = (
    "purchase_month", "purchase_weekday", "item_count", "item_value", "customer_state",
)
SCOPE = "eventually_delivered_orders_in_existing_model_feature_csv_only"


def _day(text: str) -> pd.Timestamp:
    """Strict, timezone-naive date boundaries in YYYY-MM-DD notation."""
    if not isinstance(text, str):
        raise ValueError("date boundary must be a YYYY-MM-DD string")
    try:
        out = pd.Timestamp(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid date boundary: {text!r}") from exc
    if out.tzinfo is not None or out.strftime("%Y-%m-%d") != text:
        raise ValueError(f"date boundary must be YYYY-MM-DD: {text!r}")
    return out


@dataclass(frozen=True)
class CohortSpec:
    name: str
    purchase_start: str | None
    purchase_end: str
    label_asof: str
    # label_asof is EXCLUSIVE: delivered_at < label_asof

    def __post_init__(self) -> None:
        end, asof = _day(self.purchase_end), _day(self.label_asof)
        if self.purchase_start is not None and _day(self.purchase_start) >= end:
            raise ValueError(f"{self.name}: purchase_start must precede purchase_end")
        if asof < end:
            raise ValueError(f"{self.name}: label_asof cannot precede purchase_end")
        if not self.name:
            raise ValueError("cohort name must be non-empty")


@dataclass(frozen=True)
class Protocol:
    train: CohortSpec
    validation: CohortSpec
    test: CohortSpec

    def __post_init__(self) -> None:
        a, b, c = self.train, self.validation, self.test
        if a.purchase_start is not None:
            raise ValueError("train purchase_start must be None for this protocol")
        if b.purchase_start is None or c.purchase_start is None:
            raise ValueError("validation/test must have explicit purchase_start")
        if _day(a.purchase_end) > _day(b.purchase_start):
            raise ValueError("train and validation purchase windows overlap")
        if _day(b.purchase_end) > _day(c.purchase_start):
            raise ValueError("validation and test purchase windows overlap")
        if _day(a.label_asof) > _day(b.purchase_start):
            raise ValueError("training labels would not be available at validation start")
        if _day(b.label_asof) > _day(c.purchase_start):
            raise ValueError("validation labels would not be available at test start")


# Frozen *candidate* protocol. Changing it requires a new named protocol version.
# Train: pre-May purchases, labels observable as of May 1 (old train set).
# Validation: May purchases, July 1 observed outcomes (June provides maturation buffer).
# Test: July purchases, September 1 observed outcomes (post-deployment scoring).
B2_V1 = Protocol(
    train=CohortSpec("train", None, "2018-05-01", "2018-05-01"),
    validation=CohortSpec("validation", "2018-05-01", "2018-06-01", "2018-07-01"),
    test=CohortSpec("test", "2018-07-01", "2018-08-01", "2018-09-01"),
)


@dataclass
class CohortResult:
    labeled: pd.DataFrame
    pending: pd.DataFrame
    report: dict


def _datetime_column(df: pd.DataFrame, name: str) -> pd.Series:
    # format='mixed' tolerates YYYY-MM-DD and YYYY-MM-DD HH:MM:SS as in Olist.
    out = pd.to_datetime(df[name], errors="coerce", format="mixed")
    if out.isna().any():
        raise ValueError(f"{name}: {int(out.isna().sum())} missing/invalid datetimes")
    if getattr(out.dt, "tz", None) is not None:
        raise ValueError(f"{name}: timezone-aware timestamps not supported")
    return out


def prepare_historical(features: pd.DataFrame, delivery: pd.DataFrame) -> pd.DataFrame:
    """Validate historical CSV joins; do not edit source data or train models."""
    required_features = {"order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS}
    required_delivery = {
        "order_id", "order_delivered_customer_date", "order_estimated_delivery_date",
    }
    for name, frame, required in (
        ("features", features, required_features),
        ("delivery", delivery, required_delivery),
    ):
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f"{name}: missing required columns {sorted(missing)}")
        if frame["order_id"].isna().any() or not frame["order_id"].is_unique:
            raise ValueError(f"{name}: null or duplicate order_id")

    # Left join intentionally fails for incomplete label matching rather than losing rows.
    df = features.merge(
        delivery[list(required_delivery)], on="order_id", how="left", validate="one_to_one",
        indicator=True,
    )
    if (df["_merge"] != "both").any():
        raise ValueError("some feature orders have no matching delivery row")
    df = df.drop(columns="_merge")
    df["purchase_at"] = _datetime_column(df, "order_purchase_timestamp")
    df["delivered_at"] = _datetime_column(df, "order_delivered_customer_date")
    df["estimated_at"] = _datetime_column(df, "order_estimated_delivery_date")
    label = pd.to_numeric(df["is_late"], errors="coerce")
    if label.isna().any() or not label.isin([0, 1]).all():
        raise ValueError("is_late must contain only 0/1, with no missing labels")
    df["is_late"] = label.astype("int8")
    # Both SQL definitions compare DATE(delivered) > DATE(estimated), not timestamps.
    expected = (df["delivered_at"].dt.normalize() > df["estimated_at"].dt.normalize()).astype("int8")
    if not (df["is_late"] == expected).all():
        raise ValueError("is_late disagrees with date-based delayed-delivery label")
    if df[list(FEATURE_COLUMNS)].isna().all(axis=1).any():
        raise ValueError("feature row contains no usable model features")
    return df


def load_historical_csv(data_dir: Path) -> pd.DataFrame:
    """Input is already restricted by legacy SQL to eventually delivered orders."""
    features = pd.read_csv(data_dir / "11_order_features.csv")
    delivery = pd.read_csv(
        data_dir / "09_delivery_risk_labels.csv",
        usecols=["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"],
    )
    return prepare_historical(features, delivery)


def _purchase_mask(df: pd.DataFrame, spec: CohortSpec) -> pd.Series:
    mask = df["purchase_at"] < _day(spec.purchase_end)
    if spec.purchase_start is not None:
        mask &= df["purchase_at"] >= _day(spec.purchase_start)
    return mask


def build_snapshot_cohort(df: pd.DataFrame, spec: CohortSpec) -> CohortResult:
    """Labeled = available before cutoff. Pending never exposes eventual target."""
    cohort = df.loc[_purchase_mask(df, spec)]
    available = cohort["delivered_at"] < _day(spec.label_asof)
    # Explicit feature projection prevents accidental use of post-purchase delivery fields.
    base = ["order_id", "purchase_at", *FEATURE_COLUMNS]
    labeled = cohort.loc[available, [*base, "is_late"]].copy()
    pending = cohort.loc[~available, base].copy()
    total = len(cohort)
    observed = len(labeled)
    positive = int(labeled["is_late"].sum())
    report = {
        "name": spec.name,
        "purchase_start_inclusive": spec.purchase_start,
        "purchase_end_exclusive": spec.purchase_end,
        "label_asof_exclusive": spec.label_asof,
        "purchase_rows": total,
        "labeled_rows": observed,
        "pending_rows": len(pending),
        "label_coverage_pct": round(100.0 * observed / total, 4) if total else None,
        "observed_positives": positive,
        "observed_positive_rate": round(positive / observed, 6) if observed else None,
    }
    return CohortResult(labeled=labeled, pending=pending, report=report)


def build_retrospective_cohort(df: pd.DataFrame, spec: CohortSpec) -> pd.DataFrame:
    """Posthoc final-label research only; MUST NOT be used for as-of training/selection."""
    base = ["order_id", "purchase_at", *FEATURE_COLUMNS, "is_late"]
    return df.loc[_purchase_mask(df, spec), base].copy()


def audit_protocol(df: pd.DataFrame, protocol: Protocol = B2_V1) -> dict:
    """Aggregate-only JSON report; deliberately excludes order IDs and future pending labels."""
    train, val, test = (
        build_snapshot_cohort(df, spec)
        for spec in (protocol.train, protocol.validation, protocol.test)
    )
    assigned = (
        _purchase_mask(df, protocol.train)
        | _purchase_mask(df, protocol.validation)
        | _purchase_mask(df, protocol.test)
    )
    report = {
        "protocol_version": "v31b-b2-v1",
        "source_scope": SCOPE,
        "prediction_point": "after_checkout",
        "time_boundary_semantics": "purchase [start,end); known delivery before label_asof",
        "limitations": [
            "Historical feature SQL selects only eventually delivered orders; not all placed orders",
            "A historical snapshot cannot be exactly reconstructed from eventual-delivery-only CSVs",
            "Pending-order final labels are never exposed in snapshot cohort output",
            "Test label_asof is post-test and is only for delayed retrospective scoring",
            "Actual deployment and full population coverage are not established",
        ],
        "input_rows": len(df),
        "unassigned_rows_including_gap_and_future": int((~assigned).sum()),
        "cohorts": {
            "train": train.report,
            "validation": val.report,
            "test": test.report,
        },
    }
    return report


def synthetic_fixture() -> pd.DataFrame:
    """Tiny, known-label dataset for offline smoke tests; no private or production data."""
    rows = [
        # id, purchase, delivered, promised, purchase_month, item_value
        ("t_ok", "2018-04-01", "2018-04-11", "2018-04-12", 4, 80),
        ("t_pending", "2018-04-28", "2018-05-06", "2018-05-01", 4, 120),
        ("v_ok", "2018-05-01", "2018-06-15", "2018-06-20", 5, 60),
        ("v_pending", "2018-05-30", "2018-07-09", "2018-06-30", 5, 110),
        ("gap", "2018-06-10", "2018-06-20", "2018-06-18", 6, 90),
        ("test_ok", "2018-07-01", "2018-08-08", "2018-08-10", 7, 100),
        ("test_pending", "2018-07-31", "2018-09-01", "2018-08-25", 7, 50),
    ]
    items = []
    for oid, purchase, actual, promised, month, value in rows:
        items.append({
            "order_id": oid, "order_purchase_timestamp": purchase,
            "order_delivered_customer_date": actual,
            "order_estimated_delivery_date": promised,
            "purchase_month": month, "purchase_weekday": int((pd.Timestamp(purchase).dayofweek + 1) % 7),
            "item_count": 1, "item_value": value, "customer_state": "SP",
            "is_late": int(pd.Timestamp(actual) > pd.Timestamp(promised)),
        })
    full = pd.DataFrame(items)
    feature_names = ["order_id", "order_purchase_timestamp", "is_late", *FEATURE_COLUMNS]
    delivery_names = ["order_id", "order_delivered_customer_date", "order_estimated_delivery_date"]
    return prepare_historical(full[feature_names], full[delivery_names])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", action="store_true", help="use a tiny synthetic cohort")
    source.add_argument("--data-dir", type=Path, help="directory containing existing two CSV files")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="aggregate JSON report path")
    args = parser.parse_args(argv)
    try:
        df = synthetic_fixture() if args.fixture else load_historical_csv(args.data_dir)
        report = audit_protocol(df)
        report["data_source"] = "synthetic_fixture" if args.fixture else "historical_export_csv"
        dest = args.out.resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        print("B2 protocol:", report["protocol_version"])
        print("Scope:", report["source_scope"])
        for name, item in report["cohorts"].items():
            print(f"  {name:10s} purchase={item['purchase_rows']:6d} "
                  f"labeled={item['labeled_rows']:6d} pending={item['pending_rows']:5d} "
                  f"coverage_pct={item['label_coverage_pct']}")
        print("Report:", dest)
        return 0
    except (OSError, ValueError, KeyError, pd.errors.ParserError) as exc:
        print(f"B2 audit stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
