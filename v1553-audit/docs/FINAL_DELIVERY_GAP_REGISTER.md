# 最终交付缺口登记册（历史阶段记录 + V1.55.3当前状态）

# V1.55.3 当前状态补充（2026-12-23）

本节为当前有效状态摘要；下方 V1.50/V1.51 等历史记录保留作变更历史，不应覆盖本节结论。

- 当前工程候选分支：`release/v1.55.3`；最新通过代码/测试提交为 `96a792b168bd383da66f4ca7bdf5110f21f912c6`；最新正式验收文档更新提交为 `db2da706b72ad9078313b0680258c88b27b940af`。
- 当前代码提交的 GitHub Actions 安全/验收 push #51362171857 与 PR #51362178721 均成功：完整后端测试 **858项通过**；compileall、依赖一致性、pip-audit、生产 wheel 构建和69条目制品检查均通过，无已知依赖漏洞。
- 当前代码提交的归档独立验收 push #51362172034 与 PR #51362178729 均成功：归档校验和、隔离安全解包、完整源码恢复、完整后端测试、compileall、生产 wheel 构建及测试辅助文件排除均通过。
- 研究准入现在校验候选/排名版本绑定、候选本地质量和偏差门槛、严格布尔授权标记及非布尔有限数值；累计新增4项回归测试。正式验收报告与生产就绪审查已同步更新。
- 本轮验收仅证明 PAPER/参考工程代码质量，不关闭 UNKNOWN/迟到成交原子恢复、生产券商信任、KMS/HSM/WORM、多主机HA、境内实时行情及独立生产验收等缺口。
- G-021 在当前 wheel 检查范围内 CLOSED；其余G-001至G-020及G-023/G-024状态以本文件表格为准，仍包含PARTIAL/EXTERNAL/BLOCKED项目。
- 集成路径现状：行情/证券池/机会扫描/市场状态/策略研究/Walk-forward/组合风险/资金分配/预交易审查有模块与测试；但`run_integrated_review`不负责抓取真实数据或签发订单。旧`CentralRiskService.verify_result`始终fail-closed，旧预算预留入口封闭；可信快照驱动的PAPER准入走`RiskControlledOrderCoordinator`/`PaperOrderAdmissionService`独立路径。不得将两条路径描述为已经端到端贯通。
- G-002 UNKNOWN权威恢复导入器仍禁用；SQLite nonce/evidence adapter仅为单机参考实现。
- 本项目当前仍是研究/PAPER工程候选，不具备真实券商生产交易准入条件。

---

状态含义：OPEN=未完成；PARTIAL=局部实现；EXTERNAL=需要外部数据/授权/基础设施；BLOCKED=当前架构或证据不足，不得生产启用。

