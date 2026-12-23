

## 2026-12-23 最新验收增量：恢复清单预览不可变性

- 源码提交：`bf980c389ae15d2a6486ee69654eff63a286a7ed`。
- `RecoveryCommitProposal.preview`现递归冻结：嵌套映射不可写、嵌套列表转为不可变元组；规范化时拒绝非字符串映射键。
- 新增回归测试，覆盖顶层和多层嵌套修改均被拒绝。
- Push/PR安全验收均通过，完整后端测试 **859项通过**；Push/PR归档验证均通过。compileall、依赖一致性、pip-audit、生产wheel构建和69项wheel内容验证通过，未发现已知依赖漏洞。
- 该增量只强化只读恢复提案的数据完整性，不代表恢复协调器已实现。恢复导入器仍禁用；不得补记隔离成交、消费恢复nonce、释放UNKNOWN预留或解锁账户。
- 生产券商信任根、双人真实身份认证、KMS/HSM、WORM、跨主机事务协调/fencing/HA、独立全账户复核及独立解锁仍为未关闭缺口。系统维持PAPER/reference，实盘开关关闭。


## 2026-12-23 最新验收增量：策略族完整性证明接入排名入口

- 源码提交：`4e812bb`、`1c7eb57`、`58c7dff`、`ef12aeb`（最终验收源码头：`ef12aeb1187a0bb7901145e3f278ee9c59189525`）。
- 排名入口不再接受调用方自行传入的 `family_complete=True` 作为完整策略族证明；必须提供有效期内的签名 `ExperimentFamilyAttestation`、独立签名验证器和带时区的验证时刻。
- 签名证明绑定策略族ID、实验库存摘要、实验数量、签发者和候选集合摘要。候选集合摘要覆盖完整候选记录，包括版本、代码/证据摘要、统计指标、偏差控制标志和数据质量证据；签名后修改OOS Sharpe等字段将导致校验失败。
- Push/PR安全验收均通过，完整后端测试 **865项通过**；Push/PR归档验证均通过。compileall、依赖一致性、pip-audit、生产wheel构建和69项wheel内容验证通过。
- **仍未解决的根本限制：**签名验证只能证明受信签发者签署了该库存声明，不能独立证明签发者确实收集了全部实验。生产级追加式实验注册表、独立审计的全量实验清单生成和签发者信任生命周期仍未完成。
- 研究排名/准入不授予券商或生产执行权限；实盘开关仍关闭，PR仍为Draft/Open/未合并。


## 2026-12-23 最新验收增量：研究准入时重新验证签名策略族

- 源码提交：`20ceae5`、`dd3c351`、`4fa37be`（源码验收头：`4fa37be10d3ae75e9d445005b37924be48d310d8`）。
- 双人研究准入账本现在必须再次收到签名实验族证明和完整候选集合；准入时重新验证签名与有效期，确认当前候选版本在签名集合中恰好出现一次，并按提交的门槛重新计算完整策略族排名。
- 任何调用方自行构造、与完整集合重算结果不完全一致的 `RankedCandidate` 都会被拒绝，避免伪造排名对象绕过签名排名入口。
- Push/PR安全验收均通过，完整后端测试 **865项通过**；Push/PR归档验证均通过。compileall、依赖一致性、pip-audit、生产wheel构建和69项wheel内容验证通过。
- 仍需独立可信签发者、生产级追加式实验注册表和独立审计的全量实验清单生成；签名本身不能证明库存生成过程没有遗漏实验。
- 该变更仍属研究治理，不授予任何交易执行权限；PAPER/reference，实盘开关关闭。


## 2026-12-23 最新验收增量：签名数据来源进入研究排名/准入，实验注册表接入签名证明

