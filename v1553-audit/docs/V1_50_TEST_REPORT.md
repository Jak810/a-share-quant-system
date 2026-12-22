# V1.50 本地安全回归报告

- UNKNOWN 订单在受控订单创建入口触发账户级新增风险阻断。
- 不通过 reconciliation_locks 阻断后续权威成交回报入账路径。
- 新增测试覆盖 UNKNOWN 阻断新订单并验证未错误置位 reconciliation lock；另验证 UNKNOWN 期间有效完整成交回报仍能更新成交/现金/持仓/预算账，并将订单转为 FILLED、预算转为 COMPLETED。
- 全量测试：468 passed（Python 3.13）；ResourceWarning 严格模式通过。
- Coverage.py 分支覆盖统计：84% aggregate coverage（5,717 statements，2,208 branches）。
- 生产权威回报认证、UNKNOWN 对账恢复和真实成交会计闭环仍未完成。
