# DataPilot V3.1A Stage 4 — 数据质量报告（只读）

## 背景与目标

Stage 3 使用原始固定报表 SQL 在隔离 SQLite 样例中得到 `7 PASS / 2 GAP / 1 REVIEW`。候选缺口集中在：

- `Q05`：月度延期率 SQL 按 `SUBSTR(order_purchase_timestamp, 1, 7)` 分组，非空但格式错误的字符串可能形成虚假月份。
- `Q07`：州级统计未验证 `customer_state` 是否属于巴西 27 个合法州/联邦区代码。
- `Q08`：负商品价格的业务性质不明，暂不自动删除或改成 0。

本阶段**只建立质量发现与指标影响计数**，不更改原始 SQL、模型或 Agent；真实 Olist 数据只以 SQLite `mode=ro` 打开。

## 代码与用法

在项目根目录运行：

```powershell
python -m pytest tests/test_v31a_data_quality.py -q
python -m scripts.v31a_data_quality_report --fixture
python -m scripts.v31a_data_quality_report --db data/processed/olist.db
```

两个运行模式均把报告保存至 `reports/v31a/data_quality_report.json`，后一次会覆盖前一次。若想分别保留，显式用 `--out reports/v31a/quality_fixture.json` 和 `--out reports/v31a/quality_olist.json`。

## 关键报告字段

- `counts`: 质量规则计数和原有月报 SQL 实际纳入分母的行数；
- `issues`: 异常类别、严重程度、数量、占比和建议处置方式；
- `metric_impacts.monthly_late_delivery`: 根据原始月报 SQL 筛选条件，统计被纳入计算但未通过严格日期校验的行；
- `metric_impacts.top_states`: 已交付订单中，联结到了无效客户州代码的行数；
- `metric_impacts.top_categories`: 负商品金额的明细行数，业务性质尚需 REVIEW。

*注意*：一个记录可能同时触发多个质量规则，类别计数不可简单相加作为坏记录总数。SQLite 的 `DATE()` 在部分版本会对非法日历日期进行归一化（例如 2 月 30 日）；审计使用严格解析额外检测，报告仅说明潜在指标污染，不擅自重新计算或修正延期率。

## 通过标准

1. 离线专项测试通过，已有全量测试继续通过；
2. `--fixture` 中应报告 1 个非法购买时间、1 个无效客户州、1 个负价格明细；
3. 可以按需在真实 Olist 数据上生成报告，但结果需来自用户本地实际执行，不能据样例推断；
4. 数据库不被修改，未调用 DeepSeek；
5. 质量问题可追溯到具体规则，`REVIEW` 不被包装成已解决。

## 下一轮讨论

先检查真实数据审计结果，再决定是否修改 `03_monthly_late_delivery.sql` 或 `05_top_states.sql`，以及是否为订单异常值增加“警告但不删除”的展示层。任何 SQL 口径改动均需新旧结果对照和旧测试回归。
