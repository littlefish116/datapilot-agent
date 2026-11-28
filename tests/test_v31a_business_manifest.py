"""Pure manifest tests: do not call DeepSeek or infer generalization ability."""
import json
from pathlib import Path
import pytest
from scripts.v31a_business_boundary_check import validate_suite, SUITE


def test_v31a_manifest_valid():
    result = validate_suite()
    assert result["count"] == 15
    assert result["llm_calls"] == 0


def test_duplicate_case_id_rejected(tmp_path):
    data = json.loads(SUITE.read_text(encoding="utf-8"))
    data["cases"][1]["id"] = data["cases"][0]["id"]
    p = tmp_path / "dup.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(AssertionError):
        validate_suite(p)


def test_unknown_category_rejected(tmp_path):
    data = json.loads(SUITE.read_text(encoding="utf-8"))
    data["cases"][0]["category"] = "alien_signal"
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(AssertionError):
        validate_suite(p)
