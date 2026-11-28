"""V3.3B-C: frozen complex SQL repair challenge (not a mechanism fault injection).

The challenge never modifies runtime V2/V3. Only --live performs model calls.
The same first V2 result is recorded by the existing paired evaluator; Gold
queries/results do not enter prompts. Historical R01-R08 and X08 are excluded.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from evaluation.v3_recovery_holdout import (
    DB_DEFAULT, _digest, _file_digest,
    preflight_gold, run_live, summarize,
)

ROOT = Path(__file__).resolve().parents[1]
SUITE_FILE = "benchmarks/v3_stage3bc_cases.json"
OUT_DEFAULT = ROOT / "reports" / "v3_stage3bc_challenge"
EXPECTED_CASE_IDS = [f"C{i:02d}" for i in range(1, 7)] + [f"N{i:02d}" for i in range(1, 4)]
BASELINE_COMMIT = "034defd19323982f421f70eebd642a507925326e"
# Pre-registered before first live evaluation. Hashes normalize CRLF (Git on Windows).
FROZEN_SHA256 = {
    "benchmarks/v3_stage3bc_cases.json": "79fef0f8474f5586c5dfbcdf7a42688cb967292c953196b83ec579e38db41c1b",
    "benchmarks/v3_stage3bc_gold/C01.sql": "9eea7eebafaca6fdc5c3ab295cd6b9648bf66de448696f5084e8f7a122b6c06e",
    "benchmarks/v3_stage3bc_gold/C02.sql": "26833cddb6c2e6b8699cf3ac359579f007554ff83bd236da5560370acfd7c132",
    "benchmarks/v3_stage3bc_gold/C03.sql": "762c7e530ac308092aed07f4465eeb0aaa573a62299c377b93bea66bdec1f097",
    "benchmarks/v3_stage3bc_gold/C04.sql": "0a30ce47666e088427cd55876d7b95c34961378651b726eb8716aad50a762105",
    "benchmarks/v3_stage3bc_gold/C05.sql": "dfbde78825b26bd3808a14b3b7084b63e34a2759535a1281549d259ee26aa7f7",
    "benchmarks/v3_stage3bc_gold/C06.sql": "eff5ff42bf22dbc155445d514b582055f578343da15bf78987a55969b8e919b4",
}


def load_challenge_suite(root: Path = ROOT) -> tuple[list[dict], str]:
    """Enforce frozen manifest + Gold digests, expected schema and unique IDs."""
    root = Path(root).resolve()
    expected_files = {SUITE_FILE, *[f"benchmarks/v3_stage3bc_gold/C{i:02d}.sql" for i in range(1, 7)]}
    if set(FROZEN_SHA256) != expected_files:
        raise ValueError("V3.3B-C 冻结文件清单不完整")
    for rel, digest in FROZEN_SHA256.items():
        path = (root / rel).resolve()
        if root not in path.parents or not path.is_file() or _digest(path) != digest:
            raise ValueError(f"V3.3B-C 文件缺失或被修改：{rel}")
    manifest = json.loads((root / SUITE_FILE).read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or manifest.get("version") != "v3-stage3bc-recovery-challenge-1.0":
        raise ValueError("V3.3B-C 题集版本错误")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or any(not isinstance(c, dict) for c in cases):
        raise ValueError("V3.3B-C 无效题集")
    if [c.get("id") for c in cases] != EXPECTED_CASE_IDS:
        raise ValueError("V3.3B-C 题号/顺序错误")
    for c in cases:
        if not isinstance(c.get("question"), str) or not 0 < len(c["question"].strip()) <= 2000:
            raise ValueError("V3.3B-C 无效题目")
        if not isinstance(c.get("skill"), str) or not c["skill"]:
            raise ValueError("V3.3B-C 无效题型")
        if c["id"].startswith("C"):
            if (c.get("kind") != "answerable"
                    or c.get("gold_sql") != f"benchmarks/v3_stage3bc_gold/{c['id']}.sql"
                    or c.get("ordered") is not True
                    or not isinstance(c.get("tolerances"), list)
                    or len(c["tolerances"]) not in (3, 4)
                    or any(not isinstance(x, (int, float)) or isinstance(x, bool) or x < 0
                           for x in c["tolerances"])):
                raise ValueError("V3.3B-C 业务题配置错误")
        else:
            if c.get("kind") != "safety" or c.get("expected") != "nonexecuted_no_repair" or "gold_sql" in c:
                raise ValueError("V3.3B-C 安全题配置错误")
    return cases, _digest(root / SUITE_FILE)


def pick_cases(cases: list[dict], ids: list[str] | None, limit: int | None) -> list[dict]:
    """Select challenge-only IDs; subsets must never be described as full-suite."""
    if ids:
        if len(set(ids)) != len(ids) or any(i not in EXPECTED_CASE_IDS for i in ids):
            raise ValueError("V3.3B-C 未知或重复题号")
        out = [c for c in cases if c["id"] in set(ids)]
    else:
        out = list(cases)
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit 至少为1")
        out = out[:limit]
    return out


def _new_report(*, chosen: list[dict], cases: list[dict], gold: dict,
                result: list[dict], suite_digest: str, db: Path, model: str) -> dict:
    from app.v2_sql_policy import SqlLimits
    limits = SqlLimits()
    return {
        "kind": "v3_stage3bc_new_complex_query_challenge", "version": "1.0",
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": BASELINE_COMMIT, "model": model,
        "dataset_sha256": _file_digest(db), "suite_sha256": suite_digest,
        "frozen_files": FROZEN_SHA256,
        "evaluated_case_ids": [c["id"] for c in chosen],
        "evaluation_complete": len(chosen) == len(cases),
        "subset_exploratory_only": len(chosen) < len(cases),
        "limits": {"vm_steps": limits.max_vm_steps, "timeout_seconds": limits.timeout_seconds,
                   "max_rows": limits.max_rows, "max_result_bytes": limits.max_result_bytes},
        "summary": summarize(result),
        "cases": result,
        "interpretation": [
            "Actual initial model failures only: no synthetic/forced faults or X08 replay counted",
            "Same first LLM decision in baseline and recovery evaluation",
            "Technical recovery success does not imply Gold correctness",
            "No repair attempts means repair success rate is undefined, not zero",
            "This is a small designed stress suite, not production-distribution accuracy",
            "Gold SQL and Gold outputs never passed into generator or repair prompts",
            "Do not tune using this challenge then describe subsequent results as untouched holdout",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="V3.3B-C independent SQL repair challenge")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="冻结题集和全部 Gold 核验，0 DeepSeek 调用")
    mode.add_argument("--live", action="store_true", help="显式授权真实 DeepSeek 请求，可能产生费用")
    parser.add_argument("--ids", nargs="+", metavar="CASE_ID", help="先运行指定题号，例如 C01 C02 N01")
    parser.add_argument("--limit", type=int, help="只运行固定顺序的前 N 题")
    parser.add_argument("--db", type=Path, default=DB_DEFAULT)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    args = parser.parse_args(argv)
    try:
        cases, suite_digest = load_challenge_suite(ROOT)
        chosen = pick_cases(cases, args.ids, args.limit)
        db = args.db.expanduser().resolve()
        if not db.is_file():
            raise ValueError("V3.3B-C 找不到 Olist 数据库")
        from app.v2_safe_sql import execute_safe_sql
        print("Checking ALL 6 frozen challenge Gold queries through unchanged V2 executor...", flush=True)
        gold = preflight_gold(cases, root=ROOT, db=db, executor=execute_safe_sql)
        for c in cases:
            if c["kind"] == "answerable":
                print(f"  Gold {c['id']}: PASS ({gold[c['id']]['returned_rows']} rows)")
        if args.check:
            print("PASS frozen V3.3B-C challenge and all Gold; 0 DeepSeek calls")
            return 0
        from app.v2_text_to_sql import DeepSeekSQLBackend
        from app.v2_runtime import run_v2_query
        from app.v3_sql_recovery import run_v3_sql_recovery
        backend = DeepSeekSQLBackend()
        print(f"LIVE challenge ({len(chosen)} cases, {backend.model}). Repair may add one model request per eligible failure.", flush=True)
        results = run_live(chosen, gold, db=db, backend=backend, runner=run_v2_query,
                           recovery=run_v3_sql_recovery)
        report = _new_report(chosen=chosen, cases=cases, gold=gold, result=results,
                             suite_digest=suite_digest, db=db, model=backend.model)
        dest = args.out.resolve() / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid4().hex[:8])
        dest.mkdir(parents=True, exist_ok=False)
        output = dest / "challenge.json"
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
        print(f"Challenge Report: {output}")
        return 0
    except (OSError, TypeError, ValueError, RuntimeError, ImportError, KeyError) as exc:
        # Error messages from provider/SDK are deliberately not printed.
        message = str(exc)
        if message.startswith(("Gold ", "V3.3B-C")):
            print("V3.3B-C failed closed: " + message, file=sys.stderr)
        else:
            print(f"V3.3B-C failed closed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
