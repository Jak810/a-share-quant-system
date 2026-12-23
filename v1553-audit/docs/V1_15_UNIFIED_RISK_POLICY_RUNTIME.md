# V1.15 统一风险政策加载、注入与版本追踪

## 1. 本轮目标

将 V1.14 的政策解析器接入实际应用入口，避免研究/交易流程在不同模块各自创建默认 `RiskConfig`，并将政策身份写入决策与审查证据。

## 2. 已实施

- 新增 `load_runtime_policy()` 作为显式运行时加载入口；加载结果包含政策文件原始字节 SHA-256。
- `RiskPolicySnapshot.parameter_status` 使用只读映射，防止调用方在运行时改写参数审批状态。
- `RiskEngine` 支持注入中央 `RiskPolicySnapshot`；禁止同时传入独立 `RiskConfig` 与政策快照，防止双来源冲突。
- `MANUAL_LIVE` 风险评估没有完整批准且已生效的政策快照时直接拒绝。
- `DecisionPipeline` 的 PAPER / MANUAL_LIVE 路径必须注入中央政策；GUARDED_AUTO 仍始终禁止。
- 决策结果记录 `policy_id`、`version` 和 `content_sha256`。
- 资金分配和组合风险诊断支持直接消费同一政策快照；同时传入 `config` 和 `policy` 会被拒绝。
- `run_integrated_review` 的 PAPER / MANUAL_LIVE 路径缺少政策快照时阻断；同一快照用于组合风险与资金分配，并把政策身份哈希纳入必需的 `risk_policy` 证据。
- `REQUIRED_CHECKS` 增加 `risk_policy`，缺失时按 UNKNOWN/阻断处理。

## 3. 参数政策现状

仓库当前 `config/risk.json` 仍是草案。2%单笔风险、25%单股上限、50%总敞口为已确认硬约束；10%最大止损距离仍待正式确认；3%单日亏损和15%最大回撤仍未批准。因此草案只能用于 ANALYSIS/PAPER，不具备 MANUAL_LIVE 或自动交易效力。

## 4. 重要安全边界

- 本轮没有启用真实券商连接、没有创建真实订单，也没有实现券商授权。
- `MANUAL_LIVE` 仅表示人工复核流程，不是下单许可。
- `GUARDED_AUTO` 仍被禁止。
- `RiskEngine`、`allocate_capital` 和 `assess_portfolio_risk` 的低层研究接口仍保留显式 `RiskConfig` / 默认研究配置兼容性，以免破坏独立研究和单元测试；正式应用入口 `DecisionPipeline` 与 `run_integrated_review` 已对 PAPER / MANUAL_LIVE 强制要求中央政策快照。生产接入必须只通过这些受控入口或后续统一服务容器，不得直接调用低层兼容接口作为交易授权。
- JSON 内 `approved_by` 字段只是声明，不是身份认证；正式审批仍需外部身份、职责分离、审计存储、签名/哈希可信根和部署权限控制。
- SHA-256 用于内容追踪，不等于签名验证，也不能防止有权写文件者替换政策及其哈希。

## 5. 多重检验证据绑定补充

- 算法验证证据清单现在必须包含 `multiple_testing_report_sha256` 与 `multiple_testing_method_version`。
- 当前接受的方法标识为 `cscv-pbo-v1`；缺少报告摘要或使用未知方法版本时，拒绝进入 `VALIDATED`。
- 该摘要由独立证据验证器负责解析、取证并核验其与候选、实验、数据、配置和报告之间的绑定关系。仓库内的哈希字段本身不证明报告真实，也不证明 PBO 数值达到任何经过校准的阈值。
- 当前尚未部署可信独立验证服务，也未完成真实 A 股数据的 PBO 研究校准。因此这是准入证据结构的加固，不代表多重检验控制已经完成或策略已通过统计准入。

## 6. 验收

- 覆盖缺少政策、未批准政策、配置双来源冲突、政策哈希追踪、只读审批状态。
- 完整测试命令：`PYTHONPATH=backend python -m unittest discover -s backend/tests -v`。
- 另执行 `-W error::ResourceWarning` 严格资源警告测试及 `compileall`。
- 测试通过不等于盈利、数据真实性、交易权限、生产就绪或实盘批准。
