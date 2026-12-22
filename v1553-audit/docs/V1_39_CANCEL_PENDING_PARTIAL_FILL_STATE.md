# V1.39 撤单待确认期间部分成交状态保持

## 问题

V1.38 的 `UnifiedFillCoordinator.post_fill()` 在处理非完整成交时，将订单状态统一改为 `PARTIALLY_FILLED`（UNKNOWN 除外）。如果订单此前已进入 `CANCEL_PENDING`，收到一笔在撤单生效前发生的部分成交后，撤单请求状态会被覆盖。随后 `OrderLifecycleLedger.confirm_cancel()` 只接受 `CANCEL_PENDING`，导致剩余未成交预留无法通过正常撤单确认路径释放。

## 修复

- 完整成交仍转为 `FILLED`。
- 非完整成交时，原状态为 `CANCEL_PENDING` 的订单继续保持 `CANCEL_PENDING`，同时累计 `filled_quantity` 并将已成交风险从 reserved 转入 committed。
- 原状态为 `UNKNOWN` 的订单继续保持 `UNKNOWN`，不因成交回报而解除未知状态。
- 其他允许成交的非终态订单转为 `PARTIALLY_FILLED`。
- 撤单确认随后只释放 reservation 的 `remaining`，不释放已成交并转为 committed 的风险。

## 新增测试

`test_partial_fill_during_cancel_pending_preserves_cancel_state_and_releases_only_remainder` 验证：

1. 订单已 ACK 后进入 CANCEL_PENDING。
2. 收到部分成交，订单仍保持 CANCEL_PENDING，成交数量和 committed 风险正确更新。
3. 撤单确认后，订单进入 CANCELLED，累计成交数量保留。
4. 只释放剩余未成交预算，已成交 committed 风险不被释放。
5. ACCOUNT、ASSET、STRATEGY 三层 reserved/committed 数值一致。

## 未覆盖边界

- 本修复解决“部分成交先入账、撤单确认随后到达”的状态覆盖问题。
- 尚未证明“撤单确认先到、此前已发生的成交回报后到”的跨来源乱序安全。要安全处理该情形，撤单确认必须绑定权威来源的最终累计成交数量/序号，并由独立对账证据在统一事务中协调成交、订单状态和预算；单独一个调用方提供的 confirmation_id 不足以证明没有遗漏成交。
- 尚未完成多进程并发成交与撤单确认竞态、权威来源报告序号/重复/冲突处理、UNKNOWN恢复以及全生命周期崩溃注入。
- 仍为单机 SQLite 纸面参考实现，不接券商、不提交真实订单，不构成实盘准入。
