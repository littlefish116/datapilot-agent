# DataPilot v3.0.0 - Release Notes

**目标版本：** `v3.0.0`

**Release date:** See the GitHub Release publication timestamp.

**项目定位：** 本地运行的历史 Olist 电商分析与教学/求职演示 Agent，**非生产风控系统**。

## 新增功能

- 基于 **LangGraph** 的单轮单工具路由，整合三种能力：`business_report`、`sql_analysis`、`delivery_risk_prediction`。
- **自然语言转只读 SQL**：复用 V2 的 SQLGlot AST 检查、SQLite Authorizer、语义风险门禁、执行时间与 VM 指令预算、行数上限。SQL 成功执行不代表其业务口径被独立证明。
- **受控 SQL 自动修复（可选）**：仅对符合条件的 SELECT 语法错误/执行预算超限尝试最多一次修复，候选必须重过原 V2 安全链。默认关闭；真实模型评测未产生符合修复资格的失败样本，因此没有可报告的实际修复成功率。
- **进程内多轮对话**：使用有限时长、有限容量的会话 ID，支持确定性的月份继承、必要时的追问补全、澄清以及会话重置；服务重启后会话丢失。
- **本地 Web Workbench**：`/v3` 页面，表格、受限图表、SQL/风险审计信息、预测评分提示和多轮聊天。
- **路由加固**：原始业务标识符逐行导出可在明确命中时提前拒绝；无效完整预测参数交由工具校验；无附加筛选的明确月度延期率查询使用固定报表确定性路由。

## 质量验收（2026-11-28，冻结题集）

- V3 综合评测：**24/24 场景、33/33 轮完全通过；路由 33/33；状态、上下文与细节各 33/33**。
- 真实模型调用：**22 次**；综合评测中 SQL 自动修复关闭。
- 独立 SQL Gold（综合题集）：**4/4**；固定报表基准：**4/4**。
- 全项目本地测试：**519 passed、48 subtests passed**，17 条非失败的弃用警告。
- V3.3B 独立 SQL 修复评测：**14/14 首次 SQL Gold 匹配、6/6 安全负例通过；真实自动修复成功率 N/A**。

上述结果来自开发迭代中使用过的固定题集，不应宣传为面向未知用户问题的生产可靠性或预测模型有效性。

## 兼容与运行

V1 `/` 和 V2 `/v2` 保留；V3 `/v3` 独立入口，后端调用 `POST /api/v3/chat`。V3 默认关闭，启用本机演示时使用：

```powershell
$env:DATAPILOT_V3_ENABLED="1"
$env:DATAPILOT_V3_SQL_REPAIR_ENABLED="0"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000/v3`。运行前需要准备 `.env`、Olist SQLite、已训练 HGB 模型及相应依赖。调用 DeepSeek 可能产生费用。**切勿开启公网监听或反向代理公开暴露本应用。**

## 已知局限

- HGB 仅输出**未经概率校准的模型评分**；原实验验证集 AP 约 0.0594、ROC-AUC 约 0.5593，并未证明生产级风控价值。
- 尚无用户认证、生产限流、持久化会话、跨进程一致性或公开访问安全保障。
- SQL 只允许受限表/列、单条 SELECT、只读执行；长时复杂查询可能被资源预算拒绝。
- 语义风险检查并非 SQL 业务正确性证明；对复杂、未覆盖问题可能需要人工复核。
- V3.3 的自动修复效果在真实故障场景下尚未统计验证。
- 本次成绩仅适用于已冻结的24场景/33轮本地评测，不是总体泛化准确率。

详细技术记录见 `docs/V3_FINAL_EVALUATION_REPORT.md`、`docs/V3_INTEGRATED_EVALUATION.md`、`docs/V3_STAGE5_ROUTE_HARDENING.md` 和 `docs/V3_STAGE5_1_MONTHLY_ROUTING_STABILIZATION.md`。
