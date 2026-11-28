"""Safely add the V3.1A Stage 1 input/output guards to the released V3.0.0 code.

Only app/main.py and app/v3_tool_service.py are patched. Refuses unknown
source layouts or the wrong Git branch. Existing backups are never overwritten.
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "feat/v3.1-data-quality-ml"


def _one(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected exactly one source anchor, found {count}; no files changed")
    return source.replace(old, new, 1)


def _patch_main(source: str, nl: str) -> str:
    if "def reject_boolean_numeric_fields(" in source:
        raise RuntimeError("main.py appears already patched; refusing duplicate patch")
    source = _one(source, "import json" + nl, "import json" + nl + "import math" + nl, "main.import")
    source = _one(source, "    item_value: float = Field(ge=0)",
                  "    item_value: float = Field(ge=0, allow_inf_nan=False)", "main.finite")
    insert = nl.join([
        '    @field_validator("purchase_month", "purchase_weekday", "item_count", "item_value", mode="before")',
        "    @classmethod",
        "    def reject_boolean_numeric_fields(cls, value):",
        "        if isinstance(value, bool):",
        '            raise ValueError("布尔值不能用作订单数值特征")',
        "        return value",
        "",
        "",
    ])
    source = _one(source, '    @field_validator("customer_state")',
                  insert + '    @field_validator("customer_state")', "main.bool")
    old_predict = nl.join([
        "    # 读取延期类别1的评分",
        "    score = float(",
        "        model.predict_proba(X)[0, 1]",
        "    )",
    ])
    new_predict = nl.join([
        "    # 读取延期类别1的评分；模型异常不可冒充成功响应",
        "    try:",
        "        score = float(model.predict_proba(X)[0, 1])",
        "        if not math.isfinite(score) or not 0 <= score <= 1:",
        '            raise ValueError("invalid model score")',
        "    except Exception:",
        '        raise HTTPException(status_code=503, detail="预测模型暂时不可用") from None',
    ])
    source = _one(source, old_predict, new_predict, "main.model_score")
    return source


def _patch_service(source: str, nl: str) -> str:
    if "from app.v31a_contracts import " in source:
        raise RuntimeError("v3_tool_service.py appears already patched; refusing duplicate patch")
    source = _one(
        source, "from pydantic import ValidationError" + nl,
        "from pydantic import ValidationError" + nl
        + "from app.v31a_contracts import valid_sql_execution, valid_report_result" + nl,
        "service.import",
    )
    source = _one(
        source,
        'or not isinstance(execution.get("columns"), list)):',
        'or not isinstance(execution.get("columns"), list)' + nl
        + '                    or not valid_sql_execution(execution)):',
        "service.sql",
    )
    source = _one(
        source,
        'or raw.get("returned_rows") != len(raw["rows"])):',
        'or raw.get("returned_rows") != len(raw["rows"])' + nl
        + '                or not valid_report_result(raw)):',
        "service.report",
    )
    return source


def install(root: Path = ROOT) -> str:
    root = Path(root).resolve()
    app = root / "app"
    main = app / "main.py"
    service = app / "v3_tool_service.py"
    contract = app / "v31a_contracts.py"
    if not contract.is_file():
        raise RuntimeError("Missing app/v31a_contracts.py: extract the Stage 1 ZIP first")
    if not main.is_file() or not service.is_file():
        raise RuntimeError("Missing expected V3.0.0 app files")

    original = {path: path.read_bytes() for path in (main, service)}
    if (b"def reject_boolean_numeric_fields(" in original[main]
            and b"from app.v31a_contracts import" in original[service]):
        return "Already installed; no changes"

    # Stage every edit in memory so a failed anchor check never partially writes.
    replacements = {}
    for path, transform in ((main, _patch_main), (service, _patch_service)):
        data = original[path]
        nl = "\r\n" if b"\r\n" in data else "\n"
        source = data.decode("utf-8")
        patched = transform(source, nl)
        replacements[path] = patched.encode("utf-8")

    backups = {path: path.with_name(path.name + ".before_v31a_stage1.bak")
               for path in (main, service)}
    if any(backup.exists() for backup in backups.values()):
        raise RuntimeError("Stage 1 backup already exists; refusing to overwrite")
    for path, backup in backups.items():
        backup.write_bytes(original[path])
    try:
        for path in (main, service):
            path.write_bytes(replacements[path])
    except Exception:
        for path in (main, service):
            path.write_bytes(original[path])
        raise
    return "Installed V3.1A Stage 1 guards; backups created"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    if args.root.resolve() == ROOT.resolve():
        proc = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT,
                              capture_output=True, text=True, check=True)
        branch = proc.stdout.strip()
        if branch != BRANCH:
            raise SystemExit(f"Refusing to patch branch '{branch}'. Switch to {BRANCH} first.")
    print(install(args.root))


if __name__ == "__main__":
    main()
