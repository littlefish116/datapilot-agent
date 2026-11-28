"""Deterministic dispatch for the exact four-report contract's monthly metric.

Only simple, unfiltered order late-rate queries with an explicit *purchase*
month or all-months scope are recognized. All other business questions remain
with the existing LLM router and V2 safe-SQL pipeline. This is not a SQL guard.
"""
from __future__ import annotations

import re

# An intentionally narrow full-match, not a substring check. In particular,
# additional metrics, grouping, regional filters and new data sources never
# silently fall back to an inappropriate fixed report.
_SIMPLE_MONTHLY_RATE = re.compile(
    r"(?:请|请帮我|帮我|麻烦)?"
    r"(?:查询|查看|统计|看看|看一下|查一下|查|告诉我|给我)?"
    r"(?:(?:19|20)\d{2}年(?:1[0-2]|0?[1-9])月|每个月|每月|各月|所有月份|全部月份)"
    r"的?"
    r"(?:已交付|已送达)?订单的?"
    r"(?:延期率|延迟率)"
    r"(?:是多少|是多少呢|怎么样|如何|有多高)?"
    r"[。？?!！]*"
)


def fixed_monthly_report_id(question: str) -> str | None:
    """Choose the existing V1 monthly report only on an unambiguous template.

    Deliberately return None for extra constraints; those requests must retain
    the LLM routing/SQL analysis workflow rather than answer from the broad
    fixed report while ignoring the extra conditions.
    """
    if not isinstance(question, str) or len(question) > 2000:
        return None
    # Normalize whitespace only, never strip user terms or filters.
    normalized = re.sub(r"\s+", "", question.strip())
    return "monthly_late_delivery" if _SIMPLE_MONTHLY_RATE.fullmatch(normalized) else None
