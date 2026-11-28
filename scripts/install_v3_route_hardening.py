"""Idempotently patch the tracked V3 routing file; refuse unknown local edits.

This adds a *narrow* pre-model raw-identifier export guard and an after-model
prediction-validation fallback. No other V3, V2, SQL or LLM files are changed.
"""
from __future__ import annotations

import argparse
from pathlib import Path

FILE = "app/v3_routing.py"
BACKUP_SUFFIX = ".before_v35_route_hardening.bak"

PATCHES = (
    (
        "from app.sql_tools import REPORTS\n",
        "from app.sql_tools import REPORTS\n"
        "from app.v3_route_guard import reject_raw_identifier_export, extract_complete_prediction_features\n",
    ),
    (
        "只填用户明确提供的字段；缺失时可以传部分字段，预测工具会明确追问。切勿猜测缺失参数",
        "只填用户明确提供的字段；缺失时可以传部分字段，预测工具会明确追问。"
        "若用户已明确给出五项预测特征，即使州代码或数值不合法，仍必须 route 到 delivery_risk_prediction，"
        "按原值交给工具层 Pydantic 校验，不得提前返回 clarify 或 unsupported。切勿猜测缺失参数",
    ),
    (
        '        return {"status": "error", "error": {"code": "invalid_question", "message": "问题不能为空或超过 2000 字"}, "route_usage": None}\n'
        '    try:\n'
        '        raw = backend.invoke(',
        '        return {"status": "error", "error": {"code": "invalid_question", "message": "问题不能为空或超过 2000 字"}, "route_usage": None}\n'
        '    early_rejection = reject_raw_identifier_export(question)\n'
        '    if early_rejection is not None:\n'
        '        return {"status": "unsupported", "message": early_rejection,\n'
        '                "route_usage": None, "routing_ms": round((time.monotonic()-started)*1000, 2)}\n'
        '    try:\n'
        '        raw = backend.invoke(',
    ),
    (
        '    except RoutingError:\n'
        '        return {"status": "error", "error": {"code": "invalid_routing_output", "message": "路由模型未返回受支持的工具选择"}, "route_usage": raw.get("usage")}\n'
        '    return {**parsed, "route_usage": raw.get("usage"), "routing_ms": round((time.monotonic()-started)*1000, 2)}',
        '    except RoutingError:\n'
        '        return {"status": "error", "error": {"code": "invalid_routing_output", "message": "路由模型未返回受支持的工具选择"}, "route_usage": raw.get("usage")}\n'
        '    if parsed["status"] in {"clarify", "unsupported"}:\n'
        '        # Do not guess unknown values. This only handles five unambiguous,\n'
        '        # explicitly stated features; the real prediction tool validates.\n'
        '        complete = extract_complete_prediction_features(question)\n'
        '        if complete is not None:\n'
        '            parsed = {"status": "route", "tool": "delivery_risk_prediction",\n'
        '                      "arguments": {"features": complete}}\n'
        '    return {**parsed, "route_usage": raw.get("usage"), "routing_ms": round((time.monotonic()-started)*1000, 2)}',
    ),
)


def install(root: Path) -> str:
    root = Path(root)
    guard = root / "app" / "v3_route_guard.py"
    target = root / FILE
    if not guard.is_file() or not target.is_file():
        raise RuntimeError("缺少 app/v3_route_guard.py 或 app/v3_routing.py，请先解压完整补丁")
    original_bytes = target.read_bytes()
    has_bom = original_bytes.startswith(b"\xef\xbb\xbf")
    newline = "\r\n" if b"\r\n" in original_bytes else "\n"
    content = original_bytes.decode("utf-8-sig").replace("\r\n", "\n")
    new = content
    changes = 0
    # Compute and validate ALL edits before changing disk contents.
    for old, replacement in PATCHES:
        if new.count(replacement) == 1:
            continue
        if new.count(old) != 1 or new.count(replacement) != 0:
            raise RuntimeError("路由源文件结构不符合当前补丁；为避免覆盖本地修改，已停止")
        new = new.replace(old, replacement, 1)
        changes += 1
    if not changes:
        return "Already installed V3.5 route hardening; no changes"
    backup = target.with_name(target.name + BACKUP_SUFFIX)
    if backup.exists():
        raise RuntimeError(f"已有同名备份，拒绝覆盖：{backup}")
    encoded = ((b"\xef\xbb\xbf" if has_bom else b"")
               + new.replace("\n", newline).encode("utf-8"))
    # Backup is created only after all edits have been validated.
    backup.write_bytes(original_bytes)
    try:
        target.write_bytes(encoded)
    except Exception:
        target.write_bytes(original_bytes)
        raise
    return f"Installed V3.5 route hardening: {target} (backup: {backup})"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    print(install(args.root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