| ID | 领域 | 当前证据 | 状态 | 关闭条件 |
|---|---|---|---|---|
| G-001 | 订单撤单确认与迟到成交 | V1.43封闭调用方自报confirmation_id撤单确认及rejection_id拒单确认，并删除可直接调用的测试专用拒单预算释放旁路；CANCELLED后迟到成交触发追加式隔离事件和账户冻结；CANCEL_PENDING部分成交继续保留撤单状态并冻结未成交预算 | PARTIAL/BLOCKED | 建立生产级独立来源认证；以来源序号、执行时间、累计成交量和订单/成交/预算/会计统一事务解决乱序；多进程与崩溃注入验收通过 |
| G-002 | UNKNOWN权威恢复 | `reconcile_unknown_cancel`拒绝调用方自报确认编号；UNKNOWN订单阻止账户新增风险；V1.55.2修复双人解锁审批期间报告过期竞态，最终审批事务内重验报告时效/时间跨度/来源策略，过期申请拒绝且账户保持锁定 | BLOCKED | 仍需实现针对UNKNOWN订单的独立权威状态解析、订单/成交/现金/持仓/预算原子对账恢复；生产券商身份信任根、来源序号冲突处置和故障演练。账户解锁时效修复不等于UNKNOWN订单恢复 |
| G-003 | 多进程全生命周期竞态 | 已有成交幂等和预算竞争测试；未覆盖所有撤单/成交/拒单/报告乱序竞态 | PARTIAL | 多进程独立实例覆盖所有状态转换、重复/乱序/冲突和进程中断 |
| G-004 | 真实券商接口 | 当前纸面订单，无真实券商提交 | EXTERNAL/BLOCKED | 明确券商API许可、账户权限、生产密钥、沙箱与用户单独授权；先影子后受控上线 |
| G-005 | 证券主数据 | 有基础证券池与过滤代码 | PARTIAL/EXTERNAL | 官方/授权来源、历史点时状态、全市场覆盖、代码变更和公司行为验收 |
| G-006 | 交易日历与历史交易规则 | 有规则历史结构与局部适配；官方完整历史数据未验收 | PARTIAL/EXTERNAL | 覆盖交易日历、板块涨跌幅、新股、ST、停复牌、竞价和规则生效时间 |
| G-007 | 多源行情 | 有AkShare适配和CSV导入，测试使用模拟响应 | PARTIAL/EXTERNAL | 授权真实源、冗余源、连续运行、断点续传、质量和历史数据许可验收 |
| G-008 | ETF穿透 | 有穿透和风险计算逻辑 | PARTIAL/EXTERNAL | 真实授权成分、历史点时成分、覆盖率和未知暴露严格阻断 |
| G-009 | 策略与组合 | 有部分策略、市场宽度、机会扫描和回测 | PARTIAL | 全A股真实数据、成本容量、样本外、市场状态、组合调度端到端验收 |
| G-010 | 全球算法研究平台 | V1.55新增算法分类、Crossref/arXiv/GitHub公开元数据连接器、来源发现收件箱、点时/幸存者偏差/退市数据集准入、持久化实验队列、租约恢复、运行器输出哈希/指标校验及研究发布隔离；V1.55.1进一步在算法候选注册表的实现状态转换处强制执行明确衍生许可白名单，阻止UNKNOWN/research-only/未批准许可绕过发现入口直接登记实现 | PARTIAL | 可信隔离执行集群；独立统计验证器与多重检验控制；资源调度/成本服务；全局发现覆盖率、发布监控和回滚验收。V1.55.1仅关闭注册表的本地许可绕过缺陷，不代表来源许可已由法律/人工核验，也不代表外部代码可安全执行 |
| G-011 | 全球新闻政策事件引擎 | V1.55新增HTTPS白名单RSS/Atom元数据连接器、中英关键词事件分类、方向/影响/不确定性/来源可信度基线、别名证券映射、重复故事新颖度降权；沿用V1.41来源/许可/点时证据注册 | PARTIAL/EXTERNAL | 授权全球新闻/政策连接器；高覆盖多语种NLP/翻译/实体产业图谱；经标注语料校准的可信度与情绪模型；点时事件回测和告警闭环 |
| G-012 | 多智能体/研究审查 | V1.55新增来源、统计、A股微观结构、反方四角色确定性审查面板；证据引用、否决优先、不可执行 | PARTIAL | 接入受治理的LLM角色运行时、独立工具权限、跨模型冲突仲裁、模型评估/红队/提示注入防护和生产安全审计 |
| G-013 | 生产身份与密钥 | V1.45已将HMAC测试夹具移出运行时包；生产身份验证器/密钥托管仍未接入 | OPEN/EXTERNAL | 托管密钥、非对称身份、轮换、撤销、最小权限和独立安全审计 |
| G-014 | 数据库高可用与灾备 | SQLite Online Backup和恢复工具 | PARTIAL | 生产数据库、异地备份、加密、保留策略、RPO/RTO、恢复演练 |
| G-015 | 生产监控运维 | 尚无生产级完整运维闭环 | OPEN | 指标、日志、告警、值班、故障演练、容量与成本管理 |
| G-016 | 中国境内部署 | 已确认部署优先方向，尚未完成实际部署验收 | EXTERNAL | 云账号/预算/域名/网络/安全要求明确并完成境内部署与演练 |
| G-017 | 策略发布审批 | 有研究门槛/部分审批合同；V1.46关闭未绑定独立证据的旧中央风险结果验证入口，等待新合同 | PARTIAL/BLOCKED | 独立验证报告、人工审批、发布冻结、回滚和生产版本不可被研究覆盖 |
| G-018 | 影子运行 | 有纸面基础，未形成真实数据同流影子运行闭环 | OPEN/EXTERNAL | 同一信号流与模拟/影子双跑、偏差和滑点报告、稳定性验收 |
| G-019 | 全局资源成本治理 | V1.53新增本地SQLite预算预留/结算/审计；无供应商用量接入 | PARTIAL | 云供应商账单/用量采集、资源任务执行器强制接入、全局配额服务和成本告警 |
| G-020 | 全系统独立验收 | 当前测试是自动化模块测试，不是完整生产验收 | OPEN | 需求追溯矩阵全部关闭或正式风险接受；独立审查和上线准入结论 |
| G-021 | 测试专用绕过入口隔离 | 测试支持已迁移至 `backend/tests/support`；本轮生产 wheel 隔离安装检查确认不含 tests、support 或 unsafe_builders | CLOSED | 后续每次生产构建持续执行制品扫描与隔离安装验收 |
| G-022 | 已占用风险释放证据 | V1.48 关闭仅凭调用方自报 evidence_id 的旧释放入口；当前保持 fail-closed | CLOSED（仅旧入口已封闭） | 未来实现需独立认证的减仓/平仓报告，并在会计、持仓、敞口、预算统一事务中提交 |
| G-023 | 中央风险授权合同与决策链路集成 | PAPER专用准入服务已原子签发授权；DecisionPipeline可在候选阶段与显式准入阶段分离，并接入可信快照和中央预算；HMAC凭证仅存哈希 | PARTIAL | run_integrated_review完整接入、生产密钥托管、多节点故障验收；MANUAL_LIVE/PRODUCTION独立授权体系 |
| G-024 | 成交执行报告真实性与账本入账绑定 | `UnifiedFillCoordinator.post_fill()` 已强制独立成交报告验证器与签名报告；报告字段与订单及本次成交绑定；来源序号、累计成交量、报告nonce、券商执行ID去重；报告证据与预算/订单/现金/持仓/成交快照在同一 SQLite 事务原子提交；证据不可变并纳入账户审计；重复/乱序/撤单后迟到报告进入隔离并冻结账户 | PARTIAL | 接入真实券商/独立托管的来源身份与签名验证器；完成真实成交、撤单竞态和权威对账恢复；生产级多进程/多节点事务与故障恢复验收；确保真实成交即使事后风险超限也先如实入账再冻结新增风险 |

