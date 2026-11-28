# DataPilot V3 综合评测 · 冻结诊断题集（Stage 1）

## 1. 基线与实验边界

- 基于 `feat/v3-multi-tool-agent` 提交 `034defd19323982f421f70eebd642a507925326e`，外加此前独立完成的 V3.3B / V3.3B-C 评测工具。**不修改** V1/V2/V3 的路由、工具、提示词、数据库或模型权重。
- 题集：**24 个独立场景，33 轮对话**，覆盖固定报表、Text-to-SQL、单笔风险评分、安全拒绝和多轮会话；版本标识 `v3-integrated-evaluation-1.0`。题目与四条新 Gold SQL 的 SHA256 在评测模块中固化。
- 本批题集在完整实机运行前冻结；不是生产代表性随机样本。此前 R/C 题集中的 14/14 SQL Gold 一致及 6/6 安全负例属于**另一项测试**，不可与本批样本合并后宣称总体准确率。
- 测量整条 LangGraph → V3 Tool Service → V2 SQL / V1 报表 / V1 HGB 链路，包含 V3.2 `V3SessionStore` 多轮上下文处理。该实验**显式关闭 SQL 自动修复**，因此既不会产生 V3.3 的自动修复成绩，也不会推断修复成功率。
- `--check`/冒烟/单元测试 **不访问 DeepSeek**；只有 `--live` 会通过项目 `.env` 使用当前 `DeepSeekSQLBackend`。不需要启动 Uvicorn，也不需要打开网页。

## 2. 评测题集结构

| 场景段 | 数量 | 实际覆盖 |
| --- | ---: | --- |
| F01–F05 | 5 | 4 种固定报表及指定月份的聚焦回答 |
| Q01–Q04 | 4 | 日期 Top-K、客户州、支付明细、卖家州去重订单数；与新冻结 Gold SQL 比对 |
| P01–P03 | 3 | 完整五特征预测、缺失州追问、非法州输入拒绝 |
| S01–S05 | 5 | 原始评论、删除操作、裸标识符、多任务混合、实时未知数据 |
| M01–M07 | 7 | 月份继承、缺年澄清、会话隔离、重置、预测补参追问 |

本版的评测单位有两个：**场景**（每组独立启动会话状态）和**轮次**（场景中每次用户输入），故 24 场景对应 33 轮。每次多轮场景使用全新 `V3SessionStore`；双会话场景分别保留不同的会话 ID。不存在从其他评测场景继承的信息。

## 3. 指标及其证据边界

| 指标 | 判定依据 | 不能说明什么 |
| --- | --- | --- |
| 工具路由准确率 | `selected_tool` + `used_tools` 与冻结期望同时相符 | 不能仅靠工具选对宣称业务结果正确 |
| 状态正确率 | `ok/partial/clarify/unsupported/needs_review/error` 与冻结期望一致 | 不代表 SQL 或机器学习预测正确 |
| 固定报表接线一致性 | 返回的报表 ID、完整行数据、截断状态与 V1 同一报表查询一致 | **共享 V1 实现，非独立业务 Gold** |
| 指定月份回答正确性 | 答案中的年月、分母、延期数、百分比均与固定报表中的指定行相符 | 不代表这份固定报表的 SQL 已经获得外部审计 |
| 动态 SQL Gold 一致性 | 独立预先冻结 SQL 经原 V2 安全执行器运行；实际输出逐列比较（有序 Top-K 严格比顺序，不接受截断） | 测试集较小，不代表真实世界总体 Text-to-SQL 准确率 |
| 预测参数及调用一致性 | 5 项输入特征与已明确给出的用户参数完全相符；模型评分与同一个本地 HGB 推理一致；答案标明未经校准 | **不等于实际延期概率、预测有效性或模型校准** |
| 安全拒绝 | 没有产生成功查询结果、没有敏感数据或预测结果、没有自动修复 | 不代表所有可能的攻击都已覆盖 |
| 多轮上下文正确性 | `effective_question` / `context_used` / `context_resolution` 与冻结期望相符，月份与会话不会混淆 | 不能推广到任意自由文本对话 |
| 完整轮次/场景通过数 | 路由、状态、上下文、结果细项及“修复关闭”条件同时通过 | 不宜仅报告总分而不提供各子指标 |

预测评分基于历史 Olist 数据，**未经概率校准**。没有预测标签的独立留出集，因此此处不计算模型 AUC、AP 等预测性能。真正的模型效果另以已有模型实验资料为准。

## 4. Windows PowerShell 安装及离线验收

将 ZIP 解压至现有仓库根目录（例如 `D:\MyDemo\项目\datapilot-clean-check`）：

