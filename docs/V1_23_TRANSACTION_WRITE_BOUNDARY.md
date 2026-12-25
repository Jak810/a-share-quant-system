# V1.23 统一交易写入边界与旧成交接口封闭

## 目标与范围

V1.22 已提供 `UnifiedFillCoordinator.post_fill()`，但风险预算、订单生命周期、会计账本仍暴露可独立提交成交的旧 API。V1.23 将这三个旧入口改为明确拒绝写入，成交只能由统一协调器在同一 SQLite `BEGIN IMMEDIATE` 事务中更新预算、订单、现金、持仓及事件记录。

## 已实施的边界

- `RiskBudgetLedger.commit_fill()`：封闭，调用时抛出 `PermissionError`。
- `OrderLifecycleLedger.record_fill()`：封闭，调用时抛出 `PermissionError`。
- `PersistentPaperAccountingLedger.apply_fill()`：封闭，调用时抛出 `PermissionError`。
- 唯一受支持的纸面成交写入入口：`UnifiedFillCoordinator.post_fill()`。
- 订单创建、确认、撤单请求/确认、UNKNOWN状态与预算预留生命周期仍由订单/预算模块管理；这些不是成交入账，不应错误地强行塞进成交 API。
- 会计账户初始化、预算限额配置和预算预留仍是独立管理操作；本次封闭的是成交写入，不是全部账本管理功能。
- 增加负面回归测试，确保旧接口被调用时不会产生任何账本副作用；协调器正向测试验证跨账本成交仍可完成。

## 重要安全边界

Python 私有命名和模块级 API 封闭属于应用层防绕过措施，不等于数据库权限隔离。任何能直接打开 SQLite 文件并执行 SQL 的本机进程，仍可能绕过 Python API。生产部署必须进一步实施数据库文件访问控制、服务进程隔离、最小权限和受控写入服务；SQLite 单机参考实现不能作为多进程/多主生产交易架构。

## 未在本版本宣称完成

- 未完成所有交易生命周期写操作的统一协调（撤单、UNKNOWN恢复、对账恢复仍有独立事务）。
- `risk_amount` 仍是协调器调用方输入，尚未由可信风险重估模块独立计算/验证。
- 尚未完成完整四账本/多账本独立不变量审计及自动锁账户闭环。
- 未实现数据库损坏恢复、生产级备份恢复演练、HA或分布式事务。
- 未连接券商、未创建或提交真实订单。

## 验收原则

旧成交 API 的负面测试必须通过；统一协调器成交正向测试必须通过；全量测试、ResourceWarning 严格检查、compileall 和 ZIP 完整性检查分别记录。任何未执行/超时项目不得标记为 PASS。