## V1.43 交易核心拒单旁路封闭增量

- 删除 `OrderLifecycleLedger._reject_paper_order_uncontrolled_for_test()`：此前该测试命名的私有方法仍可被运行时代码直接调用，实际能将订单改为 REJECTED 并释放预算；仅靠“test”命名不能构成安全边界。
- `reject_order()` 继续 fail-closed；回归测试确认调用方自报 `rejection_id` 不会改变订单状态、预留状态、账户 reserved。
- 此修复不提供权威拒单报告认证或生产级统一对账能力，G-001/G-002 仍保持未关闭。

## V1.42 交易核心迟到成交与撤单证据加固

- `confirm_cancel()` 与 `reject_order()` 均拒绝仅凭调用方自报编号释放预算；原子预算释放实现仅保留为显式测试专用私有入口。
- `CANCELLED` 后迟到成交回报触发账户冻结和追加式隔离事件，不在缺乏权威执行证据时擅自入账。
- `CANCEL_PENDING` 期间部分成交继续记账，未成交预算保留。
- 此加固属于 fail-closed 安全措施，不关闭 G-001/G-002；生产来源认证、订单/成交统一对账和崩溃恢复仍未实现。

## V1.42基线证据（历史记录，待复核）

- 历史文档曾记录归档名 `a-share-quant-system-v142-cancel-evidence-quarantine.zip` 及 SHA-256 `a4f77dc4d4abc5c23484d1d65c11980bee2eb0b8935e963a0c3f94e7116574d2`。
- 该哈希与项目交付记录中的 V1.42 哈希不一致；历史段落中的 461 项测试数量也属于后续 V1.43 证据，不能归属于 V1.42。
- 因缺少可复核的 V1.42 原始归档，本段不再把上述哈希或测试结果作为 V1.42 已验证证据。

