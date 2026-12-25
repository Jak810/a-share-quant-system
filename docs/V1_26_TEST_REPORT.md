# V1.26 测试报告

- 全量自动化测试：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests` — **378 tests passed**。
- Python 编译检查：`python -m compileall -q backend` — 通过。
- ResourceWarning：使用 `-W error::ResourceWarning` 严格模式运行全量测试，无警告失败。
- 对账与解锁专项测试：15 项通过。
- ZIP 完整性检查：交付打包后执行。

## 重要限制

测试通过只验证当前纸面参考实现及测试夹具，不证明生产身份认证、券商数据来源权威性、双人审批的组织独立性、生产高可用或真实交易安全。HMACFixtureApprovalVerifier 仅供测试。未连接券商、未提交真实订单。
