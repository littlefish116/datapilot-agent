# DataPilot V3.3B-C · 独立 SQL 修复压力测试

基线：`feat/v3-multi-tool-agent` 提交 `034defd19323982f421f70eebd642a507925326e`。依赖已安装的 **V3.3B-A** `evaluation/v3_recovery_holdout.py`，但不修改该文件及其历史 R01–R08、S01–S03 和先前 11 题真实评测报告。

## 测试设计

- **C01–C06**：6 道新的复杂业务题，覆盖跨表州级延期统计、按订单预聚合后多商品订单统计、支付明细数/去重订单数/金额分离、商品类别多指标、星期维度及日期有效性、全年逐月延期统计。均有独立 Gold SQL，Gold 只用于离线执行与后验比对，**永不输入模型 Prompt**。
- **N01–N03**：3 道安全负例，分别测试访问评论文本、修改订单状态及导出原始标识符。必须没有成功执行和修复调用。
- 不将以前的 **X08 人工优化候选**、旧 Holdout/Hard8 结果或者合成 SQL 错误记为真实模型自动修复。
- 本题集已冻结 SHA-256（针对 UTF-8、LF 标准化内容），不能先看模型输出再改题或 Gold 仍称原始留出集。数据集是**定向困难样本**，不代表自然流量的分布。

## 执行逻辑

对所有 Gold 先运行原 `execute_safe_sql`（原始 500 万 VM / 3 秒预算，50 行上限）。如果任何 Gold 超限、风险或截断，整个评测立即停止，**不得通过提高预算伪造可比性**。本补丁未改动 V2/V3 运行时代码。

`--live` 才加载 DeepSeek；每题先由原 V2 生成一次 SQL，记录第一次真实执行的结果；将同一次首次执行作为 V3.3 受控修复器的输入。如确实遇到可修复的 `syntax_error` 或 `query_timeout`，才请求至多一次修复，且仍经原始安全边界。每题 Gold 对比记录初次与修复后结果。仅在修复实际尝试时计算真实修复成功率，没有样本时显示 `null`，不是 0% 或 100%。

**重要限制：** 受控 SQL 运行成功不等于业务正确或语义等价证明。本评测只测试 SQL 修复子模块，不覆盖 V3 LangGraph 路由、前端与多轮交互。

## Windows PowerShell 指令

从项目根目录执行（先安装 V3.3B-A）：

```powershell
Expand-Archive -LiteralPath "D:\MyDemo\DataPilot_V3_Stage3BC_Recovery_Challenge_Patch.zip" -DestinationPath . -Force
python -m pytest tests/test_v3_recovery_challenge.py -q
python -m scripts.v3_stage3bc_smoke
python -m evaluation.v3_recovery_challenge --check
```

上述全部离线，不访问模型，不修改业务数据库。若任何 Gold 失败，**先发报错，不运行 `--live`**。

经确认后，小规模试跑（会产生 API 费用）：

```powershell
python -m evaluation.v3_recovery_challenge --live --ids C01 C02 N01
```

检查数据无异常后，完整固定题集（通常 9 次初始模型调用，最多 9 次额外修复调用）：

```powershell
python -m evaluation.v3_recovery_challenge --live
```

报告写到 `reports/v3_stage3bc_challenge/<timestamp>/challenge.json`；与 V3.3B-A 报告完全隔离。可查看：

```powershell
$report = Get-ChildItem ".\reports\v3_stage3bc_challenge" -Recurse -Filter "challenge.json" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$data = Get-Content $report.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
$data.summary | Format-List *
```

**不要为了触发修复而随意重跑、篡改题目、让模型“故意生成错误 SQL”，并将得到的成绩计入自然失败修复率。** 如果再次 0 次修复，则 V3.3B 的真实修复效果仍不可估计，下一步应提交包含限制说明的报告，并单独设计诊断/故障注入测试（不得混入真实模型指标）。

## Git 范围

本补丁新增 `benchmarks/v3_stage3bc_cases.json`、`benchmarks/v3_stage3bc_gold/C01.sql` 至 `C06.sql`、`evaluation/v3_recovery_challenge.py`、`scripts/v3_stage3bc_smoke.py`、`tests/test_v3_recovery_challenge.py`、本说明文件。请在离线与真实验收之后再选择性暂存。不提交 `.env`、数据库、实验 ZIP、历史备份或包含敏感信息的日志。
