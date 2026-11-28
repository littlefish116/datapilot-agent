"""V3.1A Stage 5: safely upgrade the Stage 4 quality-report module.

No SQL, model, Olist dataset or Agent behavior is modified. Windows CRLF in the
Stage 4 source is normalized when checking the frozen source fingerprint.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "app" / "v31a_data_quality.py"
STAGE4_SHA = "201aa4b89699dde703ee9e2c5dc81a60e5055e56b569353738d9ce7ee3631c73"
STAGE5_SHA = "05781474a5124d78539aa6e29ce2b34f1f539f401e845a15636e95e417112eff"
PATCHES = (
    ('    # The DATE() projections reproduce the eligibility test used by\n',
     '    # Each delivered order belongs to exactly one SQL eligibility bucket.\n    # This mirrors sql/queries/03_monthly_late_delivery.sql, whose purchase\n    # condition is only IS NOT NULL; strictly invalid, non-NULL purchase dates\n    # may still be included (tracked by the existing strict-date counters).\n    sql_coverage_reasons = {\n        "included": 0,\n        "missing_purchase": 0,\n        "missing_actual": 0,\n        "invalid_actual": 0,\n        "missing_estimated": 0,\n        "invalid_estimated": 0,\n    }\n    # The DATE() projections reproduce the eligibility test used by\n'),
    ('        # Existing monthly SQL requires purchase IS NOT NULL (not DATE(purchase) valid).\n',
     '        # Exclusive exclusion reasons are assigned in the same precedence\n        # as the SQL predicate: purchase NULL, actual DATE NULL, estimated DATE NULL.\n        # Empty date strings count as missing for the quality report, while a\n        # nonempty string that DATE() cannot parse counts as invalid.\n        if purchase is None:\n            reason = "missing_purchase"\n        elif sql_actual is None:\n            reason = ("missing_actual" if actual is None or\n                      (isinstance(actual, str) and not actual.strip())\n                      else "invalid_actual")\n        elif sql_estimated is None:\n            reason = ("missing_estimated" if estimated is None or\n                      (isinstance(estimated, str) and not estimated.strip())\n                      else "invalid_estimated")\n        else:\n            reason = "included"\n        sql_coverage_reasons[reason] += 1\n\n        # Existing monthly SQL requires purchase IS NOT NULL (not DATE(purchase) valid).\n'),
    ('        if purchase is not None and sql_actual is not None and sql_estimated is not None:\n',
     '        if reason == "included":\n'),
    ('        _issue("INVALID_DELIVERED_ACTUAL_DATE", counts["delivered_invalid_actual_date"], counts["delivered_orders"],\n',
     '        _issue("MISSING_DELIVERED_ACTUAL_DATE", counts["delivered_missing_actual_date"], counts["delivered_orders"],\n               severity="warning", meaning="Delivered order is missing its actual delivery date (NULL or blank)",\n               disposition="Keep the order; exclude from the late-rate denominator if SQLite DATE() is NULL; disclose coverage"),\n        _issue("INVALID_DELIVERED_ACTUAL_DATE", counts["delivered_invalid_actual_date"], counts["delivered_orders"],\n'),
    ('        _issue("INVALID_DELIVERED_ESTIMATED_DATE", counts["delivered_invalid_estimated_date"], counts["delivered_orders"],\n',
     '        _issue("MISSING_DELIVERED_ESTIMATED_DATE", counts["delivered_missing_estimated_date"], counts["delivered_orders"],\n               severity="warning", meaning="Delivered order is missing its estimated delivery date (NULL or blank)",\n               disposition="Keep the order; exclude from the late-rate denominator if SQLite DATE() is NULL; disclose coverage"),\n        _issue("INVALID_DELIVERED_ESTIMATED_DATE", counts["delivered_invalid_estimated_date"], counts["delivered_orders"],\n'),
    ('        "version": "v31a-quality-audit-1",\n',
     '        "version": "v31a-quality-audit-2",\n'),
    ('                "sql_eligible_rows": counts["monthly_sql_eligible"],\n',
     '                "delivered_orders": counts["delivered_orders"],\n                "sql_eligible_rows": counts["monthly_sql_eligible"],\n                "excluded_from_sql_rows": counts["delivered_orders"] - counts["monthly_sql_eligible"],\n                "sql_sample_coverage_pct": (round(100 * counts["monthly_sql_eligible"] /\n                                                  counts["delivered_orders"], 4)\n                                            if counts["delivered_orders"] else None),\n                "exclusive_sql_reasons": sql_coverage_reasons,\n                "coverage_note": ("Exclusive buckets explain the current SQL denominator; "\n                                  "the purchase field is checked for NULL only. "\n                                  "Strictly invalid but SQL-parseable dates may remain eligible."),\n                "sql_eligible_rows": counts["monthly_sql_eligible"],\n'),
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize(source: bytes) -> bytes:
    return source.replace(b"\r\n", b"\n")


def apply_patch(source: bytes) -> bytes:
    """Pure function: refuse unknown source and verify exact final fingerprint."""
    normalized = _normalize(source)
    current_sha = _sha(normalized)
    if current_sha == STAGE5_SHA:
        return normalized
    if current_sha != STAGE4_SHA:
        raise RuntimeError("Stage 4 source fingerprint mismatch; no changes made")
    result = normalized.decode("utf-8")
    for old, new in PATCHES:
        if result.count(old) != 1:
            raise RuntimeError("Patch source anchor not unique; no changes made")
        result = result.replace(old, new, 1)
    data = result.encode("utf-8")
    if _sha(data) != STAGE5_SHA:
        raise RuntimeError("Stage 5 result fingerprint mismatch; no changes made")
    return data


def install(root: Path = ROOT) -> str:
    target = root / "app" / "v31a_data_quality.py"
    if not target.is_file():
        raise RuntimeError("Stage 4 module missing; install Stage 4 first")
    original = target.read_bytes()
    if _sha(_normalize(original)) == STAGE5_SHA:
        return "Already installed: Stage 5 date-coverage report"
    result = apply_patch(original)
    backup = target.with_name(target.name + ".before_v31a_stage5.bak")
    if backup.exists():
        raise RuntimeError("Stage 5 backup already exists; stop and inspect before retrying")
    backup.write_bytes(original)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".v31a_stage5_", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(result)
        os.replace(tmp, target)
    except Exception:
        if tmp:
            tmp.unlink(missing_ok=True)
        raise
    return "Installed Stage 5 date-coverage report; backup created; SQL and DB unchanged"


def main() -> int:
    try:
        print(install())
        return 0
    except (OSError, RuntimeError, UnicodeError) as exc:
        print(f"Installation safely stopped: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
