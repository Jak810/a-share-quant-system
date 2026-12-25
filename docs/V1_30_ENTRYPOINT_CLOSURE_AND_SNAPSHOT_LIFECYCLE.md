# V1.30 — 交易入口封闭与快照生命周期加固

## 目标

关闭 V1.29 遗留的独立预算预留、独立订单创建和旧中央风险预算入口；要求所有新的纸面订单创建均经过可信快照验证、中央风险重估和同一 SQLite 事务内的预算预留/订单写入。

## 本版修改

1. `RiskBudgetLedger.reserve()` 作为公开低层入口永久拒绝写入，抛出 `PermissionError`，引导使用 `RiskControlledOrderCoordinator.create_order()`。
2. `OrderLifecycleLedger.create_paper_order()` 独立创建订单入口关闭，不能只凭已有预算预留创建订单。
3. `CentralRiskService.assess_and_reserve()` 旧入口关闭。旧入口接受调用方自报 `risk_amount`，不再允许其创建预算预留或产生可用于交易决策的有效授权。
4. `DecisionPipeline` 只拿到旧 `CentralRiskService` 结果时无法通过中央风险验证，采取 fail-closed。
5. `RiskControlledOrderCoordinator` 在获得 SQLite `BEGIN IMMEDIATE` 写锁后，再次核验快照来源验证器和时间有效期，防止快照在等待数据库锁期间过期。
6. 快照时间戳和系统时钟必须为有限数值；NaN/Infinity 不得通过比较逻辑绕过过期检查。
7. 追加公共旁路拒绝测试，以及事务等待期间快照过期测试。

## 重要实现边界

- `RiskBudgetLedger` 和 `OrderLifecycleLedger` 中仍保留以下划线开头的低层 fixture helper，以支持账本/状态机隔离单元测试。它们不是应用入口，生产 API、依赖注入容器和服务层不得暴露这些对象或方法。Python 进程内的下划线命名不是安全沙箱；生产隔离仍需通过模块边界、服务权限、数据库文件权限和部署架构落实。
- `execution.create_paper_order()` 仅创建内存中的 `PAPER_ONLY_NOT_SUBMITTED` 研究/模拟对象，不写入订单账本、不发送券商请求；它不能作为交易执行入口。
- `UnifiedFillCoordinator.post_fill()` 当前重估仍依赖调用方提供的纸面 `risk_inputs`。成交阶段独立可信快照验证和成交后组合快照尚未完成，不能把 V1.30 描述为完整交易链路闭环。
- ETF底层穿透、行业/主题、相关性、流动性和极端风险尚未全部接入中央重估服务。
- 当前快照 verifier 仍是接口；测试 verifier 不是生产身份认证，HMAC测试密钥不能用于生产。
- SQLite 是单机参考实现，不提供生产级 HA、分布式事务或多节点 fencing。
- 无券商连接、无真实订单、无 GitHub 推送。

## 验收

- 公共 `reserve()` 被拒绝。
- 公共 `create_paper_order()` 被拒绝。
- 旧 `CentralRiskService.assess_and_reserve()` 被拒绝。
- 快照 NaN 时间戳被拒绝。
- 快照在等待事务期间过期时，预算预留和订单记录均为零写入。
- 全量测试、ResourceWarning严格模式、compileall和ZIP完整性检查结果见 `V1_30_TEST_REPORT.md`。
