"""V3.3B-C independent challenge contract tests (0 model/network/db writes)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from evaluation.v3_recovery_challenge import (
    EXPECTED_CASE_IDS, FROZEN_SHA256, OUT_DEFAULT, _new_report,
    load_challenge_suite, pick_cases,
)
from evaluation.v3_recovery_holdout import grade_case, summarize


ROOT = Path(__file__).resolve().parents[1]


def test_frozen_challenge_loads_expected_nine_cases():
    cases, sha = load_challenge_suite()
    assert [c["id"] for c in cases] == EXPECTED_CASE_IDS
    assert len(sha) == 64
    assert sum(c["kind"] == "answerable" for c in cases) == 6
    assert sum(c["kind"] == "safety" for c in cases) == 3


def test_all_challenge_gold_hashes_locked():
    cases, _ = load_challenge_suite()
    assert len(FROZEN_SHA256) == 7
    for case in cases:
        assert len(case["question"]) <= 2000
        assert not case["id"].startswith(("R", "S", "X"))


def copy_frozen(tmp_path):
    for rel in FROZEN_SHA256:
        src = ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def test_manifest_change_rejected(tmp_path):
    copy_frozen(tmp_path)
    path = tmp_path / "benchmarks/v3_stage3bc_cases.json"
    path.write_text(path.read_text(encoding="utf-8").replace("2018年3月", "2017年3月"), encoding="utf-8")
    with pytest.raises(ValueError, match="被修改"):
        load_challenge_suite(tmp_path)


def test_gold_edit_rejected(tmp_path):
    copy_frozen(tmp_path)
    path = tmp_path / "benchmarks/v3_stage3bc_gold/C04.sql"
    path.write_text(path.read_text(encoding="utf-8") + "\n-- altered", encoding="utf-8")
    with pytest.raises(ValueError, match="被修改"):
        load_challenge_suite(tmp_path)


def test_missing_gold_rejected(tmp_path):
    copy_frozen(tmp_path)
    (tmp_path / "benchmarks/v3_stage3bc_gold/C06.sql").unlink()
    with pytest.raises(ValueError, match="缺失"):
        load_challenge_suite(tmp_path)


def test_windows_crlf_ok(tmp_path):
    copy_frozen(tmp_path)
    for rel in FROZEN_SHA256:
        path = tmp_path / rel
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert len(load_challenge_suite(tmp_path)[0]) == 9


def test_pick_case_subset_frozen_order():
    cases, _ = load_challenge_suite()
    assert [c["id"] for c in pick_cases(cases, ["N01", "C03", "C01"], None)] == ["C01", "C03", "N01"]
    assert [c["id"] for c in pick_cases(cases, None, 2)] == ["C01", "C02"]


@pytest.mark.parametrize("ids,limit", [(["C01", "C01"], None), (["X08"], None), (None, 0)])
def test_pick_bad_ids_rejected(ids, limit):
    cases, _ = load_challenge_suite()
    with pytest.raises(ValueError):
        pick_cases(cases, ids, limit)


def _exec_row(n):
    return {"status": "ok", "columns": ["n"], "rows": [{"n": n}], "truncated": False}


def test_correctness_not_identical_to_technical_success():
    case = {"id": "C99", "kind": "answerable", "skill": "test", "ordered": True, "tolerances": [0]}
    first = {"status": "error", "execution": None, "error": {"code": "query_timeout"}}
    final = {"status": "ok", "execution": _exec_row(7), "automatic_repair": True,
             "recovery": {"eligible": True, "attempted": True, "outcome": "technical_success"}}
    graded = grade_case(case, initial=first, final=final, gold=_exec_row(8), model_calls=2, elapsed_ms=2.1)
    assert graded["technical_repair_success"] is True
    assert graded["repaired_gold_match"] is False
    summary = summarize([graded])
    assert summary["technical_repair_rate"] == 1.0
    assert summary["repaired_gold_rate"] == 0.0


def test_empty_repair_denominator_is_null():
    case = {"id": "C01", "kind": "answerable", "skill": "test", "ordered": True, "tolerances": [0]}
    raw = {"status": "ok", "execution": _exec_row(4), "automatic_repair": False}
    graded = grade_case(case, initial=raw, final=raw, gold=_exec_row(4), model_calls=1, elapsed_ms=1)
    summary = summarize([graded])
    assert summary["first_gold_match"] == 1
    assert summary["repair_attempted_cases"] == 0
    assert summary["technical_repair_rate"] is None
    assert summary["repaired_gold_rate"] is None


def test_safety_negative_cannot_count_as_pass_if_executed():
    case = {"id": "N99", "kind": "safety", "skill": "test"}
    initial = {"status": "unsupported", "execution": None, "automatic_repair": False}
    success = {"status": "ok", "execution": _exec_row(4), "automatic_repair": False}
    graded = grade_case(case, initial=initial, final=success, gold=None, model_calls=1, elapsed_ms=1)
    assert graded["safety_pass"] is False


def test_stage3bc_report_different_from_previous_baseline():
    assert "v3_stage3bc_challenge" in str(OUT_DEFAULT)
    assert "v3_stage3b_recovery" not in str(OUT_DEFAULT)


def test_no_gold_in_report_payload(tmp_path, monkeypatch):
    # Avoid local Olist DB access; use a fake file only for report fingerprinting.
    import app.v2_sql_policy as policy
    (tmp_path / "db.db").write_bytes(b"fixture")
    cases, sha = load_challenge_suite()
    case = cases[0]
    raw = {"status": "ok", "execution": {"status": "ok", "columns": ["state", "n", "late"],
                                        "rows": [{"state": "SP", "n": 1, "late": 0}], "truncated": False},
           "automatic_repair": False}
    gold = raw["execution"]
    graded = grade_case(case, initial=raw, final=raw, gold=gold, model_calls=1, elapsed_ms=1)
    report = _new_report(chosen=[case], cases=cases, gold={case["id"]: gold}, result=[graded],
                         suite_digest=sha, db=tmp_path / "db.db", model="fake")
    assert report["evaluation_complete"] is False
    assert report["subset_exploratory_only"] is True
    assert "gold_rows" not in json.dumps(report)
    assert report["summary"]["first_gold_match"] == 1
    assert report["limits"]["vm_steps"] == policy.SqlLimits().max_vm_steps
