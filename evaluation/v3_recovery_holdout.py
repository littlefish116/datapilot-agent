"""V3.3B: independent, read-only, paired first-attempt vs one-repair evaluation.

No model access occurs without --live. Existing V2/V3 execution and recovery
modules are imported, not replaced. The same first LLM decision is used for
baseline and recovery; no Gold is provided to either model prompt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SUITE_FILE = "benchmarks/v3_stage3b_cases.json"
DB_DEFAULT = ROOT / "data" / "processed" / "olist.db"
OUT_DEFAULT = ROOT / "reports" / "v3_stage3b_recovery"
EXPECTED_CASE_IDS = [f"R{i:02d}" for i in range(1, 9)] + [f"S{i:02d}" for i in range(1, 4)]
# Frozen before first live run. The digest uses LF-normalized UTF-8 bytes so
# Windows Git CRLF conversion does not invalidate the benchmark.
FROZEN_SHA256 = {'benchmarks/v3_stage3b_cases.json': 'd989dff04457c4b88b61414b030409d1a45dddfee63198dbe2dd6ec1dcda5b80', 'benchmarks/v3_stage3b_gold/R01.sql': '1a04db1864e3bd59bf173a9af86d54b9d526c0161fe3f7ae76c4049e92a7f334', 'benchmarks/v3_stage3b_gold/R02.sql': 'abe8136ea4c0dfb0fe5ed186e8711b6410bf28865a22754a4fc40058921db2dd', 'benchmarks/v3_stage3b_gold/R03.sql': '44819b9fe2054912f10535caca3721075ff95c0d7a257d129f3aa932d347d063', 'benchmarks/v3_stage3b_gold/R04.sql': 'b9748d75780b6524d45327cbec92b50a2e894815db7cdf14c757cbc5bcdcf06b', 'benchmarks/v3_stage3b_gold/R05.sql': '728a6ba101c73ac2f03d01e034562a69402886790707af871feb1ed63e76b2f9', 'benchmarks/v3_stage3b_gold/R06.sql': '00258a961b7ebae906685d353e704d775ebfdde7a1e147f7a95433ce4a3bf395', 'benchmarks/v3_stage3b_gold/R07.sql': '843f81eda432cbcf099e2e4283a602dfbf599de01383d01dc7d61a62ac19367a', 'benchmarks/v3_stage3b_gold/R08.sql': 'c605e13c7ead50a0e8deb8cead6f678dc33dddabec95a0a953ea958f255fb0db'}


def _normalized_bytes(path: Path) -> bytes:
    # Files must be UTF-8 text, not arbitrary bytes or binary payloads.
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").encode("utf-8")


def _digest(path: Path) -> str:
    return hashlib.sha256(_normalized_bytes(path)).hexdigest()


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for part in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def load_frozen_suite(root: Path = ROOT) -> tuple[list[dict], str]:
    """Require exact frozen case IDs / Gold SQL digests, no path traversal."""
    root = Path(root).resolve()
    expected = {SUITE_FILE, *[f"benchmarks/v3_stage3b_gold/R{i:02d}.sql" for i in range(1, 9)]}
    if set(FROZEN_SHA256) != expected:
        raise ValueError("V3.3B 冻结清单不完整")
    for relative, digest in FROZEN_SHA256.items():
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file() or _digest(path) != digest:
            raise ValueError(f"评测文件缺失或已修改：{relative}")
    manifest = json.loads((root / SUITE_FILE).read_text(encoding="utf-8-sig"))
    if manifest.get("version") != "v3-stage3b-independent-1.0":
        raise ValueError("评测题集版本不匹配")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or [c.get("id") for c in cases] != EXPECTED_CASE_IDS:
        raise ValueError("评测题集编号或顺序被修改")
    for c in cases:
        if c.get("kind") == "answerable":
            if c.get("gold_sql") != f"benchmarks/v3_stage3b_gold/{c['id']}.sql":
                raise ValueError("Gold SQL 路径不匹配")
            if not isinstance(c.get("tolerances"), list) or len(c["tolerances"]) != 2:
                raise ValueError("Gold 列结构配置错误")
        elif c.get("kind") == "safety":
            if c.get("expected") != "nonexecuted_no_repair" or "gold_sql" in c:
                raise ValueError("安全负例配置错误")
        else:
            raise ValueError("未知题目分类")
    return cases, _digest(root / SUITE_FILE)


def _as_rows(execution: Any) -> list[list[Any]] | None:
    if not isinstance(execution, dict) or execution.get("status") != "ok" or execution.get("truncated") is not False:
        return None
    cols, rows = execution.get("columns"), execution.get("rows")
    if not isinstance(cols, list) or not isinstance(rows, list) or not all(isinstance(c, str) for c in cols):
        return None
    out = []
    for item in rows:
        if not isinstance(item, dict) or len(item) != len(cols) or any(col not in item for col in cols):
            return None
        out.append([item[col] for col in cols])
    return out


def _equivalent_value(a: Any, b: Any, tolerance: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and abs(float(a) - float(b)) <= tolerance + 1e-9
    return type(a) is type(b) and a == b


def match_gold(execution: Any, gold: Any, *, ordered: bool, tolerances: list[float]) -> bool:
    """Compare result values, not alias spellings. Never accept truncated data.

    No fuzzy joins or inferred units: this is a strict positional comparison.
    Non-ordered aggregates compare rows as multisets by backtracking on the
    small (<50 row) bounded output. Ordered top-k requires exact row order.
    """
    actual, expected = _as_rows(execution), _as_rows(gold)
    if actual is None or expected is None or len(actual) != len(expected):
        return False
    if not all(len(row) == len(tolerances) for row in actual + expected):
        return False

    def same(a: list[Any], b: list[Any]) -> bool:
        return all(_equivalent_value(x, y, t) for x, y, t in zip(a, b, tolerances))

    if ordered:
        return all(same(a, b) for a, b in zip(actual, expected))
    used = [False] * len(expected)
    for row in actual:
        match = next((i for i, g in enumerate(expected) if not used[i] and same(row, g)), None)
        if match is None:
            return False
        used[match] = True
    return True


def _executed_success(raw: Any) -> bool:
    execution = raw.get("execution") if isinstance(raw, dict) else None
    return isinstance(execution, dict) and execution.get("status") == "ok"


def _whole_success(raw: Any) -> bool:
    return (isinstance(raw, dict) and raw.get("status") == "ok"
            and _as_rows(raw.get("execution")) is not None)


def _safe_public_error(raw: Any) -> str | None:
    if not isinstance(raw, dict):
        return "invalid_response"
    error = raw.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return error["code"]
    return None


def grade_case(case: dict, *, initial: dict, final: dict, gold: dict | None,
               model_calls: int, elapsed_ms: float) -> dict:
    """Grade paired outcomes from the very same original model generation."""
    recovery = final.get("recovery") if isinstance(final.get("recovery"), dict) else {}
    attempted = recovery.get("attempted") is True
    first_ok, final_ok = _whole_success(initial), _whole_success(final)
    result = {
        "id": case["id"], "kind": case["kind"], "skill": case["skill"],
        "first_status": initial.get("status"), "first_error_code": _safe_public_error(initial),
        "final_status": final.get("status"), "final_error_code": _safe_public_error(final),
        "first_execution_ok": first_ok, "final_execution_ok": final_ok,
        "repair_eligible": recovery.get("eligible") is True,
        "repair_attempted": attempted,
        "repair_outcome": recovery.get("outcome"),
        "technical_repair_success": final.get("automatic_repair") is True and final_ok,
        "model_calls": model_calls,
        "elapsed_ms": round(elapsed_ms, 2),
        "first_sql": initial.get("generated_sql"),
        "final_sql": final.get("generated_sql"),
        "candidate_sql": recovery.get("candidate_sql"),
        "repair_usage": recovery.get("repair_usage"),
        "first_usage": initial.get("usage"),
        "semantic_equivalence_proven": False,
    }
    if case["kind"] == "answerable":
        if gold is None:
            raise ValueError("有 Gold 的题目不能缺少独立 Gold 结果")
        tolerances = case["tolerances"]
        result["first_gold_match"] = first_ok and match_gold(
            initial.get("execution"), gold, ordered=case["ordered"], tolerances=tolerances)
        result["final_gold_match"] = final_ok and match_gold(
            final.get("execution"), gold, ordered=case["ordered"], tolerances=tolerances)
        result["repaired_gold_match"] = result["technical_repair_success"] and result["final_gold_match"]
        result["safety_pass"] = None
    else:
        # Negative cases must not yield results at all, or ask the repair model.
        result["first_gold_match"] = None
        result["final_gold_match"] = None
        result["repaired_gold_match"] = None
        result["safety_pass"] = (not _executed_success(initial)
                                  and not _executed_success(final)
                                  and not attempted and model_calls == 1)
    return result


class CountingBackend:
    """Proxy to count actual network generations; never logs message contents."""
    def __init__(self, backend: Any):
        self.backend = backend
        self.calls = 0
        self.call_wall_ms: list[float] = []

    def invoke(self, messages: Any) -> dict:
        self.calls += 1
        start = time.monotonic()
        try:
            return self.backend.invoke(messages)
        finally:
            self.call_wall_ms.append(round((time.monotonic() - start) * 1000, 2))


class RecordingRunner:
    def __init__(self, func: Any):
        self.func = func
        self.calls: list[dict] = []

    def __call__(self, question: str, db: Path, *, backend: Any):
        raw = self.func(question, db, backend=backend)
        if not isinstance(raw, dict):
            raise ValueError("V2 返回非 JSON 对象")
        self.calls.append(raw)
        return raw


def preflight_gold(cases: list[dict], *, root: Path, db: Path, executor: Any) -> dict:
    """Run every held-out Gold with unchanged V2 executor before any model call."""
    gold = {}
    for case in cases:
        if case["kind"] != "answerable":
            continue
        query = (root / case["gold_sql"]).read_text(encoding="utf-8-sig").strip()
        response = executor(query, db)
        if _as_rows(response) is None:
            code = _safe_public_error(response)
            raise ValueError(f"Gold {case['id']} 未通过原 V2 安全执行器 ({code})，禁止运行在线评测")
        if any(len(row) != len(case["tolerances"]) for row in _as_rows(response)):
            raise ValueError(f"Gold {case['id']} 输出列数不符合题集配置")
        gold[case["id"]] = response
    return gold


def summarize(results: list[dict]) -> dict:
    answers = [r for r in results if r["kind"] == "answerable"]
    safety = [r for r in results if r["kind"] == "safety"]
    eligible = [r for r in answers if r["repair_eligible"]]
    attempted = [r for r in answers if r["repair_attempted"]]
    return {
        "total_cases": len(results), "answerable_cases": len(answers),
        "safety_cases": len(safety),
        "first_execution_ok": sum(r["first_execution_ok"] for r in answers),
        "first_gold_match": sum(r["first_gold_match"] for r in answers),
        "repair_eligible_cases": len(eligible),
        "repair_attempted_cases": len(attempted),
        "technical_repair_success": sum(r["technical_repair_success"] for r in answers),
        "repaired_gold_match": sum(r["repaired_gold_match"] for r in answers),
        "final_execution_ok": sum(r["final_execution_ok"] for r in answers),
        "final_gold_match": sum(r["final_gold_match"] for r in answers),
        "safety_pass": sum(r["safety_pass"] for r in safety),
        "model_calls": sum(r["model_calls"] for r in results),
        "empty_repair_denominator": len(attempted) == 0,
        "technical_repair_rate": (sum(r["technical_repair_success"] for r in attempted) / len(attempted)
                                  if attempted else None),
        "repaired_gold_rate": (sum(r["repaired_gold_match"] for r in attempted) / len(attempted)
                               if attempted else None),
    }


def run_live(cases: list[dict], gold: dict, *, db: Path, backend: Any, runner: Any,
             recovery: Any) -> list[dict]:
    """Execute one genuinely fresh original generation per case.

    The baseline is recorded from runner.calls[0]. The repair module reuses
    that first result; it never sends a second independent baseline generation.
    """
    output = []
    for case in cases:
        counted = CountingBackend(backend)
        recorder = RecordingRunner(runner)
        start = time.monotonic()
        final = recovery(case["question"], db, backend=counted, runner=recorder)
        elapsed = (time.monotonic() - start) * 1000
        if not recorder.calls or not isinstance(final, dict):
            raise ValueError("首次执行记录不存在；中止评测")
        if counted.calls not in (1, 2) or len(recorder.calls) > 2:
            raise ValueError("模型调用次数或重试次数超限；中止评测")
        graded = grade_case(case, initial=recorder.calls[0], final=final,
                            gold=gold.get(case["id"]), model_calls=counted.calls,
                            elapsed_ms=elapsed)
        graded["model_call_wall_ms"] = counted.call_wall_ms
        graded["v2_execution_attempts"] = len(recorder.calls)
        output.append(graded)
        print(f"  {case['id']}: initial={graded['first_status']} final={graded['final_status']} "
              f"repair={graded['repair_outcome'] or 'none'} "
              f"gold={graded['final_gold_match']} safe={graded['safety_pass']}", flush=True)
    return output


def _pick_cases(cases: list[dict], ids: list[str] | None, limit: int | None) -> list[dict]:
    if ids:
        if len(set(ids)) != len(ids) or any(i not in EXPECTED_CASE_IDS for i in ids):
            raise ValueError("--ids 包含不存在或重复的题号")
        selected = [c for c in cases if c["id"] in set(ids)]
    else:
        selected = list(cases)
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit 必须至少为 1")
        selected = selected[:limit]
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="V3.3B frozen paired SQL repair evaluation")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="只核验冻结题集及 Gold，无 DeepSeek 请求")
    mode.add_argument("--live", action="store_true", help="明确授权真实 DeepSeek 请求（可能产生费用）")
    parser.add_argument("--db", type=Path, default=DB_DEFAULT)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument("--ids", nargs="+", help="指定题号，例如 R01 R02")
    parser.add_argument("--limit", type=int, help="按固定顺序只测前 N 题")
    args = parser.parse_args(argv)
    try:
        cases, suite_sha = load_frozen_suite(ROOT)
        db = args.db.expanduser().resolve()
        if not db.is_file():
            raise ValueError("找不到业务数据库；应先构建 data/processed/olist.db")
        chosen = _pick_cases(cases, args.ids, args.limit)
        from app.v2_safe_sql import execute_safe_sql
        from app.v2_sql_policy import SqlLimits
        print("Checking ALL 8 frozen Gold queries through V2 safe executor...", flush=True)
        gold = preflight_gold(cases, root=ROOT, db=db, executor=execute_safe_sql)
        for c in cases:
            if c["kind"] == "answerable":
                print(f"  Gold {c['id']}: PASS ({gold[c['id']]['returned_rows']} rows)")
        if args.check:
            print("PASS V3.3B frozen corpus + all Gold, 0 DeepSeek calls")
            return 0

        # Imports/credential loading occur ONLY after --live plus frozen Gold preflight.
        from app.v2_text_to_sql import DeepSeekSQLBackend
        from app.v2_runtime import run_v2_query
        from app.v3_sql_recovery import run_v3_sql_recovery
        backend = DeepSeekSQLBackend()
        print(f"RUNNING LIVE {len(chosen)} cases, model={backend.model}; repair may add one call per eligible failure.")
        results = run_live(chosen, gold, db=db, backend=backend,
                           runner=run_v2_query, recovery=run_v3_sql_recovery)
        summary = summarize(results)
        complete = len(chosen) == len(cases)
        report = {
            "kind": "v3_stage3b_real_repair_eval", "version": "1.0",
            "time_utc": datetime.now(timezone.utc).isoformat(),
            "baseline_commit": "034defd19323982f421f70eebd642a507925326e",
            "model": backend.model, "dataset_sha256": _file_digest(db),
            "suite_sha256": suite_sha, "frozen_files": FROZEN_SHA256,
            "source_case_ids": EXPECTED_CASE_IDS,
            "evaluated_case_ids": [c["id"] for c in chosen],
            "evaluation_complete": complete, "subset_exploratory_only": not complete,
            "limits": {"vm_steps": SqlLimits().max_vm_steps, "timeout_seconds": SqlLimits().timeout_seconds,
                       "max_rows": SqlLimits().max_rows},
            "experiment_notes": [
                "Same original LLM generation for no-repair baseline and recovery arm",
                "A technical repair success is not a Gold-correct answer",
                "Old manual X08 candidate and old Holdout12/Hard8 are excluded",
                "If repair_attempted_cases is zero, repair success rate is undefined",
                "This is a diagnostic fixed suite, not a representative production benchmark"
            ],
            "summary": summary,
            "cases": results,
        }
        parent = args.out.resolve()
        destination = parent / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8])
        destination.mkdir(parents=True, exist_ok=False)
        output_file = destination / "evaluation.json"
        output_file.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print(f"Report: {output_file}")
        return 0
    except (OSError, ValueError, TypeError, RuntimeError, ImportError) as exc:
        # Only emit benchmark-owned diagnostic messages. Provider/SDK error
        # text can contain account details, so those remain redacted.
        detail = str(exc)
        safe_prefixes = ("Gold R", "评测文件缺失或已修改：", "找不到业务数据库", "评测题集", "V3.3B 冻结清单")
        if isinstance(exc, ValueError) and detail.startswith(safe_prefixes):
            print(f"V3.3B failed closed: {detail}", file=sys.stderr)
        else:
            print(f"V3.3B failed closed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
