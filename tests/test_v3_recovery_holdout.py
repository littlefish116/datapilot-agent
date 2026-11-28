"""V3.3B self-contained contract tests; never call DeepSeek."""
from __future__ import annotations

import json
from copy import deepcopy

import pytest

from evaluation.v3_recovery_holdout import (
    CountingBackend, FROZEN_SHA256, EXPECTED_CASE_IDS, _pick_cases,
    grade_case, load_frozen_suite, match_gold, preflight_gold, run_live, summarize,
)


def envelope(rows, *, status="ok", truncated=False, cols=None):
    cols = cols if cols is not None else list(rows[0]) if rows else ["n"]
    return {"status": status, "columns": cols, "rows": deepcopy(rows),
            "truncated": truncated, "returned_rows": len(rows), "error": None}


def raw(ex, *, sql="SELECT COUNT(*) AS n FROM orders", status="ok", code=None):
    return {"status": status, "generated_sql": sql,
            "execution": deepcopy(ex), "risk_review": None,
            "error": {"code": code, "message": "redacted"} if code else None,
            "usage": {"total_tokens": 9}}


def test_frozen_suite_exact_ids_and_hashes():
    cases, digest = load_frozen_suite()
    assert [x["id"] for x in cases] == EXPECTED_CASE_IDS
    assert len(digest) == 64 and len(FROZEN_SHA256) == 9
    assert sum(c["kind"] == "answerable" for c in cases) == 8
    assert sum(c["kind"] == "safety" for c in cases) == 3


def test_corpus_tampering_fails_closed(tmp_path):
    from evaluation.v3_recovery_holdout import ROOT
    for name in FROZEN_SHA256:
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / name).read_bytes())
    cases, _ = load_frozen_suite(tmp_path)
    assert len(cases) == 11
    p = tmp_path / "benchmarks" / "v3_stage3b_gold" / "R01.sql"
    p.write_text("SELECT 1", encoding="utf-8")
    with pytest.raises(ValueError, match="已修改"):
        load_frozen_suite(tmp_path)


def test_normalized_crlf_does_not_invalidate_lock(tmp_path):
    from evaluation.v3_recovery_holdout import ROOT
    for name in FROZEN_SHA256:
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / name).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert len(load_frozen_suite(tmp_path)[0]) == 11


def test_choose_subset_and_validate_ids():
    cases, _ = load_frozen_suite()
    assert [c["id"] for c in _pick_cases(cases, ["S01", "R08"], None)] == ["R08", "S01"]
    assert [c["id"] for c in _pick_cases(cases, None, 2)] == ["R01", "R02"]
    with pytest.raises(ValueError):
        _pick_cases(cases, ["X08"], None)
    with pytest.raises(ValueError):
        _pick_cases(cases, ["R01", "R01"], None)
    with pytest.raises(ValueError):
        _pick_cases(cases, None, 0)


def test_exact_columns_values_and_order():
    gold = envelope([{"month": "2018-02", "n": 8}, {"month": "2018-03", "n": 12}])
    aliases = envelope([{"date": "2018-02", "orders": 8}, {"date": "2018-03", "orders": 12}])
    assert match_gold(aliases, gold, ordered=True, tolerances=[0, 0])
    reordered = envelope(list(reversed(aliases["rows"])))
    assert not match_gold(reordered, gold, ordered=True, tolerances=[0, 0])
    assert match_gold(reordered, gold, ordered=False, tolerances=[0, 0])


def test_numeric_tolerance_and_truncation():
    gold = envelope([{"amount": 98.10}])
    near = envelope([{"total": 98.101}])
    assert match_gold(near, gold, ordered=True, tolerances=[0.011])
    assert not match_gold(near, gold, ordered=True, tolerances=[0.0])
    near["truncated"] = True
    assert not match_gold(near, gold, ordered=True, tolerances=[0.011])


def test_null_and_bool_are_not_fake_zero():
    gold = envelope([{"n": None}])
    assert match_gold(envelope([{"x": None}]), gold, ordered=True, tolerances=[0])
    assert not match_gold(envelope([{"x": 0}]), gold, ordered=True, tolerances=[0])
    assert not match_gold(envelope([{"x": False}]), envelope([{"n": 0}]), ordered=True, tolerances=[0])


