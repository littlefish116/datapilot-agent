"""DataPilot V3.1A: conservative JSON-safe tool-result contracts.

Validate the shape of tool results before sending them to the V3 answer layer.
These checks do not replace the V2 SQL safety boundary or prove SQL semantics.
"""
from __future__ import annotations

import math
from typing import Any


def _json_scalar(value: Any) -> bool:
    """Values emitted by the current SQLite report/SQL rows are JSON scalars."""
    if value is None or isinstance(value, (str, bool, int)):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _valid_rows(rows: Any) -> bool:
    if not isinstance(rows, list):
        return False
    return all(
        isinstance(row, dict)
        and all(isinstance(key, str) and _json_scalar(value)
                for key, value in row.items())
        for row in rows
    )


def _valid_count(value: Any, actual: int) -> bool:
    # True == 1 in Python: bool must be disallowed explicitly.
    return type(value) is int and value >= 0 and value == actual


def valid_sql_execution(execution: Any) -> bool:
    """V3 SQL tool's successful result must have coherent safe table data."""
    if not isinstance(execution, dict):
        return False
    columns = execution.get("columns")
    rows = execution.get("rows")
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
        return False
    if not _valid_rows(rows):
        return False
    if type(execution.get("truncated")) is not bool:
        return False
    count = execution.get("returned_rows", len(rows))
    return _valid_count(count, len(rows))


def valid_report_result(report: Any) -> bool:
    """V3 fixed report contract, prior to returning data to the web UI."""
    if not isinstance(report, dict):
        return False
    rows = report.get("rows")
    if not _valid_rows(rows) or type(report.get("truncated")) is not bool:
        return False
    return _valid_count(report.get("returned_rows"), len(rows))