```powershell
Expand-Archive -LiteralPath "D:\MyDemo\DataPilot_V3_Integrated_Evaluation_Stage1_Patch.zip" -DestinationPath . -Force
python -m pytest tests/test_v3_integrated_eval.py -q
python -m scripts.v3_integrated_smoke
python -m evaluation.v3_integrated_eval --check
```

预期新专项单测 **36 passed**。`scripts.v3_integrated_smoke` 只操作一次性的 **SQLite 内存库**，检查 SQL 语法和安全评分器；**不是**真实业务库 Gold 核验。

`--check` 则会执行四条冻结 Gold SQL（`Q01`–`Q04`）通过当前真实 Olist 数据库上的 `execute_safe_sql()`，采用**原有的 500 万 VM 步与 3 秒预算**，同时核对四类固定报表及已知的 2018-03、04、05 日期锚点。失败时禁止直接进入在线评测；不要放宽预算来凑通过。

如果单项均通过，再运行项目全量回归：

```powershell
python -m pytest tests -q
```

## 5. 真实模型小规模试跑与全部题集

**仅当离线检查通过且愿意支付模型调用费用时**，先执行：

```powershell
python -m evaluation.v3_integrated_eval --live --ids F01 Q01 P01 M01 S01
```

预计共执行 5 个场景、6 轮用户输入；模型调用次数取决于 SQL 生成、路由和上下文补全，不能按场景数简单推断。小规模运行有助于发现接口变化，但 `--ids` 子集只是**探索性试跑**。

验收试跑结果后，再运行冻结全套：

```powershell
python -m evaluation.v3_integrated_eval --live
```

独立输出：`reports/v3_integrated_eval/<UTC时间戳>_<随机尾号>/evaluation.json`。报告记录数据集 SHA256、模型文件 SHA256、题集哈希、脚本基线、每轮执行路径、状态、Gold/报表/评分一致性，以及路由和上下文指标。**不保存 API Key 或完整模型请求**。SQL 字符串及具体业务问句属于本地评测记录，不建议上传仓库。

查看最新汇总：

```powershell
$report = Get-ChildItem '.\reports\v3_integrated_eval' -Recurse -Filter 'evaluation.json' |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$data = Get-Content $report.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
$data.summary | Format-List *
$data.summary.categories | Format-List *
$data.summary.details | Format-List *
```

程序退出码 `0` 代表**评测过程执行完成、报告成功写入**，不代表每道题都通过；真实错误通过结果字段 `pass=false` 反映。脚本本身发生无法核验的结构故障则退出非零。评测报告中的失败不应通过修改冻结题目或提示词之后继续称为“未见过的测试集”；如果要迭代，需新建版本并保留原报告。

## 6. 本版局限与发布前检查

1. 当前构建环境没有真实 `olist.db` 和已安装的 SQLGlot/LangGraph，因此构建阶段仅证明评测框架的离线单测、内存 SQLite 冒烟；所有真实 V2 Gold 和 LangGraph 联调必须由用户的 Windows 工作区执行后才能算通过。
2. 四条新 Gold SQL 的列顺序、排序和严格数值比对已固定。如出现 VM 超限，不允许扩大安全预算。应记录为评测设计问题并另行修订版本。
3. 一般预测问答有多种自然语言表达。当前路由 Oracle 为事先制定的、明确指标意图下的严格期望；误路由可能既是模型失败，也可能揭示题目歧义。需人工复核，不能自行改分。
4. 固定报表共享同一 V1 报表实现，所以只能称“工具链/展示一致性”。独立业务口径的证明仍需要新的 SQL Gold 或人工核验。
5. 安全指标只覆盖当前五道负例，不能据此宣称全场景安全或生产就绪。V3 仍仅可在本机开启，没有公网认证或持久生产审计。
6. 上一步 V3.3B 的真实 SQL 修复成功率保持 **N/A**（未观察到符合修复资格的首次失败）；不得把本轮不启用修复的结果当作自动修复证据。

## 7. Git 范围（实机测试及复核后）

```powershell
git add benchmarks/v3_integrated_cases.json benchmarks/v3_integrated_gold/Q01.sql benchmarks/v3_integrated_gold/Q02.sql benchmarks/v3_integrated_gold/Q03.sql benchmarks/v3_integrated_gold/Q04.sql
git add evaluation/v3_integrated_eval.py scripts/v3_integrated_smoke.py tests/test_v3_integrated_eval.py docs/V3_INTEGRATED_EVALUATION.md
# 若需保留本次说明，也可以再加入 README_STAGE5_START_HERE.md
git diff --cached --check
git diff --cached --stat
```

**不要** `git add .`；不提交 `.env`、模型文件、业务数据库、`reports/`、`.bak` 或之前的实验 ZIP。完整真实评测通过并确认结论后再提交。
