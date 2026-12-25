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

## 4A. MANUAL_LIVE 审批真实性强制门

- 风险政策 JSON 中的 `status=approved`、参数 `approval_status=approved`、`approved_by` 和时间戳都只是声明，不能单独构成实盘审批。
- `load_risk_policy(..., stage=MANUAL_LIVE)` 必须注入外部 `approval_verifier`，并且验证器必须对完整 `RiskPolicySnapshot` 返回字面值 `True`；异常、缺失、`1`、字符串等 truthy 返回值一律拒绝。
- MANUAL_LIVE 政策必须包含非空 `approval_reference`，供外部验证器关联审批签名/证据记录。快照仅在验证成功后设置 `approval_verified=True`；下游 `RiskEngine`、`DecisionPipeline` 和集成审查只接受 `live_approved` 快照。
- 仅有完整审批元数据但未经过外部验证的快照，不具备 MANUAL_LIVE 效力。SHA-256 只绑定政策内容，不替代外部签名、身份、角色和密钥验证。
- `GUARDED_AUTO` 在当前版本无条件拒绝，即使政策元数据齐全、外部验证器返回成功也不能开启自动交易。
- 该验证器目前是外部集成接口；仓库未部署生产 IdP/KMS/HSM、签名验证服务或角色权限系统，因此不能把当前代码状态描述为已经具备真实实盘审批能力。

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