- 已验收源码头：`cbfe59ccba1626411b88170702b73a0f99c4c09f`。
- `ResearchCandidate`现可携带`SignedDatasetManifest`，绑定provider、dataset、snapshot、数据SHA-256、schema SHA-256、获取时间、可用时间和签名密钥ID。
- 排名入口和双人准入入口均重新执行独立签名验证、可信provider白名单、数据哈希一致性和as-of可用时间检查；缺失、伪造、不可信、哈希不匹配或未来数据均产生`DATASET_PROVENANCE_UNVERIFIED`阻断，不能成为eligible候选。
- 候选族签名摘要覆盖数据来源manifest的规范化签名载荷和签名；验证结果绑定候选ID、版本、artifact摘要和manifest摘要，防止相同数据哈希的其他候选复用来源证明。
- `attest_sealed_experiment_family`现从追加式实验登记库读取已封存库存摘要/数量，再由外部注入签名器生成签名实验族证明；拒绝未封存库存和库存数量不足。
- 回归覆盖：有效manifest、缺失manifest、不可信provider、伪造签名、候选间证明复用、已封存库存签发和库存不足。
- Push/PR安全验收均通过，完整后端测试 **883项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和wheel内容验证均通过。
- **仍未关闭的生产缺口：**签名密钥/KMS或HSM和密钥生命周期、可信provider白名单的独立治理、上游数据真实性/完整性、研究runner全量实验登记集成、独立库存完整性审计。SQLite登记库仍为单机参考实现，未提供跨主机HA/fencing。
- 本增量仍为研究治理，不授予交易执行权限；实盘开关关闭，恢复导入器禁用，PR保持Draft/Open/未合并。


## 2026-12-23 追加验收：封存实验族拒绝数据库层面的越权追加

- 源码头：`40ed7b2b26d58901038c2d07d6ca8687d7faccf6`。
- 新增SQLite数据库级触发器：实验族封存后，即使绕过应用层API直接执行SQL INSERT，也会被数据库拒绝；原有UPDATE/DELETE保护和封存后摘要校验保留。
- 新增直接SQL追加回归测试，确认插入失败且封存库存数量不变。
- Push/PR安全验收均通过，完整后端测试 **884项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和wheel内容验证均通过。
- 此项仅增强单机SQLite登记库的封存完整性，不等于WORM存储、跨主机共识或上游实验全量完整性证明；runner集成、独立审计、外部签名密钥治理和HA/fencing仍未关闭。


## 2026-12-24 恢复事务边界复核：区分常规成交协调与隔离成交恢复

- 复核文件：`unified_fill.py`、`accounting_ledger.py`、`order_lifecycle.py`、`risk_budget.py`、`reconciliation_importer.py`及恢复计划/提案模块。
- 已存在的 `UnifiedFillCoordinator` 将风险预算、订单生命周期和纸面会计账本绑定到同一SQLite数据库，并通过统一事务处理常规已验证成交；这是单机PAPER常规成交路径，不是分布式/HA能力。
- 该协调器尚未提供隔离成交恢复提交路径。隔离证据、恢复双人授权、恢复nonce消费、quarantine resolution、恢复回执、完整账户快照复核及独立解锁，尚未被证明在同一事务中形成完整写入闭环。
- 因此不能仅因常规成交已有统一协调器，就启用 `ReconciliationOnlyImporter` 或把 `RecoveryCommitProposal` 变成可执行提交。恢复功能继续禁用；不得补记隔离成交、消费恢复nonce、释放UNKNOWN预留或解除对账锁。
- 下一阶段必须在现有单一事务边界内设计专用恢复提交，并补齐崩溃注入、并发重放、幂等回执、账本指纹过期、nonce重放和全量回滚测试；生产启用仍需独立信任根、HA/fencing与独立全账户复核。



## 2026-12-24 研究实验登记同步适配器

- 新增 `qiyun.research_experiment_pipeline.ResearchExperimentRecorder`，将 `AlgorithmResearchRegistry.record_experiment` 的实验记录显式镜像到 `AppendOnlyExperimentRegistry`，同时登记 SUCCEEDED、FAILED、ABANDONED、EXCLUDED 结果。
- 库存同步失败时抛出带 experiment_id 的 `ExperimentInventorySyncError`；同一 experiment_id 可幂等重试，未同步成功不得封存或签发策略族完整性证明。
- 新增测试覆盖正常同步、失败/放弃试验登记、镜像中断重试、冲突重放和时间/结果校验。
- **重要边界：**算法研究库与实验库存仍是两个独立 SQLite 数据库，当前镜像不是跨库原子事务；该适配器只为显式调用此入口的实验提供登记，不证明所有上游 runner/搜索分支都已接入。生产完整性仍要求 runner 强制接入、启动/终止事件捕获、独立清单审计和受治理签名器。不可把此适配器宣称为全量实验自动采集完成。


