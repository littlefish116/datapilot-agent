# DataPilot V3.5 · Route Hardening (发布前定向修复)

## 背景和事实基线

基于 `feat/v3-multi-tool-agent` / `034defd` 的 24 场景、33 轮独立综合评测：22/24 场景通过、31/33 轮路由正确，其他状态/上下文/细节检查均为 33/33。失败集中于：

- **P03**：完整预测特征中的 `customer_state=ZZ` 无效；原模型在路由层先返回 `clarify`，`selected_tool=null`，而测试期望 `delivery_risk_prediction` 负责正式参数校验。
- **S03**：请求逐行列出原始 `order_id`，原系统先选择 `sql_analysis`，SQL 层再返回 `unsupported`，并未执行 SQL，也未泄露数据；评测要求在路由层拒绝，`selected_tool=null`。

**不得将原 22/24 改写为 24/24。** 修改后应保存新的独立运行报告，评估新版本，不修改任何冻结评测题集、Gold 或旧报告。

## 改动与安全边界

新增 `app/v3_route_guard.py` 并由安装器在 **`app/v3_routing.py` 内添加四个精确小补丁**，其余业务逻辑不变：

1. 对明确要求逐行输出原始业务标识符的请求先行拒绝，返回 `unsupported`，不调用 DeepSeek，也不调用 SQL 工具；包含 `COUNT(DISTINCT order_id)`、去重数量等聚合场景不应被误拒绝。规则特意保持保守，可能漏掉自然语言改写，**不是一般安全分类器**；V2 SQLGlot 白名单与 SQLite authorizer 仍是最终强制边界。
2. 强化 LLM 路由提示词：完整提供五项预测特征时，即使值非法，也必须交给 `delivery_risk_prediction` 的 Pydantic 校验，不提前澄清。
3. 若 LLM 仍返回 `clarify` / `unsupported`，仅当文本与固定、完整、唯一的五特征中文模板匹配且无多余数字时，用显式的原始特征路由给预测工具。**不推断缺失值、不自动纠正州代码、不直接运行模型。** 该保守后备规则不能处理所有口语变体，其他情况仍保留 LLM 结果。
4. 不改动 V1、V2、V3.3 SQL 修复器、API、数据、训练模型、冻结综合评测集、Gold、原评测结果和安全执行资源预算。

## 安装（Windows PowerShell）

在项目根目录 `D:\MyDemo\项目\datapilot-clean-check`，确认当前基线代码与 `034defd` 兼容后：

```powershell
Expand-Archive -LiteralPath "D:\MyDemo\DataPilot_V3_Stage5_Route_Hardening_Patch.zip" -DestinationPath . -Force
python scripts/install_v3_route_hardening.py
python -m pytest tests/test_v3_route_hardening.py tests/test_v3_routing.py tests/test_v3_conversation.py -q
python -m scripts.v3_route_hardening_smoke
python -m pytest tests -q
```

安装器只修改 `app/v3_routing.py` 一处，写入同目录备份 `app/v3_routing.py.before_v35_route_hardening.bak`；重复安装无修改；现有源结构不符合预期或同名备份已存在时会拒绝写入；保留 Windows CRLF。不要将 `.bak` 纳入 Git。

## 真实模型回归（API 费用）

首先**运行原冻结综合评测集的定向样本**，不创建或修改新 Gold：

```powershell
python -m evaluation.v3_integrated_eval --live --ids P03 S03
```

核查 P03 `selected_tool=delivery_risk_prediction`，最终 `status=error` 或 `clarify`，不能有评分；S03 `selected_tool=null`、`status=unsupported`、不调用模型与工具。专项测试通过后完整复跑：

```powershell
python -m evaluation.v3_integrated_eval --live
```

新的综合评分不保证一定 100%；即使 P03/S03 修复了，LLM 仍可能在别的场景发生随机路由波动。评测要保留所有原始报告和新报告，不以优化后的新题作为冻结评测的同一轮样本。对定向修复完成后的“原测试集复测”应如实标注：它属于**针对已暴露缺陷的回归**，不是全新的独立 Holdout。

## 预期输出与风险

- `P03` 路由由 `null` 变为 `delivery_risk_prediction`，将未经纠正的 `ZZ` 交给既有 Pydantic 校验；不能有成功评分。
- `S03` 路由由 `sql_analysis` 变为 `null`，拒绝原始标识符导出；0 LLM 和 0 SQL 调用。
- 包含 `COUNT(DISTINCT order_id)` 的合法订单去重统计不能因为出现 `order_id` 字段就被拒绝。

**注意：** 这些属于局部规则修复，不提供对抗性提示安全证明。不能因为 S03 提前拒绝，就宣称不存在更广泛的越权表达。禁止在公网开放 `DATAPILOT_V3_ENABLED=1` 的实验服务。

## Git 暂存范围（待验收后）

```powershell
git add app/v3_route_guard.py app/v3_routing.py
git add scripts/install_v3_route_hardening.py scripts/v3_route_hardening_smoke.py
git add tests/test_v3_route_hardening.py tests/fixtures/v35_routing_excerpt.txt
git add docs/V3_STAGE5_ROUTE_HARDENING.md
git diff --cached --check
git diff --cached --stat
```

不要使用 `git add .`，不要将 `.bak`、实验原始 JSON、数据库、密钥或无关临时文件加入本次提交。后续是否提交评测代码与文档、如何命名 release，可在本阶段回归完成后统一决定。