## V1.40 算法研究治理基础增量

- 新增 `backend/qiyun/algorithm_research.py`：研究候选注册、源码哈希、数据/配置哈希、实验留痕、样本外/走步/成本压力/回撤压力/偏差控制门槛、独立人工审批、研究发布候选及暂停/退役。
- 新增 `backend/tests/test_algorithm_research.py`：6项治理测试。
- 此增量仅关闭“算法候选治理注册表”的基础代码缺口；全球算法发现、自动实验执行、独立统计验证、研究算力调度、论文/开源许可自动核验、模型部署和生产发布仍为 OPEN/EXTERNAL。


## V1.41 新闻政策事件证据基础增量

- 新增 `backend/qiyun/news_event_registry.py`：来源登记、许可标签、内容哈希故事聚类、转载来源关联、发布时间/采集时间校验、事件证据登记和按可用时间的点时查询。
- 新增 `backend/tests/test_news_event_registry.py`：8项来源、去重、时间和事件证据测试。
- 该模块不抓取新闻、不保存原文、不自动判断真伪/情绪/政策影响，也不产生交易信号或执行权限；全球数据源授权和自动分析仍未完成。


## V1.42 交易核心迟到成交与撤单证据加固

- `OrderLifecycleLedger.confirm_cancel()` 现明确拒绝仅凭调用方提供的编号释放预算。该入口在生产来源信任根和统一对账事务实现前保持封闭。
- `UnifiedFillCoordinator.post_fill()` 遇到本地状态为 `CANCELLED` 的订单时，将回报视为状态矛盾：同一SQLite事务内冻结账户并记录 `LATE_FILL_AFTER_CANCEL_QUARANTINED`；不将其伪装成已确认成交，也不把它静默忽略。
- 撤单待确认期间收到部分成交，继续按原规则提交已成交风险，剩余预算不释放，订单仍为 `CANCEL_PENDING`。
- 此处“冻结并隔离”是证据不足时的安全处置，不代表已完成真实券商迟到成交入账；真实生产系统必须接入独立权威回报并在原子对账中如实记账。
- 新增测试覆盖无权威撤单确认不释放预算，以及撤单后迟到成交触发冻结。

### G-021 测试专用绕过入口混入运行时代码
- 状态：代码迁移与生产 wheel 排除规则已完成；云端 CI 仍需运行确认（PARTIAL）。
- V1.44 已从 `backend/qiyun/risk_budget.py` 和 `backend/qiyun/order_lifecycle.py` 删除非受控预算预留/纸面订单构造方法，迁移到 `backend/tests/support/unsafe_builders.py`；V1.45 又将 HMAC 测试验证器/审批验证器从运行时移出。
- 新增回归测试，确认运行时类不暴露上述方法，且运行时 reconciliation 模块不暴露 HMAC 测试验证器；全量测试通过。
- 剩余边界：已新增 setuptools 生产 wheel 配置，仅包含 `qiyun*` 包；本地 wheel 已成功构建并扫描，测试支持文件已排除。CI 中也增加相同构建与扫描步骤，仍需 GitHub Actions 实际运行确认。本项目仍无真实券商提交接口。
- 关闭条件：生产构建清单、制品内容扫描和 CI 验收确认测试支持代码不会进入生产运行制品。