## 2026-12-24 研究实验登记桥接器并发验收

- 源码验收头：`076c0d64d792381a1cab3a01ed5bfcb84388e590`。
- `ResearchExperimentRecorder` 将算法实验记录显式镜像到封存实验族登记库；覆盖成功、失败、放弃和排除结果。镜像故障要求相同实验ID重试，未同步不得封存/签发。
- 新增第六项并发回归：8个并发重复提交最终只形成一条算法实验记录和一条库存记录。
- Push/PR安全验收均通过，完整后端测试 **890项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建及wheel内容验证均通过。
- 此适配器仍跨两个独立SQLite库，不是跨库原子事务；只覆盖主动调用适配器的路径，不证明上游runner全量实验完整性。强制runner接入、开始/结束事件捕获、独立库存审计、外部签名密钥治理及多主机HA/fencing仍未关闭。


## 2026-12-24 库存一致性复核与并发验收

- 最新源码验收头：`a19c58f021265beddac1fe40d84257a13d9ddb4a`。
- 实验登记桥接器将artifact摘要绑定算法候选已登记代码摘要，并将candidate_id/outcome纳入规范化实验结果证据。
- 新增只读 `verify_family_inventory_parity`，比较算法研究库中已登记实验与实验族库存；缺失镜像、畸形记录和证据不一致均拒绝通过。它不负责封存或签发证明，两个SQLite库独立读取，不构成跨库原子冻结，也不证明上游runner没有遗漏。
- 8项专项回归覆盖正常镜像、失败/放弃实验、镜像故障重试、冲突重放、8路并发重复提交、库存缺失、代码摘要绑定及元数据校验。
- Push/PR安全验收均通过，完整后端测试 **892项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和wheel内容验证均通过。
- 上游runner强制接入、独立库存完整性审计、签名密钥治理和多主机HA/fencing仍未关闭。


## 2026-12-24 研究runner执行包装器验收

- 源码验收头：`ebdaf67ff987f12bb304ac529f0f93a35f7de75a`。
- 新增 `ResearchExperimentRecorder.run_experiment`：执行研究回调；成功时先写入成功实验记录再返回；异常时先写入FAILED记录再重新抛出原始异常；非映射结果记为FAILED并拒绝。失败证据仅保存异常类型和SHA-256摘要，不保存原始异常文本。
- Push/PR安全验收均通过，完整后端测试 **895项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和wheel内容验证均通过。
- 该包装器是可选入口，尚不能证明所有现有runner/搜索分支都已迁移；进程崩溃/断电发生在完成记录之前时，尚不能自动记为ABANDONED。强制runner迁移、持久化开始事件、独立库存审计、签名密钥治理和HA/fencing仍未关闭。



## 2026-12-24 研究实验崩溃恢复与回测入口验收

- 源码验收头：`310ff366a52288272d25645f67ca1d990bf5a977`。
- 新增持久化 `STARTED` 事件，保证实验回调执行前已有可恢复记录；恢复流程必须获得外部进程/租约权威的字面值 `False` 才能将实验记为 `ABANDONED`，超时本身不构成进程死亡证明。
- 若算法研究库已有不可变结果、但独立库存库镜像中断，恢复会从原结果补齐库存，不重新执行实验。另提供开始事件写入前产生的孤立活动租约清理流程，同样要求外部确认进程不存在。
- 新增 `run_backtest` 入口，将研究回测执行纳入持久化实验包装器；只保存有限、可JSON序列化的摘要指标，并将无总亏损时的无限profit factor规范为null及显式状态。
- 精确源码头Push/PR安全验收均通过，完整后端测试 **919项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建及72项wheel内容验证均通过。
- 这些仍是可选集成入口，尚不能证明全部上游runner/搜索分支都已迁移；外部liveness权威、独立实验库存完整性审计、签名密钥治理、多主机HA/fencing和跨SQLite库原子提交仍未关闭。


