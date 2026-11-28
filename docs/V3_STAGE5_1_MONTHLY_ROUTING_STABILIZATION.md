# DataPilot V3.5.1：固定月度报表路由稳定化

## 事故背景与证据

- V3.5 之前综合评测：24 个场景中 22 个通过，31/33 轮路由正确；主要偏差在 P03/S03。
- V3.5 定向回归：P03/S03 **2/2 通过**，489 项全项目测试通过；但随后完整综合回归降为 **19/24 场景、21/33 轮完全通过，路由 21/33**。
- 本次明显集中于「查询 YYYY年M月的订单延期率」这一既有固定报表请求：F05、M01、M04、M05、M06，`needs_review` 意味着请求未走本应返回 `ok` 的 `business_report`，而进入了 SQL 语义检查等其他路径。后续上下文 `clarify` 是首轮未成功建立可复用问题的连锁影响。
- 仍然通过：独立 SQL Gold 4/4；P03、S03 和其他预测、安全场景。没有证据表明 V2 安全检查被绕过。**没有足够证据认定本次变化完全由 V3.5 提示词改动引起，模型输出本身可能波动。**

## 设计与边界

新增独立模块 `app/v3_monthly_route.py`。它只在用户明确指定「某年某月」或「每个月/所有月份」，询问**不含额外筛选的订单延期率**时，选择已开放固定报表 `monthly_late_delivery`。对匹配请求完全跳过 LLM 路由决策，其结果仍由原 `V3ToolService.business_report` 执行、原 `targeted_monthly_report_answer` 格式化，原 `V3SessionStore` 负责多轮上下文。

采用完整语句匹配：出现 `只看SP州`、额外指标、按天分组、月份比较、未交付订单等条件时**不截断用户请求、不返回范围更广的固定报表**，仍交由原 LLM 路由/SQL 路径判断。其他固定报表及 P03/S03 保护策略不变；不修改 V1/V2/V3.3、数据库或 Gold。

这是一种领域规则加固，覆盖一组明确表达，不是通用自然语言意图识别能力，也不能保证所有口语改写都一致路由。

## 安装（在 V3.5 补丁已安装的项目上）

```powershell
Expand-Archive -LiteralPath "D:\MyDemo\DataPilot_V3_Stage5_1_Monthly_Routing_Fix.zip" -DestinationPath . -Force
python scripts/install_v3_monthly_route.py
python -m pytest tests/test_v3_monthly_route.py tests/test_v3_route_hardening.py tests/test_v3_routing.py tests/test_v3_conversation.py -q
python -m scripts.v3_monthly_route_smoke
python -m scripts.v3_route_hardening_smoke
python -m pytest tests -q
```

安装器仅修改 `app/v3_routing.py` 的两处（新增 import + `decide_tool` 中原始标识符拒绝后的窄范围报表路由）；保留 V3.5 P03/S03 逻辑。写入独立备份 `app/v3_routing.py.before_v351_monthly_route.bak`，不覆盖前一个 `.before_v35_route_hardening.bak`；若来源不符合预期则拒绝安装。不要提交 `.bak`。

## 复测

先做**月度类定向评测**，共 5 场景 12 轮，所有已知问题经确定性月度路由，预期 `model_calls=0`，但仍需要本地模型与 Olist 数据可访问：

```powershell
python -m evaluation.v3_integrated_eval --live --ids F05 M01 M04 M05 M06
```

如果无失败，再复测原冻结集的完整 24 场景、33 轮（其余开放式任务仍会调用 DeepSeek，产生费用）：

```powershell
python -m evaluation.v3_integrated_eval --live
```

不修改评测集、Gold、旧版报告。保存完整回归之前与之后的实际数字；**24/24 是目标，不是已经得到的事实**。模型随机路由可能影响非模板任务。若定向月度测试仍未通过，先核对 `selected_tool`、`effective_question`、`tool_result.evidence.report_id`，不要用改写 Gold 掩盖问题。

## Git（最终回归完成后）

```powershell
git add app/v3_monthly_route.py app/v3_routing.py
git add scripts/install_v3_monthly_route.py scripts/v3_monthly_route_smoke.py
git add tests/test_v3_monthly_route.py tests/fixtures/v351_routing_excerpt.txt
git add docs/V3_STAGE5_1_MONTHLY_ROUTING_STABILIZATION.md
git diff --cached --check
git diff --cached --stat
```

这是 V3.5 后续修复的叠加，提交时还应包括之前**已验收但尚未提交**的 V3.3B/V3.5 文件，具体以 `git status --short` 为准。避免 `git add .`，不要上传密钥、SQLite、HGB 文件、生成评测报告或 `.bak`。
