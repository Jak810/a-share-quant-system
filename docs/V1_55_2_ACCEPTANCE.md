# V1.55.2 本地验收记录

- 变更：账户解锁最终审批阶段，在同一 SQLite `BEGIN IMMEDIATE` 事务中重新验证四类独立报告的新鲜度、报告时间跨度和配置来源策略。
- 过期/来源策略不符：申请原子拒绝并写入 `UNLOCK_REJECTED_STALE_EVIDENCE` 审计事件；账户保持锁定。
- 新增可注入时钟及确定性回归测试，覆盖首位审批后证据过期。
- 全量测试：537 项通过，0 失败；命令：`PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests`。
- `python -m compileall -q backend`：通过。
- wheel：通过本地构建；后续执行独立安装导入检查。

## 不代表已完成

本修复不关闭 G-002。UNKNOWN 订单仍缺生产券商身份信任根、权威订单状态解析，以及订单/成交/现金/持仓/风险预算的统一原子恢复。HMAC 测试验证器不是生产信任根。
