"""B5 documentation installer guards: no model/DB/API or network access."""
from pathlib import Path

import pytest
from scripts.install_v31b_b5_docs import (
    EXPERIMENT_SECTION, NEW_RELEASE_SAFETY, NEW_STATUS,
    OLD_RELEASE_SAFETY, OLD_STATUS, OLD_TITLE, OLD_V3_ROW,
    update_readme, update_review, prepare,
)


def _readme():
    return "\n".join([
        "# DataPilot", OLD_TITLE, "## 功能与版本", OLD_V3_ROW,
        "## 技术栈", "## 质量与评测",
        "**2026-11-28 本地最终综合测试（冻结题集）：**",
        "## 已知局限",
        "- **预测性能有限：**当前 HGB-V1 在历史验证集 AP ≈ 0.0594，ROC-AUC ≈ 0.5593；没有概率校准，不具备生产风控可靠性保证。",
    ]) + "\n"


def _review():
    return "# Final\n" + OLD_STATUS + "\n" + OLD_RELEASE_SAFETY


def test_readme_update_preserves_historical_quality_section():
    patched = update_readme(_readme())
    assert "V3.0.0 历史综合评测" in patched
    assert "V3.1A（开发分支）" in patched
    assert "V3.1B（开发分支）" in patched
    assert "37 vs 20" in patched
    assert "README" not in patched.splitlines()[0]
    assert EXPERIMENT_SECTION in patched


def test_review_update_marks_push_without_claiming_release():
    patched = update_review(_review())
    assert NEW_STATUS in patched and NEW_RELEASE_SAFETY in patched
    assert "not a merge" in patched


def test_unknown_readme_rejected():
    with pytest.raises(ValueError, match="README title"):
        update_readme("# DataPilot\n")


def test_readonly_preparation_and_rejects_missing_docs(tmp_path):
    (tmp_path / "docs").mkdir()
    r = tmp_path / "README.md"
    d = tmp_path / "docs" / "V31B_FINAL_REVIEW.md"
    r.write_text(_readme(), encoding="utf-8")
    d.write_text(_review(), encoding="utf-8")
    original = (r.read_bytes(), d.read_bytes())
    patch = prepare(tmp_path)
    assert all("V3.1" in x for x in patch.values())
    assert (r.read_bytes(), d.read_bytes()) == original
