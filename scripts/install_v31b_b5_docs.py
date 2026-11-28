"""B5 documentation-only integration into the V3.1B development branch.

Dry-run by default; --apply is opt-in. The two existing Markdown files are
updated by guarded, exact anchors, so unrelated README content is preserved.
Never changes model code, evaluation reports, model artifacts, or Git state.
"""
from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

OLD_TITLE = "**基于 Olist 历史电商数据的多工具分析 Agent｜v3.0.0**"
NEW_TITLE = "**基于 Olist 历史电商数据的多工具分析 Agent｜V3.0.0 稳定演示 + V3.1A/B 开发分支增强**"

OLD_V3_ROW = "| **V3** | LangGraph 三工具路由；进程内多轮追问；受控 SQL 一次修复（可选）；独立可视化工作台；安全路由加固 | **`/v3`** |"
NEW_V31_ROWS = """| **V3.1A（开发分支）** | 预测输入/工具结果的边界校验；独立只读数据质量与报表分母审计 | `python -m scripts.v31a_data_quality_report` |
| **V3.1B（开发分支）** | 标签成熟度时间协议；LR/HGB 同协议比较；冻结选择、时间前推与可靠性审计 | 离线 `python -m scripts.v31b_protocol` 等 |"""

EXPERIMENT_SECTION = """## V3.1 开发分支的质量与模型实验增强

> **部署边界：**V3.1A 的校验与数据质量审计代码存在于开发分支；**V3.1B 仅为离线模型评测模块**。V3 Web 与 `/api/predict` 仍加载 `models/delivery_risk_hgb_v1.joblib` / `models/metadata.json`，**没有**上线 V3.1B 候选 HGB。V3.0.0 正式发布版本未被这两轮开发修改。

- **V3.1A（数据质量）**：增强预测值和工具输出校验；审计日期异常、缺失送达日期及固定 SQL 报表分母覆盖。已交付订单 `96,478` 条、原 SQL 纳入 `96,470` 条，其中 `8` 条因缺实际送达日期排除。这是报表数据质量口径，不等于 V3.1B 的模型样本池。
- **V3.1B（模型诊断）**：发现旧验证集的标签成熟度选择效应（6 月最终延期 `71` 条中，仅 `7` 条出现在旧截止筛选结果）；实施 `B2_V1` 时间协议：5 月 1 日前可用标签训练、5 月购买订单验证、6 月标签缓冲、7 月订单延迟评估；同样本对照 LR 与 HGB 并记录选择冻结。
- **7 月回顾性前推对照**：截至 2018-09-01 前已观测标签的 `6,138` 条最终送达订单中，HGB 相比 LR 在 Top 10%（各 `614` 条）捕获延期订单 **37 vs 20**，对应 Precision **6.03% vs 3.26%**；HGB ROC-AUC `0.6073`，LR `0.5263`。**AP 差值的配对 Bootstrap 区间包含零**，不能宣称 AP 优势已得到统计确认。
- **风险分数限制**：HGB 5 月验证平均分数 `3.14%`，真实延期率 `6.35%`；在不同时间段校准表现不一致，分数不能直接视为可靠实际概率。7 月数据曾在本项目早期被查看，**不是全新盲测集**。研究对象仅为历史 CSV 中最终已送达订单，不覆盖所有下单订单。

详细记录见 [V3.1 开发分支发布说明](docs/V31_DEVELOPMENT_OVERVIEW.md)、[V3.1 可复现运行指引](docs/V31_REPRODUCIBILITY.md)、[V3.1B 最终审计](docs/V31B_FINAL_REVIEW.md)；各阶段原始报告与本地模型不在仓库中发布。
"""

CURRENT_QA = """### V3.1A/B 开发分支本地回归（2026-11-29）

用户本地 Windows 环境已执行 `python -m pytest tests -q`：**654 passed、48 subtests passed、17 warnings**；剩余警告来自 LangSmith 依赖库的弃用提示。V3.1B B2/B3A/B3B/B3C/B4A/B4B 的实验与本地真实 CSV 汇总详见 [最终审计](docs/V31B_FINAL_REVIEW.md)。这一回归结果并不等于模型达到生产风控可靠性，亦不等于 GitHub CI 验证。
"""

OLD_STATUS = "**Status:** release candidate; **local acceptance and Git push pending**."
NEW_STATUS = "**Status:** V3.1B experimental development branch pushed at baseline commit `bad9d6f` (2026-11-29); local acceptance: **654 pytest passed, 48 subtests passed**."