## V1.45 测试身份夹具隔离

- 将 `HMACFixtureVerifier` 和 `HMACFixtureApprovalVerifier` 从 `qiyun.reconciliation` 移入 `backend/tests/support/unsafe_builders.py`。
- 运行时仅保留 `EvidenceVerifier` / `ApprovalVerifier` 协议，由外部注入生产验证实现；测试夹具不进入生产 wheel。
- 此举降低误用风险，不代表生产身份根、券商签名验证或密钥托管已经实现。


## V1.46 旧中央风险结果信任边界收紧

- 审查发现 `CentralRiskService.verify_result()` 仅重新读取预算预留，却未独立验证调用方构造的 `ExposureSnapshot`、快照新鲜度或其与预算预留的原子绑定；旧实现还允许 UNKNOWN 预留状态。
- V1.46 将该旧验证入口改为始终 fail-closed，并新增 OPEN/UNKNOWN 两种状态下伪造风险快照的负向测试。
- 安全影响：依赖旧 `CentralRiskService` 结果的 PAPER/MANUAL_LIVE 集成流程将被阻断；必须实现由中央协调器签发、不可变、时效受控且可独立验证的风险授权合同后才能恢复。
- 这不是生产风险服务的实现，也不意味着中央风险治理完成。


## V1.47 集成风险结果类型安全

- `run_integrated_review()` 对中央风险结果先执行 `CentralRiskResult` 类型检查；不匹配时将敞口证据判为缺失并阻断，不再抛出属性访问异常。
- 新增恶意/错误类型对象负向测试，确认无订单、无券商授权。


## V1.48 已占用风险释放入口收紧

- 审查发现旧 `RiskBudgetLedger.release_committed()` 只验证调用方传入的 `evidence_id` 非空，并未独立认证该证据或验证持仓/会计/敞口确实下降，因而可由调用方自报编号释放 committed 风险预算。
- V1.48 将该入口改为 fail-closed；新增测试确保 reservation committed 和账户/资产/策略三级 committed 余额保持不变。
- 影响：风险预算只能在未来可信减仓/平仓成交对账协调器的统一事务中释放；目前不提供独立释放路径。


## V1.49 UNKNOWN 账户级风险冻结

- `OrderLifecycleLedger.mark_unknown()` 进入 UNKNOWN 时，现于同一事务内冻结剩余预算并设置账户级 `reconciliation_locks`，防止新的风险创建/成交继续使用可能已经过期的本地持仓认知。
- 新增回归断言确认账户锁写入。
- 该账户锁只能由独立认证对账和双人审批机制恢复；生产来源认证和 UNKNOWN 原子恢复仍是 G-002 阻断项。


## V1.50 UNKNOWN 订单账户级新增风险闸门修正

- 在受控订单创建事务中检查账户是否存在 UNKNOWN 订单；存在则拒绝新增风险。
- 不把 UNKNOWN 自动写入 `reconciliation_locks`，以免连带阻断后续经独立验证的成交回报入账；UNKNOWN 预留仍冻结。
- 新增测试覆盖 UNKNOWN 阻断新订单，且对账锁未被错误置位。真实券商成交证据认证和 UNKNOWN 恢复仍为 BLOCKED。


## V1.50 源码复核与 V1.51 整改起点

