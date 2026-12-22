# V1.38 测试报告

## 基线

- 输入归档：`a-share-quant-system-v137-multiprocess-fill.zip`
- 输入 SHA-256：`8fc5befd2d6a408e12b4c8b2d139417943db6a02ae1554dfb9ec7ca0f899f303`
- V1.37 全量后端基线：440 项通过，0 项失败。

## V1.38 新增覆盖

- 多进程 ACCOUNT 总风险预算竞争。
- 多进程 ASSET 分类风险预算竞争。
- 多进程 STRATEGY 策略子预算竞争。
- 同一纸面订单并发幂等创建。
- 账户风险锁阻断独立进程订单创建。

每个子进程独立初始化 `RiskControlledOrderCoordinator`。所有场景均通过独立 SQLite 连接访问同一临时数据库。专项测试 5 项通过。

## 最终回归

以下为本报告生成前实际运行的最终命令和结果：

- `PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`：445 项通过，0 项失败。
- `python -m compileall -q backend`：通过。
- ZIP CRC 完整性检查：通过。

## 结论与限制

V1.38 在当前单机 SQLite 参考实现中，验证了多进程正式纸面订单创建对 ACCOUNT、ASSET、STRATEGY 三层风险预算的串行化竞争；验证相同请求的并发幂等重试不会重复占用预算；验证风险锁可阻断新订单创建。

这不是生产级分布式锁、分布式数据库、HA 或券商接入认证。尚未完成多进程部分成交/撤单交错、UNKNOWN 回报恢复、乱序外部回报和跨生命周期故障注入。不得据此认定系统已具备实盘准入条件。