OLD_RELEASE_SAFETY = """## 6. Git release safety

Only stage reviewed V3.1B sources/docs/tests by **explicit path**. `reports/` and candidate `.joblib` files are ignored; `models/delivery_risk_v31b_b3a_manifest.json` and historical `.bak`/temporary files may be untracked, so do **not** use `git add .` or `git add -A`.

First commit any uncommitted B4A source/test/docs; then commit the B4B source change, regression tests and review doc. Review `git diff --cached --stat`, run the full tests, and push the development branch only after confirming the target remote. V3.0.0 remains untouched. V3.1B is a documented experimental release candidate, not an upgrade of deployed inference.
"""

NEW_RELEASE_SAFETY = """## 6. Git and artifact state (updated after B4B)

The V3.1B development branch was pushed to GitHub as `feat/v3.1b-model-diagnostics`, reaching commit `bad9d6f` after five V3.1B development commits. The user's post-push `git status -sb` showed the local branch tracking the remote at that commit, with only historical backups and a generated model manifest untracked. **This is not a merge into the default branch or a new V3.0.0 release.** A later B5 documentation-only commit may advance the development branch.

Stage reviewed sources/docs/tests by **explicit path**. `reports/` and candidate `.joblib` files are ignored; `models/delivery_risk_v31b_b3a_manifest.json` and historical `.bak`/temporary files are local and may be untracked. Do **not** use `git add .` or `git add -A`. Candidate artifacts, original CSVs, private `.env` and full local reports are not published. The V3.0.0 serving model and metadata remain unchanged.
"""


def replace_once(src: str, old: str, new: str, label: str) -> str:
    count = src.count(old)
    if count != 1:
        raise ValueError(f"{label}: expected exactly one original anchor, got {count}; do not overwrite custom edits")
    return src.replace(old, new, 1)


def update_readme(source: str) -> str:
    s = replace_once(source, OLD_TITLE, NEW_TITLE, "README title")
    s = replace_once(s, OLD_V3_ROW, OLD_V3_ROW + "\n" + NEW_V31_ROWS, "README version table")
    s = replace_once(s, "## 技术栈\n", EXPERIMENT_SECTION + "\n## 技术栈\n", "README technology section")
    s = replace_once(
        s, "**2026-11-28 本地最终综合测试（冻结题集）：**",
        "### V3.0.0 历史综合评测（2026-11-28）\n\n**开发期冻结题集（对应原 V3.0.0 报告）：**",
        "README historical metrics",)
    s = replace_once(s, "## 已知局限\n", CURRENT_QA + "\n## 已知局限\n", "README limits section")
    s = replace_once(s,
        "- **预测性能有限：**当前 HGB-V1 在历史验证集 AP ≈ 0.0594，ROC-AUC ≈ 0.5593；没有概率校准，不具备生产风控可靠性保证。",
        "- **旧版演示模型预测性能有限：**V3.0.0 服务仍采用 HGB-V1，旧时间筛选验证集 AP ≈ 0.0594、ROC-AUC ≈ 0.5593；V3.1B 新实验未替换服务模型，所有分数均未经可靠概率校准。",
        "README legacy model limit")
    return s


def update_review(source: str) -> str:
    s = replace_once(source, OLD_STATUS, NEW_STATUS, "review status")
    return replace_once(s, OLD_RELEASE_SAFETY, NEW_RELEASE_SAFETY, "review git status")


def prepare(root: Path) -> dict[Path, str]:
    inputs = [root / "README.md", root / "docs" / "V31B_FINAL_REVIEW.md"]
    for path in inputs:
        if not path.is_file():
            raise FileNotFoundError(f"required checked-in file missing: {path}")
    original_readme = inputs[0].read_text(encoding="utf-8")
    original_review = inputs[1].read_text(encoding="utf-8")
    return {inputs[0]: update_readme(original_readme),
            inputs[1]: update_review(original_review)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="validate anchors only (default)")
    mode.add_argument("--apply", action="store_true", help="write the two reviewed Markdown updates")
    parser.add_argument("--root", type=Path, default=ROOT, help="project root, for test fixture use")
    args = parser.parse_args(argv)
    try:
        updated = prepare(args.root)
        required_new = [args.root / "docs" / "V31_DEVELOPMENT_OVERVIEW.md",
                        args.root / "docs" / "V31_REPRODUCIBILITY.md"]
        for p in required_new:
            if not p.is_file():
                raise FileNotFoundError(f"B5 documentation file missing: {p}")
        for path in updated:
            print("READY:", path.relative_to(args.root))
        if args.apply:
            for path, content in updated.items():
                path.write_text(content, encoding="utf-8", newline="\n")
            print("B5 documentation integration applied. Review git diff before committing.")
        else:
            print("Dry-run only. No files changed. Run with --apply to update README and review.")
        return 0
    except (OSError, ValueError) as exc:
        print(f"B5 integration stopped safely: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
