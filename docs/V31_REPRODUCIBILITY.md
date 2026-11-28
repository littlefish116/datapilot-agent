# DataPilot V3.1A/B — Windows 复现指引（开发分支）

> 本指南用于在**干净工作目录**复现开发分支的审计代码与实验流程；它**不是**让已经有冻结报告和候选模型的工作区重复训练、覆盖产物。执行前请先阅读文件存在性与指纹防覆盖说明。

## 0. 版本与环境

- 仓库：`littlefish116/datapilot-agent`，分支 `feat/v3.1b-model-diagnostics`。B4B 基准提交 `bad9d6f`，之后可能叠加 B5 纯文档同步提交。
- 开发环境在 Windows、项目的 `requirements.txt` 所列依赖下验收。不要将 CI 通过等同于用户本地运行通过。
- 数据许可独立遵守 Olist 的 **CC BY-NC-SA 4.0**；不要向公共仓库上传原始 CSV、SQLite、密钥或未经审核的模型二进制。

```powershell
# 在新克隆的仓库中运行（已有目录不要重复 clone）
git switch feat/v3.1b-model-diagnostics
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest tests -q
```

## 1. 重建数据（仅新工作区）

按根 README 将 Olist 的 9 份 CSV 放入 `data/raw/`，并依据 `scripts/config.py` 核对命名和位置，再运行：

```powershell
python scripts/01_audit_raw.py
python scripts/02_load_sqlite_fixed.py
python scripts/03_quality_checks.py
python scripts/04_run_queries.py
```

检查 `data/processed/olist.db`、`reports/sql/09_delivery_risk_labels.csv` 和 `reports/sql/11_order_features.csv` 存在。两个 CSV 是**最终已送达**的历史订单导出，不是所有下单订单。在原始输入不同、SQL 或依赖版本变化时，样本数量和 SHA-256 可能不同；不要为对齐旧报告而随意覆盖冻结模型或报告。

## 2. V3.1A 只读数据质量审计

```powershell
python -m scripts.v31a_data_quality_report `
  --db data/processed/olist.db `
  --out reports/v31a/quality_olist.json
```

这一步只读 SQLite，不训练模型，也不调用 DeepSeek。`96,478` 条已交付订单、`96,470` 条 SQL 可用、`8` 条缺实际送达日期是**先前本地数据结果**，应当对照本次真实输出而非直接硬编码为普适事实。

## 3. V3.1B：固定顺序的实验链

严格按照 B2 → B3A → 保存候选 → B3B 冻结 → B3C 前推 → B4A 可靠性审计执行。B3C 的 7 月结果**不能**再反向决定模型选择。

```powershell
# B2：只读协议与样本覆盖
python -m scripts.v31b_protocol `
  --data-dir reports/sql `
  --out reports/v31b/b2_real.json

# B3A：同协议模型对照，只生成指标报告
python -m scripts.v31b_compare_models `
  --data-dir reports/sql --bootstrap 400 `
  --out reports/v31b/b3a_validation.json

# B3A：同配置另一次训练，显式保存候选与 manifest
python -m scripts.v31b_compare_models `
  --data-dir reports/sql --bootstrap 400 `
  --out reports/v31b/b3a_validation_saved.json `
  --save-candidates

# B3B：核验候选/数据指纹，按验证期目标冻结选择
python -m scripts.v31b_freeze_selection `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --candidate-dir models --bootstrap 800 `
  --out reports/v31b/b3b_frozen_selection.json

# B3C：只对冻结模型做 7 月回顾性时间前推评分
python -m scripts.v31b_evaluate_forward `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --frozen-lock reports/v31b/b3b_frozen_selection.json `
  --candidate-dir models --bootstrap 400 `
  --out reports/v31b/b3c_july_forward.json

# B4A：分数可靠性诊断，不拟合校准器
python -m scripts.v31b_reliability_audit `
  --data-dir reports/sql `
  --validation-report reports/v31b/b3a_validation.json `
  --frozen-lock reports/v31b/b3b_frozen_selection.json `
  --forward-report reports/v31b/b3c_july_forward.json `
  --candidate-dir models --bins 10 `
  --out reports/v31b/b4a_reliability_audit.json
```

**防覆盖规则：**B3A/B3B/B3C/B4A 对已有报告和候选文件实施拒绝覆盖，不能为了“重新运行成功”随意删除或替换已有结果。若已经在当前工作区完成这些实验，**跳过以上重训练/生成命令**，只检查现有报告和锁定文件。使用 `joblib.load` 只加载你自己生成或可信的模型文件；SHA-256 用于一致性验证，不证明下载文件来源可信。

## 4. 本地只读核对现有产物

```powershell
Get-ChildItem reports/v31b/ -File | Select-Object Name, Length
Get-ChildItem models/delivery_risk_v31b_b3a* -File | Select-Object Name, Length

# 查看冻结选择，不重新调用训练或评估脚本
(Get-Content reports/v31b/b3b_frozen_selection.json -Raw -Encoding UTF8 |
  ConvertFrom-Json).selected_model

# 全量离线测试
python -m pytest tests -q
```

先前用户本地回归：`654 passed, 48 subtests passed, 17 warnings`（B4B 基准）。本指南不承诺其他机器与依赖环境将得到完全相同的性能结果。

## 5. 实验结果的正确描述

- 5 月验证 HGB Top 10% 捕获 `90` 条延期订单，LR 为 `54`；7 月前推 HGB `37/614`，LR `20/614`。
- 在 7 月 HGB ROC-AUC `0.6073`，但 AP 仅 `0.0520`；对 LR 的 AP 优势置信区间跨过零。
- 7 月曾被早期项目分析，不是完全未见的测试集。
- HGB 5 月风险分数整体偏低，不能将模型输出表述为实际延期概率。
- V3.0.0 API 和 Web 当前仍使用历史 HGB-V1，不加载新候选模型。
