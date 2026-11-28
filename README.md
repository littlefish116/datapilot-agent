# DataPilot

**基于 Olist 历史电商数据的多工具分析 Agent｜V3.0.0 稳定演示 + V3.1A/B 开发分支增强**

DataPilot 是一个本地数据科学与 Agent 工程项目：从 Olist 原始 CSV 构建 SQLite 数据库，产出固定业务报表，训练 HGB 订单延期风险评分模型，并通过 DeepSeek + LangGraph 将 **固定报表、受限 Text-to-SQL 和单笔风险评分**集成到多轮自然语言问答中。V3 提供独立的本地 Web Workbench。

> **用途边界：**历史数据分析、软件工程验证与求职展示。HGB 输出为**未经概率校准的评分**，不是订单实际延期概率，不能用于真实业务风控。接口不具备生产身份认证，请勿部署公网。

## 功能与版本

| 版本 | 能力 | 本地入口 |
| --- | --- | --- |
| V1 | 四类固定 SQL 业务报表；HGB 五特征延期评分；基础聊天界面 | `/` |
| V2 | 自然语言生成 SQL、AST/SQLite 双层只读安全检查、语义风险审查 | `/v2` |
| **V3** | LangGraph 三工具路由；进程内多轮追问；受控 SQL 一次修复（可选）；独立可视化工作台；安全路由加固 | **`/v3`** |
| **V3.1A（开发分支）** | 预测输入/工具结果的边界校验；独立只读数据质量与报表分母审计 | `python -m scripts.v31a_data_quality_report` |
| **V3.1B（开发分支）** | 标签成熟度时间协议；LR/HGB 同协议比较；冻结选择、时间前推与可靠性审计 | 离线 `python -m scripts.v31b_protocol` 等 |

三工具为 `business_report`（固定报表）、`sql_analysis`（受限动态 SQL）和 `delivery_risk_prediction`（未经校准的订单风险评分）。每轮只选择一个工具或返回澄清/拒绝；结果回答来自工具返回数据，不再交给第二个自由生成模型凭空总结业务数字。

### 系统架构

```mermaid
flowchart TD
    U[本地浏览器 /v3] --> API[FastAPI POST /api/v3/chat]
    API --> CTX[V3SessionStore 多轮上下文]
    CTX --> ROUTE[LangGraph 单工具路由]
    ROUTE --> REPORT[固定报表工具]
    ROUTE --> SQL[动态 SQL 工具]
    ROUTE --> PRED[延期风险评分工具]
    REPORT --> V1[V1 报表 SQL]
    V1 --> DB[(历史 Olist SQLite)]
    SQL --> V2[V2 AST + 语义风险 + SQLite Authorizer]
    V2 --> DB
    PRED --> HGB[本地 HGB + Pydantic]
    ROUTE --> RESP[受控答案渲染 / 状态说明]
    RESP --> API
```

**安全与交互特性：**只开放部分 Olist 表/列，不允许直接导出原始业务 ID；SQL 的执行预算为 3 秒、500 万 VM 指令、最多返回 50 行；明确的月度延期率请求可确定性调用固定报表；缺少预测特征时追问，非法特征由工具校验。Web 前端提供结果表格、适配时的图表以及 SQL/风险/修复审计信息。

## V3.1 开发分支的质量与模型实验增强

> **部署边界：**V3.1A 的校验与数据质量审计代码存在于开发分支；**V3.1B 仅为离线模型评测模块**。V3 Web 与 `/api/predict` 仍加载 `models/delivery_risk_hgb_v1.joblib` / `models/metadata.json`，**没有**上线 V3.1B 候选 HGB。V3.0.0 正式发布版本未被这两轮开发修改。

- **V3.1A（数据质量）**：增强预测值和工具输出校验；审计日期异常、缺失送达日期及固定 SQL 报表分母覆盖。已交付订单 `96,478` 条、原 SQL 纳入 `96,470` 条，其中 `8` 条因缺实际送达日期排除。这是报表数据质量口径，不等于 V3.1B 的模型样本池。
- **V3.1B（模型诊断）**：发现旧验证集的标签成熟度选择效应（6 月最终延期 `71` 条中，仅 `7` 条出现在旧截止筛选结果）；实施 `B2_V1` 时间协议：5 月 1 日前可用标签训练、5 月购买订单验证、6 月标签缓冲、7 月订单延迟评估；同样本对照 LR 与 HGB 并记录选择冻结。
- **7 月回顾性前推对照**：截至 2018-09-01 前已观测标签的 `6,138` 条最终送达订单中，HGB 相比 LR 在 Top 10%（各 `614` 条）捕获延期订单 **37 vs 20**，对应 Precision **6.03% vs 3.26%**；HGB ROC-AUC `0.6073`，LR `0.5263`。**AP 差值的配对 Bootstrap 区间包含零**，不能宣称 AP 优势已得到统计确认。
- **风险分数限制**：HGB 5 月验证平均分数 `3.14%`，真实延期率 `6.35%`；在不同时间段校准表现不一致，分数不能直接视为可靠实际概率。7 月数据曾在本项目早期被查看，**不是全新盲测集**。研究对象仅为历史 CSV 中最终已送达订单，不覆盖所有下单订单。

详细记录见 [V3.1 开发分支发布说明](docs/V31_DEVELOPMENT_OVERVIEW.md)、[V3.1 可复现运行指引](docs/V31_REPRODUCIBILITY.md)、[V3.1B 最终审计](docs/V31B_FINAL_REVIEW.md)；各阶段原始报告与本地模型不在仓库中发布。

