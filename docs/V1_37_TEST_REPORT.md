# V1.37 测试报告

## 变更

- 新增 `test_unified_fill.py` 三项独立进程并发集成测试；每个子进程单独构造 `UnifiedFillCoordinator`，独立连接同一个SQLite文件。
- 覆盖同一成交ID相同payload的恰好一次入账、同一成交ID不同payload的冲突拒绝、不同成交ID争用同一订单成交数量的超量保护。
- 新增 `V1_37_MULTIPROCESS_FILL_CONCURRENCY.md`，明确覆盖范围和未覆盖边界。

## 实际执行结果

| 检查 | 结果 |
|---|---:|
| V1.36 基线全量后端测试 | 437 passed |
| V1.37 成交协调器专项测试 | 24 passed |
| V1.37 全量后端测试 | 440 passed, 0 failed |
| 多进程竞争三项测试重复运行 | 3轮全部通过（共9次场景执行） |
| `-W error::ResourceWarning` | 通过 |
| `python -m compileall -q backend` | 通过 |

全量命令：

```bash
PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests
```

## 结果解释

多进程竞争测试显示，在当前单机SQLite事务边界内，同一成交不会重复入账；同一成交ID的不同内容不会覆盖已提交结果；同一订单的并发成交不会超过订单数量。测试结束后，订单/持仓状态符合预期，`audit_account("acct")` 返回 `PASS`。

## 尚未完成

1. 不同订单同时争用同一账户总预算的端到端并发测试（需要在正式风险预算订单创建链路中建立多订单夹具，而不是使用测试专用绕过入口）。
2. 并发部分成交与剩余预留预算竞争、取消/撤单回报乱序、UNKNOWN状态恢复的多进程组合测试。
3. 真实券商回报、生产级身份认证、跨主机HA、异地灾备、断电/磁盘损坏演练。

本版不代表生产准入，不连接券商，不创建或提交真实订单。SQLite单机测试结果不能外推为分布式事务保证。
