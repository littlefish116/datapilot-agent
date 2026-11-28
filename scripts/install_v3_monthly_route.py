"""Idempotent small V3.5.1 patch on top of already-installed V3.5 routing.

Never overwrites arbitrary local changes or the user's first V3.5 backup.
"""
from __future__ import annotations

import argparse
from pathlib import Path

FILE = 'app/v3_routing.py'
BACKUP_SUFFIX = '.before_v351_monthly_route.bak'
PATCHES = (
    (
        'from app.v3_route_guard import reject_raw_identifier_export, extract_complete_prediction_features\n',
        'from app.v3_route_guard import reject_raw_identifier_export, extract_complete_prediction_features\n'
        'from app.v3_monthly_route import fixed_monthly_report_id\n',
    ),
    (
        '    if early_rejection is not None:\n'
        '        return {"status": "unsupported", "message": early_rejection,\n'
        '                "route_usage": None, "routing_ms": round((time.monotonic()-started)*1000, 2)}\n'
        '    try:\n'
        '        raw = backend.invoke(',
        '    if early_rejection is not None:\n'
        '        return {"status": "unsupported", "message": early_rejection,\n'
        '                "route_usage": None, "routing_ms": round((time.monotonic()-started)*1000, 2)}\n'
        '    # Only exact, unfiltered monthly late-rate requests are deterministic.\n'
        '    # The original V1 fixed report remains the only data source.\n'
        '    report_id = fixed_monthly_report_id(question)\n'
        '    if report_id is not None:\n'
        '        return {"status": "route", "tool": "business_report",\n'
        '                "arguments": {"report_id": report_id}, "route_usage": None,\n'
        '                "routing_ms": round((time.monotonic()-started)*1000, 2)}\n'
        '    try:\n'
        '        raw = backend.invoke(',
    ),
)


def install(root: Path) -> str:
    root = Path(root)
    helper = root / 'app' / 'v3_monthly_route.py'
    guard = root / 'app' / 'v3_route_guard.py'
    target = root / FILE
    if not helper.is_file() or not guard.is_file() or not target.is_file():
        raise RuntimeError('缺少 V3.5 原文件或 V3.5.1 新增文件，请确认补丁和安装顺序')
    original = target.read_bytes()
    bom = original.startswith(b'\xef\xbb\xbf')
    newline = '\r\n' if b'\r\n' in original else '\n'
    content = original.decode('utf-8-sig').replace('\r\n', '\n')
    new = content
    count = 0
    for before, after in PATCHES:
        if new.count(after) == 1:
            continue
        if new.count(before) != 1 or new.count(after) != 0:
            raise RuntimeError('app/v3_routing.py 不是兼容的 V3.5 源码，拒绝覆盖本地修改')
        new = new.replace(before, after, 1)
        count += 1
    if count == 0:
        return 'Already installed V3.5.1 monthly routing; no changes'
    backup = target.with_name(target.name + BACKUP_SUFFIX)
    if backup.exists():
        raise RuntimeError(f'已有同名备份，为保护本地修改，拒绝覆盖：{backup}')
    # Do not write or create backup until all replacements have been validated.
    rewritten = (b'\xef\xbb\xbf' if bom else b'') + new.replace('\n', newline).encode('utf-8')
    backup.write_bytes(original)
    try:
        target.write_bytes(rewritten)
    except Exception:
        target.write_bytes(original)
        raise
    return f'Installed V3.5.1 monthly routing: {target} (backup: {backup})'


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    print(install(args.root))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