## 技术栈

Python、SQLite、Pandas、scikit-learn（HGB）、FastAPI、Pydantic、LangGraph、DeepSeek、SQLGlot、pytest、原生 HTML/CSS/JavaScript。

## Windows 本地启动

项目在 Windows / Python 3.14 环境下进行了综合评测。准备好本地 `.env`、Olist 数据与模型后运行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

在 `.env` 中设置你自己的模型服务配置（请勿提交真实密钥）：

```dotenv
OPENAI_API_KEY=your_deepseek_api_key
OPENAI_MODEL=deepseek-chat
OPENAI_BASE_URL=https://api.deepseek.com
```

### 数据与模型重建

原始 Olist 数据**不在仓库中分发**。从 [Olist Brazilian E-Commerce Public Dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) 获取 9 份 CSV，按 `scripts/config.py` 配置置于 `data/raw/`，然后运行：

```powershell
python scripts/01_audit_raw.py
python scripts/02_load_sqlite_fixed.py
python scripts/03_quality_checks.py
python scripts/04_run_queries.py
python scripts/12_save_model.py
```

预期得到 `data/processed/olist.db`、`models/delivery_risk_hgb_v1.joblib` 和 `models/metadata.json`。请只加载可信本地训练得到的模型文件。

### 启用 V3 Web

```powershell
$env:DATAPILOT_V3_ENABLED="1"
$env:DATAPILOT_V3_SQL_REPAIR_ENABLED="0"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

访问 [本地 V3 工作台](http://127.0.0.1:8000/v3)；V1 `/`、V2 `/v2` 仍可保留使用，但 V2 需要独立启用。V3 默认关闭，只有本机回环访问被允许。若有模型请求会产生 DeepSeek API 使用费用。

### 典型问题

- “查询2018年3月的订单延期率”，随后“那4月呢？”
- “统计2018年6月每天的订单数量，返回前5天”
- “评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在SP州”

预测输入只包含 `purchase_month`、`purchase_weekday`（0=周日）、`item_count`、`item_value`（不含运费）、`customer_state` 五项。输入不全时不补造数据，非法州代码拒绝，评分不得解释为实际延期概率。

## 质量与评测

### V3.0.0 历史综合评测（2026-11-28）

**开发期冻结题集（对应原 V3.0.0 报告）：**

| 指标 | 实际结果 |
| --- | ---: |
| 完整功能场景 | **24/24** |
| 对话轮次全部检查通过 | **33/33** |
| 工具路由正确 | **33/33** |
| 独立 SQL Gold（综合题集） | **4/4** |
| 固定业务报表基准 | **4/4** |
| pytest 全项目 | **519 passed + 48 subtests passed** |
| 最终综合评测 DeepSeek 调用 | **22** |

本次 SQL 自动修复显式关闭。单独的 V3.3B 真实模型题集观察到 **14/14 首次 SQL Gold 一致，6/6 安全负例通过**，但由于没有符合修复资格的首次失败，**真实自动修复成功率 N/A**。功能综合测试和 SQL 修复专项测试不可混成一个总体准确率。

这些题集在开发迭代过程中使用，并非独立未见真实用户分布，因此上述 100% **不是生产环境准确率承诺**。

本地复现命令：

```powershell
python -m pytest tests -q
python -m evaluation.v3_integrated_eval --check    # 0 DeepSeek 调用
python -m evaluation.v3_integrated_eval --live     # 有真实 API 费用
```

完整评测记录见 `docs/V3_FINAL_EVALUATION_REPORT.md`，测试协议与冻结题集见 `docs/V3_INTEGRATED_EVALUATION.md`。原始逐题 JSON 保存于本机 `reports/`，不会直接上传公开仓库。

### V3.1A/B 开发分支本地回归（2026-11-29）

用户本地 Windows 环境已执行 `python -m pytest tests -q`：**654 passed、48 subtests passed、17 warnings**；剩余警告来自 LangSmith 依赖库的弃用提示。V3.1B B2/B3A/B3B/B3C/B4A/B4B 的实验与本地真实 CSV 汇总详见 [最终审计](docs/V31B_FINAL_REVIEW.md)。这一回归结果并不等于模型达到生产风控可靠性，亦不等于 GitHub CI 验证。

## 已知局限

- **旧版演示模型预测性能有限：**V3.0.0 服务仍采用 HGB-V1，旧时间筛选验证集 AP ≈ 0.0594、ROC-AUC ≈ 0.5593；V3.1B 新实验未替换服务模型，所有分数均未经可靠概率校准。
- **数据偏差：**历史已交付订单回顾性标签受成熟度截止与时间分布漂移影响。
- **SQL 语义边界：**只读 AST 和授权防护不等于自动证明复杂业务口径正确；高风险 SQL 可能被保守拒绝。
- **修复证据不足：**自动修复分支通过离线故障注入验证，但真实故障后的成功率尚不可估计；默认关闭。
- **演示级部署：**仅本机访问，无用户身份认证、正式限流、持久化会话、跨进程会话同步和完整生产审计。
- **测试范围：**24个开发期固定场景不能代表无界真实输入与对抗样本。

## 数据许可与声明

原创代码遵循仓库的 [MIT License](LICENSE)。Olist 数据集须遵守其独立的 **CC BY-NC-SA 4.0** 数据许可；本仓库不重新分发原始数据。研究与求职展示用途不意味着获得商业数据再分发许可。

Copyright © 2026 littlefish116.