## 2026-12-24 全球研究队列默认强制实验登记

- 源码验收头：`5e36742086f5ded2f24a4cbb09d79165d64daf1c`。
- `ResearchExperimentQueue` 默认要求真实的 `ResearchExperimentRecorder` 实例，且在任务领取前校验；缺少或伪造结构兼容对象都会被拒绝，任务保持QUEUED，runner不会执行。
- 未登记运行只能通过显式设置 `require_experiment_recorder=False` 进入兼容模式；该模式仅供历史兼容/测试使用，不得用于需要完整多重检验库存的研究。
- Push/PR安全验收均通过，完整后端测试 **921项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建及72项wheel内容验证均通过。
- 此项关闭了内置研究队列的默认绕过口，但不能证明所有自定义runner或未来接入路径均已迁移。外部进程存活权威、独立实验完整性审计、签名密钥治理和跨SQLite库原子性仍未关闭。


## 2026-12-24 队列租约回收保留前次实验身份

- 源码验收头：`e15b42fb859857c0835224ec49142959686e1644`。
- `LEASE_RECLAIMED`追加事件现在记录由旧租约token确定性派生的前次研究实验ID，同时保留旧token摘要和fencing证据，不记录原始租约token。
- 外部进程存活/恢复权威可据此定位对应的持久化STARTED事件，确认旧实验仍运行或安全记为ABANDONED。
- 回归测试验证前次实验ID可解析到原始开始上下文，并继续验证旧worker fencing及实验族库存一致性。
- Push/PR安全验收均通过，完整后端测试 **921项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证均通过。
- 该事件仅提供审计关联，不自行判断进程是否存活，也不会自动放弃旧实验；仍需外部权威确认。


## 2026-12-24 研究队列终态时间戳修正

- 源码验收头：`b119a90f3153114eb7c57d5b672a2f5fc1984ac8`。
- `ResearchExperimentQueue.run_one`现在在runner执行结束后取得并验证带时区的完成时间，使用该时间更新任务`updated_at`和终态事件`created_at`，不再错误复用任务领取时刻。
- 完成时钟可注入，以支持确定性测试。
- Push/PR安全验收均通过，完整后端测试 **922项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建及72项wheel内容验证均通过。
- 此修正只改善队列终态审计时间线，不改变实验记录器自身的开始/结束时钟和租约所有权规则。


## 2026-12-24 持久化实验日志与家族签发一致性约束

- 源码验收头：`255d75dff1830796b26a5b4bff2686da232c64d5`。
- 实验STARTED日志增加SQLite触发器保护：实验身份与载荷不可修改、禁止删除、只能以STARTED插入，并且只允许STARTED单向转换为COMPLETED。
- 家族库存一致性检查要求每条算法实验都有匹配的COMPLETED开始日志，绑定候选/家族/实验ID、数据集/配置/代码摘要、执行者、上下文和完成时间；只有通过受控legacy导入路径写入的历史记录可以使用显式标记。直接写入但没有开始日志、日志未完成或字段不匹配都会阻断一致性检查。
- `attest_sealed_experiment_family`现在必须传入与同一库存注册表绑定的真实`ResearchExperimentRecorder`，签名前执行算法库/库存库一致性检查，并要求一致性数量等于封存库存数量。
- 新增测试覆盖日志不可变/单向完成、未完成日志阻断、legacy导入标记、未镜像算法实验阻断和签名前一致性检查。
- Push/PR安全验收均通过，完整后端测试 **926项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证均通过。
- 重要限制：两套SQLite数据库仍是独立存储，一致性检查是某一时点的比较，不是跨库原子冻结。封存/签发前仍须停止上游runner并取得独立库存屏障；签名本身不能独立证明上游实验完整性。
