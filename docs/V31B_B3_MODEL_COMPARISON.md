# DataPilot V3.1B — B3A: LR/HGB 同协议验证实验

**状态：验证阶段实验，尚未运行 July 测试集指标；不发布新模型，不改 V3.0.0。**

## 目标

V3.1B 的 B1 发现旧验证集（5–6 月合并、截至 7 月 1 日已送达）含明显的时间成熟度选择效应。B2 固化候选时序协议 `B2_V1` 并经用户本地验证：Train 68,318、Validation 6,726、Test 截至 9 月 1 日成熟 6,138 条（仅针对最终已送达订单样本池）。B3A 在**同一 B2 训练/验证行集合**、同五项下单后特征下重新训练 LR 与 HGB，并在 5 月验证成熟队列比较。测试集暂时保持封存。

## 数据协议与模型

- **Train:** 购买时间 `< 2018-05-01`，`delivered_at < 2018-05-01`，冻结的训练标签；只来自最终已送达历史 CSV。
- **Validation:** `2018-05-01 <= purchase_at < 2018-06-01`，且 `delivered_at < 2018-07-01`。6 月作为验证成熟度缓冲，不进入训练、验证。
- **Test:** 7 月购买订单，截至 9 月 1 日已观察到的标签；**B3A 不读取其目标做评估或模型选择**，避免反复测试集窥探。
- **5 个共同特征:** `purchase_month`, `purchase_weekday`, `item_count`, `item_value`, `customer_state`。绝不把 `delivered_at`, `estimated_at`, `is_late` 当特征。
- **LR:** 数值缺失中位数填充/标准化、州码缺失众数/独热编码、`LogisticRegression(max_iter=2000, random_state=42)`。
- **HGB:** 数值缺失中位数填充、州码缺失众数/稠密独热编码、沿用 `scripts/12_save_model.py` 中 HGB-V1 超参（150 次迭代、学习率 0.05、叶节点 15、最小叶样本 50、L2 1.0、禁用 early stopping、随机种子 42）。
- 所有 imputer、scaler、one-hot **仅在训练集 `fit`**；两模型输入订单 ID、评估标签相同。

## 报告指标与含义

- `AP`、`ROC-AUC`：排序质量。AP 应对照同一评估队列的 `positive_rate_random_ap_baseline`，其商为 `ap_lift`。
- `top_5pct`、`top_10pct`：按模型分数降序选取（向上取整），报告被选中订单精确率、延期正例召回率、相比全队列正例比例的提升；并非成本效益或优化阈值的证据。
- `brier_score`：概率分数与标签的平方误差，越低越好；未校准 HGB/LR 分数并不自动是可靠概率。
- `paired_bootstrap`: 基于**相同验证行重采样索引**的百分位 95% CI，包括 LR/HGB 的单模型 AP/AUC CI 和 `HGB-LR` 配对差异 CI。该 CI 仅条件于已训练模型和当前验证样本；不包含训练重采样、时间漂移、标签删失/样本选择的不确定性。`n_bootstrap=0` 时 CI 为 `null`，不是错误。
- 结果对照**不得**把新版 5 月验证指标直接与旧版 5–6 月验证指标作为算法改进结论。

## Windows PowerShell（在项目根目录）

先确认 B2 三文件已安装，分支为 `feat/v3.1b-model-diagnostics`。

```powershell
python -m pytest tests/test_v31b_compare_models.py -q
python -m scripts.v31b_compare_models --fixture --bootstrap 50 --out reports/v31b/b3a_fixture.json
python -m scripts.v31b_compare_models --data-dir reports/sql --bootstrap 400 --out reports/v31b/b3a_validation.json
python -m pytest tests -q
```

运行真实 CSV 时重新训练两组候选基线，通常只需 CPU；不请求 DeepSeek，也不写数据库和 V3.0.0 `models/metadata.json`、`models/delivery_risk_hgb_v1.joblib`。

可通过显式的 `--save-candidates` 保存冻结的临时候选模型（默认不保存）：

```powershell
python -m scripts.v31b_compare_models --data-dir reports/sql --bootstrap 400 `
  --out reports/v31b/b3a_validation_with_artifacts.json --save-candidates
```

生成独立的 `models/delivery_risk_v31b_b3a_lr.joblib`、`models/delivery_risk_v31b_b3a_hgb.joblib` 和 `models/delivery_risk_v31b_b3a_manifest.json`。文件已存在时拒绝覆盖；报告路径已存在也拒绝覆盖。不要直接重复运行相同命令，若要重复可更换报告文件名；已保存模型不得不经审核替换。

**验收**：专项与回归测试均通过；在真实 CSV 上 Train/Validation 规模与 B2 对齐；两模型能输出 AP/AUC、AP lift、Brier、Top-K 和配对 bootstrap 区间；既有 V3.0.0 运行逻辑与模型不变；CLI 不输出任何订单标识符或未来测试指标。

## 模型选择与后续 B3B

B3A 报告完成后，**先根据验证集定义清晰的选择准则、锁定候选，再进行一次受控的 July 测试评估**。建议优先 AP 和 Top-K，同时要求报告 ROC-AUC、置信区间与校准风险。是否保存候选、后续是否重训、是否采用哪个模型，应明确版本与实验时间，不能依据测试结果反复改变已冻结的选择规则。

### 限制

1. 底层 CSV 是事后筛选的最终已送达订单，不是当时全部订单的真实在线快照；因此此次 B3A 不足以证明真实业务泛化能力。
2. 验证仍存在少数未成熟订单（B2 实测 23 条）；只报告既有标签，不把 pending 当作 0。
3. Olist 数据覆盖的年份与业务场景有限，时序漂移可能显著；此阶段仅固定单个验证窗口，没有重复滚动时间回测。
4. 候选模型输出未经独立校准，不用于生产级订单风险决策。
5. 由于报告输出和本地 CSV 在 `reports/` 中，Git 默认不会跟踪这些数据；提交代码与文档时要逐文件 `git add`，避开大量历史备份。
