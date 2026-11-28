# V3.1A Stage 3 — 业务脏数据故障注入

本阶段**仅为诊断**，不更改业务逻辑、不访问真实 Olist 数据库、不调用 DeepSeek。`scripts.v31a_quality_injection` 在独立的 SQLite `:memory:` 数据库中建立小型数据集，直接加载仓库已有的 `03_monthly_late_delivery.sql`、`04_top_categories.sql`、`05_top_states.sql` 执行。

`PASS` 表示当前构造的案例符合定义的规则；`GAP` 表示发现候选数据质量缺口，**并非自动证明生产数据有错误**；`REVIEW` 表示需要先确定业务规则。输出到 `reports/v31a/data_quality_fixture.json`。

| 案例 | 检查项 | 预期 |
|---|---|---|
| Q01 | 2个正常交付订单+1个取消订单，延期率 | PASS |
| Q02 | 无效实际送达时间 | PASS |
| Q03 | 无效预计送达时间 | PASS |
| Q04 | 送达日期 NULL | PASS |
| Q05 | 无效购买日期变为虚假月份桶 | GAP |
| Q06 | 测试夹具的重复订单主键 | PASS（仅验证夹具约束） |
| Q07 | 非法州代码 XX 进入按州聚合 | GAP |
| Q08 | 负商品金额进入销售额 | REVIEW |
| Q09 | 多商品、多支付不会造成类别金额乘法膨胀 | PASS |
| Q10 | 空商品类别被映射 unknown | PASS |

## 运行

```powershell
python -m pytest tests/test_v31a_quality_injection.py -q
python -m scripts.v31a_quality_injection
python -m pytest tests -q
```

## 解读和下步

1. Q05：针对购买日期建立质量规则；注意 SQLite `DATE` 对某些非标准日期的处理差异，不能仅依赖字符串长度与截取。
2. Q07：对州代码进行合法性审计，记录无效分组的行数与影响，不应静默删除历史记录。
3. Q08：在明确业务定义（退款/负向流水/数据错误）以前不能直接把负值裁剪成0。
4. Q06：真实导入是否强制主键，需要另审导入器的建表 DDL。夹具中有主键，不等于真实数据库已检查。
5. F01 `needs_review` 并不自动意味着错误：V2 语义审查把可疑日期口径标为人工复核；必须检查具体生成 SQL 和风险码。
6. 本脚本不证明整个 Agent 的准确率，也不应合入面向生产用户的自动清洗规则。
