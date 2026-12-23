# PAPER 审查—人工策略审批—订单准入编排

## 目的

把研究审查与 PAPER 订单准入接成一条受控链路，同时保持研究层无交易权限。该流程不签发 MANUAL_LIVE/PRODUCTION 凭证，不连接券商，不提交真实订单。

## 阶段顺序

1. `run_integrated_review` 汇总行情质量、市场状态、策略研究、样本外验证、组合风险、资金分配和风险政策证据，生成不可执行的审查记录。
2. PAPER 阶段的 `central_risk_budget` 与 `exposure_ledgers` 可标记为 `DEFERRED`，但仅限这两个检查项。原因是预算预留应发生在人工审批之后，而不是提前占用。
3. `PaperReviewOrderOrchestrator` 只接受 `AuthorizationStage.PAPER`、`READY_FOR_HUMAN_REVIEW` 审查、完整必需检查，以及上述两个明确的 PAPER 延后检查。
4. 审批载荷必须精确绑定 review ID、风险政策 SHA-256、账户、策略ID/版本/制品SHA-256、预算幂等键、客户订单幂等键、资产类别、证券、方向、数量、价格、止损价、账户快照哈希、审批人身份/角色、有效期和一次性 nonce。
5. `StrategyApprovalVerifier` 必须由宿主注入真实独立验证实现。验证器必须基于受治理的身份目录、角色授权和受保护的签名密钥；本仓库不提供伪造的生产信任根。
6. 验签成功后，审批 nonce 在 SQLite 中以唯一键持久消费，并由触发器禁止更新/删除。订单创建事务再次核对 nonce 摘要与审批有效期，并把 review ID、审批摘要/签名摘要、审批人、策略版本/制品哈希、有效期和 nonce 写入最终 PAPER 授权的不可变绑定。若在消费 nonce 后、订单准入前进程崩溃，该审批会被烧毁，需要重新审批；这是有意的 fail-closed 行为。
7. 现有 `PaperOrderAdmissionService` 与 `RiskControlledOrderCoordinator` 是最终且唯一的 PAPER 订单准入门：它们重新验证账户快照签名/来源、时效、快照哈希、ETF 穿透、行业/主题、相关性、流动性、订单后组合风险、中央风险重估、风险政策身份、预算余额、锁定状态和快照 nonce。资金分配已把默认手续费率 0.03% 与滑点率 0.10% 纳入每股风险计算，与中央风险重估成本模型保持一致，并在单一 SQLite 写事务中完成预算预留、订单、证据与 PAPER 授权记录。

## 安全边界

- `DEFERRED` 不等于跳过检查。只允许 PAPER 阶段的中央风险预算与敞口账检查延后；实际准入时必须重算并拒绝任何不满足条件的请求。
- MANUAL_LIVE、PRODUCTION、GUARDED_AUTO 均不由此编排器放行。
- 研究审查不能创建订单或授予券商权限。
- 审批验证器若缺失、异常或返回非字面量 `True`，请求必须失败关闭。
- 该 nonce 表和订单账本目前是单主机 SQLite 参考实现。生产多主机部署仍需具备强一致性/防回滚存储、KMS/HSM、身份提供方、双人复核和独立审计。
- 本流程不替代独立券商成交回报认证、生产级数据库 HA/DR、行情授权、境内部署和独立验收。

## 测试

新增 `test_paper_review_orchestrator.py` 覆盖合法签名审批、审查阻断、订单意图不匹配、签名拒绝、过期审批、非 PAPER 环境、nonce 重放和风险政策哈希格式；另有端到端测试串联真实集成审查、签名审批、账户快照验证、中央风险重估、预算预留、PAPER订单和一次性授权消费。集成审查测试覆盖 PAPER 延后核验与 MANUAL_LIVE fail-closed。

完整测试数量和 CI 结果以对应最新 GitHub Actions 运行记录为准；不得用较早提交的测试结果替代最新提交的验证。