- 在当前交付归档解压目录重新执行 `PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`：468 项测试通过（Python 3.13，ResourceWarning 严格模式）。
- 复核确认 `CentralRiskService.verify_result()` 无条件返回 False；`DecisionPipeline` 与 `run_integrated_review()` 仍依赖该旧接口，因此 PAPER/MANUAL_LIVE 交易审查路径被阻断。此阻断属于安全关闭，不应通过放松验证解决。
- 复核 `RiskControlledOrderCoordinator.create_order()`：已在 SQLite 写事务内复核快照来源、时效、内容哈希、组合风险、中央风险重估、预算、nonce、UNKNOWN 与幂等键，并原子创建纸面订单及预留；但尚无独立授权凭证签发/验证/消费生命周期。
- 新增 `docs/V1_51_CENTRAL_RISK_AUTHORIZATION_CONTRACT.md`，冻结 PAPER/PRODUCTION 信任隔离、授权字段、签发/消费/撤销/过期、原子性及测试要求。该文件是设计约束，不代表代码已实现。
- 新增 G-024：成交后账户快照虽由快照验证器认证，但不能替代逐笔成交执行报告认证；当前 `post_fill()` 的价格、费用、执行时间等仍来自调用参数。新增 `qiyun.execution_evidence` 契约原语及8项测试，覆盖独立验证器边界、字段绑定、报告哈希、来源序号和累计成交量；该原语尚未接入 `post_fill()`，因此 G-024 仍为 OPEN/BLOCKED。
- 本轮在离线环境使用已安装 setuptools（`--no-build-isolation`）重新构建生产 wheel：52 个归档条目、48 个 qiyun 运行时文件；扫描未发现 tests/unsafe_builders，隔离安装导入烟测通过。默认隔离构建因环境无法联网下载 build dependency 失败，不代表源码构建失败。当前 wheel SHA-256：`df9c0945d4007af915dd61217df1a72b730623bf01f51c1dab3ed100fe81f30e`。
- 当前未执行 GitHub 云端 CI，未接入真实行情/券商/生产密钥，未完成境内部署及独立验收；系统仍不具备实盘准入条件。

## V1.51 工作副本新增：成交执行报告合同原语（G-024，未关闭）

- 新增 `backend/qiyun/execution_evidence.py`：定义 `ExecutionReport`、`ExecutionReportVerifier`、规范化内容哈希及 `verify_execution_report()`。报告必须由独立注入验证器返回字面量 `True`，并绑定账户、来源、券商成交编号、来源序号、累计成交数量、订单、证券、方向、数量、价格、费用、带时区执行时间和nonce。
- 增加类型/数值/哈希格式校验，防止布尔值冒充整数、非有限金额、错误累计量和报告字段篡改。
- 新增 `backend/tests/test_execution_evidence.py` 11项专项测试；全量测试 479 项通过（Python 3.13，`ResourceWarning` 严格模式）。
- `python -m compileall -q backend`、Legacy JavaScript `node --check`、三个 GitHub Actions YAML 解析均通过。
- 本地生产 wheel 构建成功，53个归档条目；包含 `qiyun/execution_evidence.py`，不包含 `tests` 或 `unsafe_builders`。隔离安装导入烟测通过。该工作副本 wheel 仍沿用项目元数据版本 1.50.0，不能作为最终 V1.51 发布制品。
- 重要限制：合同原语尚未接入 `UnifiedFillCoordinator.post_fill()`，尚无成交报告唯一性/来源序号持久化、乱序处理和账本原子绑定；G-024 继续 OPEN/BLOCKED。

## V1.51 工作副本：GitHub 导入工作流修正

- `.github/workflows/import.yml` 不再硬编码 V1.50 ZIP 名称、PR 标题和固定分支；改为要求仓库根目录恰有一个 `a-share-quant-system-*-final-delivery.zip`，从 `pyproject.toml` 读取版本，并以 workflow run ID 隔离 PR 分支。
- 保留 ZIP 路径穿越、符号链接、重复路径、大小和 CRC 检查；仍然是把归档内容合并覆盖到仓库工作树，因此 PR diff 必须人工审阅。
- GitHub Actions 是否允许 `GITHUB_TOKEN` 创建 PR 由仓库设置决定；未在真实 GitHub 环境触发或验证。

## V1.51 工作副本新增：T+1 日期边界修复