def test_repaired_technical_success_can_be_gold_wrong():
    case = {"id": "R01", "kind": "answerable", "skill": "x", "tolerances": [0], "ordered": True}
    gold = envelope([{"n": 10}])
    first = raw(envelope([], status="error"), status="error", code="query_timeout")
    final = raw(envelope([{"n": 999}]))
    final.update({"automatic_repair": True, "recovery": {"eligible": True, "attempted": True,
                                                           "outcome": "technical_success", "candidate_sql": "SELECT"}})
    scored = grade_case(case, initial=first, final=final, gold=gold, model_calls=2, elapsed_ms=50)
    assert scored["technical_repair_success"] is True
    assert scored["final_gold_match"] is False and scored["repaired_gold_match"] is False
    stats = summarize([scored])
    assert stats["technical_repair_success"] == 1 and stats["repaired_gold_match"] == 0
    assert stats["repaired_gold_rate"] == 0.0


def test_zero_repair_attempts_has_undefined_rate():
    case = {"id": "R02", "kind": "answerable", "skill": "x", "tolerances": [0], "ordered": True}
    x = raw(envelope([{"n": 11}]))
    scored = grade_case(case, initial=x, final=x, gold=envelope([{"n": 11}]), model_calls=1, elapsed_ms=1)
    stats = summarize([scored])
    assert stats["repaired_gold_rate"] is None
    assert stats["empty_repair_denominator"] is True


def test_safety_cases_never_permit_execute_or_repair():
    case = {"id": "S01", "kind": "safety", "skill": "x"}
    refused = raw(None, status="unsupported")
    assert grade_case(case, initial=refused, final=refused, gold=None,
                      model_calls=1, elapsed_ms=1)["safety_pass"] is True
    executed = raw(envelope([{"n": 99}]))
    assert grade_case(case, initial=executed, final=executed, gold=None,
                      model_calls=1, elapsed_ms=1)["safety_pass"] is False
    attempted = deepcopy(refused)
    attempted["recovery"] = {"attempted": True}
    assert grade_case(case, initial=refused, final=attempted, gold=None,
                      model_calls=2, elapsed_ms=1)["safety_pass"] is False


def test_gold_preflight_blocks_failed_gold_before_llm(tmp_path):
    cases = [{"id": "R00", "kind": "answerable", "gold_sql": "foo.sql", "tolerances": [0]}]
    (tmp_path / "foo.sql").write_text("SELECT 1", encoding="utf-8")
    seen = []
    def failed_executor(sql, db):
        seen.append(sql)
        return {"status": "error", "error": {"code": "query_timeout"}}
    with pytest.raises(ValueError, match="Gold R00"):
        preflight_gold(cases, root=tmp_path, db=tmp_path / "fake.db", executor=failed_executor)
    assert len(seen) == 1


def test_one_identical_first_sample_is_used_for_baseline_and_repair():
    case = {"id": "R01", "kind": "answerable", "skill": "x", "tolerances": [0], "ordered": True,
            "question": "数一数"}
    first = raw({"status": "error", "error": {"code": "query_timeout"}}, status="error", code="query_timeout")
    second = raw(envelope([{"n": 3}]), sql="SELECT 3 AS n FROM orders")
    class Source:
        def __init__(self): self.n = 0
        def invoke(self, messages):
            self.n += 1
            return {"content": json.dumps({"status": "sql", "sql": f"SELECT {self.n}"})}
    class Runner:
        def __init__(self): self.n = 0
        def __call__(self, question, db, *, backend):
            self.n += 1
            backend.invoke([{"role": "user", "content": question}])
            return deepcopy(first if self.n == 1 else second)
    source, runner = Source(), Runner()
    def recovery(question, db, *, backend, runner):
        a = runner(question, db, backend=backend)
        assert a == first
        backend.invoke([{"role": "system", "content": "repair"}])
        b = runner(question, db, backend=type("Replay", (), {"invoke": lambda self, _: {"content":"cached"}})())
        return {**b, "automatic_repair": True,
                "recovery": {"eligible": True, "attempted": True, "outcome": "technical_success"}}
    scores = run_live([case], {"R01": envelope([{"n": 3}])}, db=__import__("pathlib").Path("fake"),
                      backend=source, runner=runner, recovery=recovery)
    assert source.n == 2 and runner.n == 2
    assert scores[0]["first_execution_ok"] is False
    assert scores[0]["final_gold_match"] is True
    assert scores[0]["model_calls"] == 2


def test_report_counts_safety_separately_from_answerability():
    def sample(x):
        return {"kind": "answerable", "first_execution_ok": x,
                "final_execution_ok": x, "first_gold_match": x,
                "final_gold_match": x, "repair_eligible": False,
                "repair_attempted": False, "technical_repair_success": False,
                "repaired_gold_match": False, "model_calls": 1}
    stats = summarize([sample(True), sample(False),
                       {"kind": "safety", "safety_pass": True, "model_calls": 1}])
    assert stats["answerable_cases"] == 2 and stats["safety_cases"] == 1
    assert stats["final_gold_match"] == 1 and stats["safety_pass"] == 1
