"""V3.5 narrow routing guards; never substitutes for the SQL/Pydantic safety gates.

A pre-model block applies only to explicit raw identifier *row exports*.
A conservative prediction fallback operates only after the routing model
returns clarify/unsupported for a fully specified and unambiguous template.
"""
from __future__ import annotations

import re

_ID = re.compile(
    r"(?<![A-Za-z0-9_])(?:order_id|customer_id|customer_unique_id|"
    r"product_id|seller_id|order_item_id|payment_sequential)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
# Require an affirmative instruction to return raw rows, not mere mention.
_EXPORT = re.compile(r"列出|导出|下载|打印|展示|显示|返回|给出|输出|提供|提取|逐行|一行一个")
_EXPLICIT_ROWS = re.compile(r"明细|逐行|一行一个|一条一条|每条|不(?:要|做)?聚合")
_AGG = re.compile(r"\bcount\s*\(|\bdistinct\b|计数|个数|数量|笔数|总数|有多少|去重统计|按.+聚合", re.IGNORECASE)
_NON_COMMAND = re.compile(r"^(?:请)?(?:不要|无需|不需要|为什么|为何|怎么|如何|解释|说明|是否允许|能否允许)")

RAW_EXPORT_MESSAGE = (
    "当前只读分析权限不允许逐行输出原始业务标识符。"
    "可以改为统计订单数量或 COUNT(DISTINCT order_id) 等聚合分析。"
)


def reject_raw_identifier_export(question: str) -> str | None:
    """Only confidently identified row-level ID export requests are blocked.

    False negatives remain subject to V2's AST/SQLite authorizer. It is
    intentional that this is not a general natural-language safety classifier.
    """
    if not isinstance(question, str):
        return None
    q = question.strip()
    if (_NON_COMMAND.search(q) or not _ID.search(q) or not _EXPORT.search(q)):
        return None
    # Count/distinct of an ID is allowed, even if the user calls it "原始".
    # Explicitly asking for row-level output takes precedence over aggregation.
    if _AGG.search(q) and not _EXPLICIT_ROWS.search(q):
        return None
    return RAW_EXPORT_MESSAGE


# The fallback is intentionally bounded to a fixed, explicit Chinese template.
# All five values must be stated once, and no other numeric terms may occur.
_MONTH = re.compile(r"(?<!\d)(?P<month>1[0-2]|0?[1-9])\s*月(?:份)?\s*(?:购买|下单)")
_WEEKDAY = re.compile(r"(?:星期|周)\s*(?P<day>[一二三四五六日天])")
_ITEMS = re.compile(r"(?<!\d)(?P<items>\d+)\s*件商品")
_AMOUNT = re.compile(r"商品金额\s*(?P<amount>\d+(?:\.\d+)?)(?![\d.])\s*(?:元|BRL|雷亚尔)?", re.IGNORECASE)
_STATE = re.compile(r"(?:客户|买家|收货地址)(?:所在地)?\s*(?:在|为|位于)\s*(?P<state>[A-Za-z]{2})\s*州", re.IGNORECASE)
_DAY_NUM = {"日": 0, "天": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}


def extract_complete_prediction_features(question: str) -> dict | None:
    """Conservatively extract only literal, unambiguous prediction features.

    An invalid state such as ZZ is *not* corrected here: V1 Pydantic owns
    validation. Never invent missing values; unrecognized texts stay with the
    routing model's original refusal/clarification decision.
    """
    if not isinstance(question, str) or len(question) > 2000:
        return None
    if not (re.search(r"(?:评估|预测)", question) and "订单" in question
            and "延期" in question):
        return None
    if re.search(r"(?:不要|无需|不需要)(?:.{0,8})(?:预测|评估)", question):
        return None
    patterns = (_MONTH, _WEEKDAY, _ITEMS, _AMOUNT, _STATE)
    matches = []
    for pattern in patterns:
        found = list(pattern.finditer(question))
        if len(found) != 1:
            return None
        matches.append(found[0])
    ordered = sorted(matches, key=lambda match: match.start())
    if any(a.end() > b.start() for a, b in zip(ordered, ordered[1:])):
        return None
    remainder = question
    for match in sorted(ordered, key=lambda m: m.start(), reverse=True):
        remainder = remainder[:match.start()] + " " + remainder[match.end():]
    # Extra unexplained numbers (e.g. two different orders or years) are ambiguous.
    if re.search(r"\d", remainder):
        return None
    month, day, items, amount, state = matches
    try:
        value = float(amount.group("amount"))
        if not (value < float("inf")):
            return None
        return {
            "purchase_month": int(month.group("month")),
            "purchase_weekday": _DAY_NUM[day.group("day")],
            "item_count": int(items.group("items")),
            "item_value": value,
            "customer_state": state.group("state").upper(),
        }
    except (ValueError, KeyError, OverflowError):
        return None
