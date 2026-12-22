# V1.48 本地安全回归报告

- 本轮将 `RiskBudgetLedger.release_committed()` 改为 fail-closed，拒绝把调用方自报 `evidence_id` 当作真实仓位风险下降证明。
- 新增负向测试，验证 reservation committed 与 ACCOUNT/ASSET/STRATEGY 三级 committed 余额不被释放。
- 完整测试结果将在本轮最终复核后更新。
- 生产级独立证据认证、减仓成交与会计/持仓/敞口/预算统一事务仍未实现。