- 复核 `t_plus_one_sellable()` 时发现，若传入交易日早于买入日，旧逻辑会错误返回当前可卖数量。已改为买入日之前及买入当日均返回0；只有交易日晚于买入日才返回持仓与可卖数量的较小值。
- 既有 T+1 测试增加“买入日前不可卖”和“买入日后可卖”断言；全量回归仍为479项通过。
- 该函数仍是普通A股T+1简化规则；ETF、债券及其他特殊品种必须使用独立的证券类型/交易所规则，不能套用此函数。


## V1.52.0 工作副本后续整改：G-024 本地 PAPER 成交报告原子接入

- `UnifiedFillCoordinator` 新增必需的 `execution_report_verifier` 与 `execution_report` 入参；未提供独立验证器或签名报告时拒绝成交写入。
- 在 `BEGIN IMMEDIATE` 事务内，将报告绑定到账户、订单、证券、方向、数量、价格、费用、时区执行时间、来源序号及累计成交数量；来源序号必须单调递增。
- 新增 `execution_report_evidence` 不可变表，持久化来源、券商执行ID、序号、累计成交量、规范化哈希、nonce和执行时间；与统一成交提交、预算、现金、持仓及成交后快照证据处于同一事务。
- 新增 `execution_report_quarantine` 不可变隔离表。重复执行ID/nonce、乱序序号和撤单确认后的迟到成交报告均持久化证据并冻结账户；不将冲突报告静默丢弃。
- `audit_account()` 将逐笔成交执行报告证据纳入完整性核对，缺失或哈希/订单绑定不一致时锁定账户。
- 新增测试覆盖缺失报告 fail-closed、报告证据不可变、审计缺失锁定、迟到成交报告隔离。成交专项测试29项通过；该阶段全量测试481项通过。
- 仍未关闭：独立 verifier 当前为注入式边界，测试使用测试 verifier；生产券商签名/来源认证、权威对账恢复、分布式数据库事务及实盘环境均未提供。G-024仅标记 PARTIAL，不可据此实盘。


## V1.52.0 工作副本后续整改：G-023 PAPER 授权准入服务

- 新增 `qiyun.paper_order_admission.PaperOrderAdmissionService`，只允许签发 `PAPER` 授权；拒绝将 PAPER 凭证用于 `MANUAL_LIVE` 或 `PRODUCTION`。旧 `CentralRiskService.verify_result()` 保持永久 fail-closed。
- `RiskControlledOrderCoordinator.create_order()` 默认拒绝没有准入签发回调的直接调用；仅由准入服务通过事务内签发回调创建纸面订单。授权记录与账户快照nonce、中央风险重估、预算预留、纸面订单和风险证据在同一 SQLite `BEGIN IMMEDIATE` 事务提交。签发失败时订单与预算一并回滚。
- 凭证使用运行时注入的至少32字节 PAPER HMAC 密钥生成，数据库只存 token SHA-256；授权绑定账户、订单、预算预留、证券、方向、数量、价格/止损、风险金额、策略、政策版本、快照/重估/组合风险摘要、来源及观测时间。
- 支持相同请求幂等返回同一授权、一次性消费、独立风险管理授权器控制撤销、过期拒绝消费且不自动释放风险预算；消费时重新校验订单、预留、快照/风险证据及授权绑定。授权状态变更受数据库触发器约束，审计事件不可变。
- 新增测试覆盖原子签发/回滚、幂等、单次消费、过期、撤销、跨环境/账户拒绝。G-023相关测试通过；当前全量测试490项通过（Python 3.13，`-W error::ResourceWarning`）。该服务是单机 SQLite PAPER 参考实现；尚未接入 DecisionPipeline / integrated_review，也未建立生产密钥托管或 MANUAL_LIVE/PRODUCTION 授权，因此 G-023 标记 PARTIAL，不代表生产授权恢复。


## V1.52.0 生产 wheel 隔离验收（G-021）

