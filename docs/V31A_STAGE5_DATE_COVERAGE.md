# DataPilot V3.1A — Stage 5：日期缺失与样本覆盖率（最终小补丁）

## 为什么需要这个补丁

- 真实 Olist 数据中 `orders.order_status='delivered'` 共 **96,478** 条；固定月度延期率 SQL 纳入 **96,470** 条。
- 已验证恰好 **8** 条因为 `order_delivered_customer_date IS NULL` 被排除；不是日期格式错误。
- Stage 4 已有 `counts.delivered_missing_actual_date` 计数，但 `issues` 没有单独暴露“缺失实际送达日期”类别，`metric_impacts` 也缺少总数、覆盖率和互斥排除原因。

## 增强内容

- 在 `issues` 新增 `MISSING_DELIVERED_ACTUAL_DATE` 与 `MISSING_DELIVERED_ESTIMATED_DATE`，警告级别，不补填、不删除数据。
- `metric_impacts.monthly_late_delivery` 新增：
  - `delivered_orders`：已交付订单总数
  - `sql_eligible_rows`：按照**现有 SQL 原样条件**纳入分母的数量（保留旧字段）
  - `excluded_from_sql_rows`：排除数量
  - `sql_sample_coverage_pct`：纳入比例（百分数，四位小数）
  - `exclusive_sql_reasons`：`included` / `missing_purchase` / `missing_actual` / `invalid_actual` / `missing_estimated` / `invalid_estimated` 互斥分类
- 严格日期解析与 SQL 的 `DATE(...)` 判断仍独立。异常但被 SQLite 接受的日期仍由原先 `included_any_strictly_invalid_date_rows` 报告，不会悄悄改变延期率口径。
- 审计报告版本为 `v31a-quality-audit-2`。

## 安装

将本 ZIP 解压到仓库根目录后运行：

```powershell
python -m scripts.install_v31a_stage5
python -m pytest tests/test_v31a_data_quality.py tests/test_v31a_stage5_coverage.py -q
python -m scripts.v31a_data_quality_report --fixture --out reports/v31a/quality_fixture_stage5.json
python -m scripts.v31a_data_quality_report --db data/processed/olist.db --out reports/v31a/quality_olist.json
python -m pytest tests -q
```

补丁只调整 `app/v31a_data_quality.py`，不会改变 `sql/queries/*`、模型、数据库或 Agent 路由。安装器对原始 Stage 4 源码做指纹核验，自动备份 `.before_v31a_stage5.bak`；若工作区源码不符则安全停止。

## 验收参考

针对你之前报告的数据库，预期 `issues` 包含 `MISSING_DELIVERED_ACTUAL_DATE: 8`，`monthly_late_delivery` 含 `delivered_orders=96478`, `sql_eligible_rows=96470`, `excluded_from_sql_rows=8`, `sql_sample_coverage_pct=99.9917`，排除原因中 `missing_actual=8`。

这些是根据**先前的实际用户查询结果**设定的验收参考；请以安装后的真实命令输出为准。真实数据库可能存在未覆盖的问题，不能因其它指标为0就认定数据完全无缺陷。
