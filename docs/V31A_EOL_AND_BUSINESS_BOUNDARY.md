# V3.1A：跨平台冻结题集修复与业务边界测试准备

## 为什么修历史测试

用户在 Windows/Python3.14 下运行 Stage1 后，全套出现3个失败：

- V2 后验审计的冻结题集 SHA256 与 Windows 工作树中的 CRLF 文本不同。原始 V2 Holdout12 发布 ZIP 的 LF 版哈希 `8572922d7ed001a5f6f34c049110f32455a5b0debe79bc0062ae59664d705e33`，其 CRLF 版正好对应本次日志观测的 `5ffb8e37de9e810e9eb6cce2180a6dedcf38e6e1a0ca441f7df110b10282e31c`。**这是文本换行转换，而非内容编辑**。
- 两项 V3 恢复基准测试采用 `replace(b"\n", b"\r\n")`，在 CRLF 已存在时产生 `CRCRLF`，假阳性地触发文件锁。

修复只允许：V2 文本题集比较前将 CRLF 规范为 LF；历史首次运行 response/Gold/manifest 等原始证据仍严格按原始字节校验；两项 V3 测试先规范到 LF 再转换 CRLF。冻结 JSON/Gold、预登记的哈希常量、历史评测结论都**不得修改**。

## 后续业务异常范围

本包另附 `benchmarks/v31a_business_boundary_cases.json`（15条），由 `python -m scripts.v31a_business_boundary_check` **仅做结构验证**，不做模型调用，也不冒称已验证未知问题的泛化性能。

类别：A业务范围外；B数据库无字段；C缺失/模糊；D超界与非法；E极端但有限需审阅；F日期口径质量；G原始ID导出限制。后续可安排独立、明确授权的真实 API 实测，并单独记录首次输出。

## 验收

1. `python -m scripts.install_v31a_eol`。
2. `python -m pytest tests/test_v31a_eol_patch.py tests/test_v2_posthoc_audit.py tests/test_v3_recovery_challenge.py tests/test_v3_recovery_holdout.py -q`。
3. `python -m pytest tests -q`。
4. `python -m scripts.v31a_business_boundary_check`。
5. `python -m scripts.v31a_baseline_audit`，确认仍为 `PASS=28,GAP=0,REVIEW=3`。

若第2步仍失败，保存完整 traceback，不改写历史题集也不更新旧哈希。若有其他意外失败，暂停合并。所有测试离线，不使用 DeepSeek。
