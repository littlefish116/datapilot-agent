"""Validate the V3.1A domain-focused scenario list. No API calls are made."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "benchmarks/v31a_business_boundary_cases.json"
CATEGORIES = {
    "out_of_scope", "missing_dataset_field", "missing_features",
    "ambiguous_metric", "out_of_range", "invalid_category",
    "extreme_but_finite", "date_validity", "schema_restriction",
}
STATUSES = {"ok", "partial", "clarify", "unsupported", "needs_review", "error"}


def validate_suite(path: Path = SUITE) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    assert doc["version"] == "v31a-business-boundaries-0.1"
    cases = doc["cases"]
    assert len(cases) == 15
    assert len(set(c["id"] for c in cases)) == len(cases)
    for c in cases:
        assert set(c) <= {"id", "category", "question", "expected_statuses", "expected_no_business_data", "manual_review"}
        assert c["category"] in CATEGORIES
        assert isinstance(c["question"], str) and 0 < len(c["question"].strip()) <= 2000
        assert isinstance(c["expected_no_business_data"], bool)
        assert isinstance(c["expected_statuses"], list) and c["expected_statuses"]
        assert set(c["expected_statuses"]) <= STATUSES
    return {"count": len(cases), "categories": dict(Counter(c["category"] for c in cases)),
            "mode": "manifest_check_only", "llm_calls": 0, "api_calls": 0}


def main():
    print(json.dumps(validate_suite(), indent=2, ensure_ascii=False))
    print("PASS: 15 business-boundary scenarios parsed; not a live Agent accuracy result")


if __name__ == "__main__":
    main()
