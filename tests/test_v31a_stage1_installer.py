"""Installer's surgical source editing checks; no model or database needed."""
from scripts.install_v31a_stage1 import _patch_main, _patch_service


def test_main_patch_contains_finite_bool_and_score_guards():
    src = '''import json\nclass OrderInput:\n    item_value: float = Field(ge=0)\n    @field_validator("customer_state")\n    def x(): pass\n    # 读取延期类别1的评分\n    score = float(\n        model.predict_proba(X)[0, 1]\n    )\n'''
    out = _patch_main(src, "\n")
    assert "allow_inf_nan=False" in out
    assert "reject_boolean_numeric_fields" in out
    assert "math.isfinite(score)" in out
    assert "HTTPException(status_code=503" in out


def test_v3_tool_patch_contains_sql_and_report_contracts():
    src = (
        'from pydantic import ValidationError\n'
        '        if (not isinstance(execution.get("rows"), list)\n'
        '            or not isinstance(execution.get("columns"), list)):\n'
        '            pass\n'
        '        if (not isinstance(raw.get("rows"), list)\n'
        '            or raw.get("returned_rows") != len(raw["rows"])):\n'
        '            pass\n'
    )
    out = _patch_service(src, "\n")
    assert "valid_sql_execution(execution)" in out
    assert "valid_report_result(raw)" in out


def test_installer_preserves_crlf():
    src = ('import json\r\n'
           '    item_value: float = Field(ge=0)\r\n'
           '    @field_validator("customer_state")\r\n'
           '    # 读取延期类别1的评分\r\n'
           '    score = float(\r\n'
           '        model.predict_proba(X)[0, 1]\r\n'
           '    )\r\n')
    out = _patch_main(src, "\r\n")
    assert "\n" not in out.replace("\r\n", "")