- 使用项目声明的 setuptools 构建后端生成 `qiyun_a_share_quant-1.51.0-py3-none-any.whl`，并安装到独立 target 目录。
- 隔离导入 `qiyun.unified_fill`、`qiyun.paper_order_admission`、`qiyun.execution_evidence` 成功。
- wheel 共54个归档条目；检查确认不包含 `backend/tests`、`tests`、`unsafe_builders`。G-021在本次制品范围内关闭；后续每次正式构建仍需重复扫描。

## V1.53.0 本地资源成本预算治理增量（G-019）

- 新增 `backend/qiyun/resource_governance.py`：按账户、资源类别（DATA/COMPUTE/STORAGE/NETWORK/LLM/OTHER）和UTC月份配置硬预算；任务启动前原子预留；任务完成后以实际金额结算；未启动任务可释放预留；未配置预算时拒绝启动可计费任务。
- 幂等键绑定金额与证据引用；冲突重试拒绝；所有资源预留和预算变更写入不可变事件；SQLite `BEGIN IMMEDIATE` 串行化并发预留。
- 实际费用超过预估或预算时如实记录，不伪造回滚外部已发生的费用；超限状态阻断该周期后续预留。
- 新增13项测试，覆盖硬上限、幂等、超支结算、释放、非法金额/时间、不可变审计和双进程并发竞争。
- G-019由OPEN调整为PARTIAL：本地预算账本与调用前预留能力已实现；云供应商账单/用量采集、存储/网络计量适配、资源任务执行器强制接入、全局配额服务和成本告警仍未完成。不得宣称全局成本治理关闭。

## V1.53.0 PAPER 决策流水线接入（G-023）

- `DecisionPipeline`新增受控 `paper_admission_service` 注入；初始化时要求决策政策与准入服务中央风险政策的ID、版本和SHA-256完全一致。
- PAPER决策在此模式下只形成 `PAPER_CANDIDATE`，不创建订单；只有显式调用 `admit_paper_order()`，并提供账户绑定的 `PortfolioSnapshot`，才会进入 `PaperOrderAdmissionService`。准入协调器继续独立验证快照签名、ETF穿透/行业/主题/流动性/相关性、组合风险、中央预算和授权签发事务。
- MANUAL_LIVE不复用PAPER凭证，旧 `CentralRiskService.verify_result()` 仍保持fail-closed；没有生产授权就不产生实盘订单。
- 新增测试覆盖候选与订单分离、真实PAPER服务链路、缺少服务/快照或未通过候选时拒绝。
- G-023仍为PARTIAL：DecisionPipeline到PAPER准入已接通；`run_integrated_review`尚未接收可信账户快照并输出可供PAPER准入的完整授权请求，生产密钥托管、多节点验收及MANUAL_LIVE/PRODUCTION独立授权未完成。


## V1.54.0 本地权威订单终态报告协调器增量（G-001）

- `OrderLifecycleLedger`新增`apply_authoritative_terminal_report()`：必须注入独立报告验证器；验证器缺失、返回非字面量True或抛异常均拒绝。报告绑定来源/账户/订单/证券/方向/订单数量/累计成交数量/终态/时间/nonce。
- 来源序号按来源与账户全局严格递增；报告表唯一约束序号和nonce，证据不可变。完全相同报告重放幂等返回；同序号内容冲突、nonce重放、序号倒退触发账户级`reconciliation_locks`。
- 对CANCELLED/REJECTED，必须报告累计成交量与本地统一账本已入账数量完全一致；不一致时锁定账户且不释放预算。
- 订单终态、报告证据、预算三层（账户/资产/策略）剩余预留释放、预算事件和生命周期审计事件在同一SQLite `BEGIN IMMEDIATE`事务提交。
- 新增5项专项测试，覆盖权威撤单、无效验证器、累计成交量不符、完全重复报告幂等和证据不可变。
- G-001仍为PARTIAL/BLOCKED：验证器是注入式边界，尚无真实券商来源身份/签名根；撤单后迟到真实成交的全量对账、UNKNOWN账户恢复、多进程/多节点故障演练仍未完成。此参考实现不得直接接入实盘。
