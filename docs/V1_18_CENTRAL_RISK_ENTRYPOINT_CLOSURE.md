# V1.18 — 全系统中央风险服务强制接入与旧入口封闭

## 目标与边界

V1.17 已有中央风险服务，但旧的决策/集成入口仍可仅凭政策快照继续生成模拟交易候选。本版将这类旧路径 fail-closed：PAPER 与 MANUAL_LIVE 必须同时提供中央风险服务签发的结果、账户身份和当前政策快照；缺失、伪造、账户不匹配、政策不匹配或预留已终止均拒绝。

本版不连接券商、不签发真实订单授权，也不启用 GUARDED_AUTO。MANUAL_LIVE 仍仅用于生成待人工复核材料。

## 关键改动

- `CentralRiskService.verify_result()` 从权威 SQLite 账本重新读取 reservation，比较完整 reservation 内容、账户 ID、政策 ID/版本/SHA-256，并只接受 OPEN、PARTIALLY_FILLED、UNKNOWN 状态。
- `DecisionPipeline.evaluate()` 对 PAPER/MANUAL_LIVE 增加中央服务结果核验。缺少服务、预留或账户 ID 时，拒绝旧路径。
- `run_integrated_review()` 增加相同的强制核验，并将中央预算账与市场价值/集中度账证据写入审查材料。
- `pretrade_gate.REQUIRED_CHECKS` 增加 `central_risk_budget` 与 `exposure_ledgers`。缺少证据即 UNKNOWN 并阻断。
- UNKNOWN 预留仍可作为冻结中的有效预留核验；这不意味着订单状态已对账，也不允许释放预算。

## 新调用契约

调用方必须先通过 `CentralRiskService.assess_and_reserve()` 完成持仓/ETF穿透数据校验及预算原子预留，然后把返回的 `CentralRiskResult`、同一账户 ID、同一 `RiskPolicySnapshot` 传入决策/集成入口。不得由调用方自行构造 reservation 或仅提供布尔 PASS。

当前项目没有把券商订单生命周期与该预留自动绑定。本接口只封闭旧候选生成路径，不等于订单状态机、真实成交回报、生产数据库或多实例一致性已经完成。

## 重要限制

- SQLite 是单机事务参考实现，不是生产级高可用/分布式账本。
- `verify_result()` 能证明预留记录存在且身份一致，但无法独立证明外部订单/成交状态真实；UNKNOWN 必须继续冻结。
- `MANUAL_LIVE` 仍要求完整批准且已生效的政策；当前草案中的未批准参数仍不能用于实盘。
- 所有旧版调用方如未传入中央服务结果，将被阻断。这是有意的安全兼容性破坏，必须迁移调用方，而不是恢复默认放行。
