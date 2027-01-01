

## 2026-12-30 全球量化研究平台扩展

在 PR #34 既有闭环上扩展八族算法库、自主研究、A 股规则和验收报告 `docs/GLOBAL_QUANT_PLATFORM_ACCEPTANCE.md`。缺基本面、资金流、Level-2、隐含波动率的子方法标记为 blocked_on_data。不连接真实券商。

## 2026-12-30 策略族算法复核修正

独立审查指出部分策略族只是简化代理或别名。现已改为分策略族算法，研究周期不再把未知策略族静默映射到 trend/SMA。统计套利与市场中性因不能融券，只标记为 long-only approximation。波动率风险溢价保持 blocked，不再用最低实现波动选股代替。定义性行为测试见 `backend/tests/test_strategy_families.py`。

## 2026-12-30 机构级要求 5–10 增量

补齐执行会计门面、扩展绩效、运行隔离、策略族本地实现、自主进化暂停/回滚，以及 `docs/REQUIREMENTS_TRACEABILITY_MATRIX.md` 与 `docs/ACCEPTANCE_REQUIREMENTS_1_10.md`。

仍不具备实盘或生产发布条件。真实券商、授权行情、生产监控/KMS 和独立验收仍为外部阻断项。

## 2026-12-30 机构级要求 1–4 增量

在 PR #34 既有闭环上新增行情快照版本库、可复现分层回测清单、自主研究失败记忆、版本化 PAPER 自动准入，以及研究/回测/PAPER 共用的统一风险入口。

准入规则变更：满足 `config/paper_admission.json` 的策略可自动进入 PAPER；实盘权限仍不可绕过。

仍缺：授权行情与实时源、官方日历/规则/主数据、未实现策略族的本地研究实现、真实可执行市场成交层、实盘人工授权与生产信任根。

## 2026-12-30 剩余路线图交付状态

本轮在研究/模拟边界内补齐了可本地实现的闭环，**不具备实盘准入条件**。

已完成（代码+测试，合成数据）：
- 卖出丢失修复与持久化退出意图/重试/撤单分离/重启恢复。
- 集合竞价逐单证据接入两个回测器；缺证据 fail-closed。
- 候选级数据质量、前视和幸存者偏差门禁；显式板块交易单位。
- 研究转换、自动回测、多重检验排名和强制人工准入；无交易权限。
- PAPER 风险参数固化；股份拆分/送转原子过账与审计重放。
- 本地模拟行情、模拟券商、回报、对账和故障注入。

仍未完成 / 外部依赖：
- 真实券商沙盒、生产密钥、授权行情与竞价逐单数据。
- 官方历史规则库、全市场真实点时主数据、真实历史数据验收。
- 生产身份/KMS/HSM、WORM、跨主机 HA/fencing、境内部署与独立全系统验收。
- 隔离成交恢复导入器继续禁用。

合成夹具结果不得写成真实数据验收。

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


## 2026-12-24 行情数据链路与日更恢复整改

- 源码验收头：`69b0c37bfa4122084d7d8a43034d7e01b3d168d0`。
- 收紧OHLCV、DataBatch和BarRequest契约：规范化证券/来源标识、带时区时间、有限且非bool数值、严格bool停牌/涨跌停标志、SHA-256/行数校验、排序规范化和重复键拒绝。
- 行情同步在写入前拒绝重复记录和请求证券覆盖不完整；SQLite读取时校验停牌/涨跌停字段只能为0/1；交易日历写入和查询校验来源、日期和SHA-256。
- Failover仅适用于明确分类的传输失败或空响应；数据契约/质量错误直接失败，不允许备用源掩盖。AkShare请求错误包装并脱敏，异常消息不再写入日更历史。
- 日更幂等键绑定交易日、完整证券范围、日期范围、复权口径、预期交易日、供应商优先级、目标行情库和run label；日更报告持久化供应商批次SHA-256。
- 增加日更任务陈旧恢复：只有外部进程存活权威返回字面值`False`才允许标记失败；已恢复的终态不能被迟到worker覆盖。
- Push/PR安全验收均通过，完整后端测试 **946项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证均通过。
- 生产边界：当前为受控/模拟供应商测试，尚未证明真实AkShare连通性、认证行情快照完整性、独立交易日历或生产数据SLA；也未完成券商沙盒和境内生产部署。请求证券必须正确限定，停牌/未上市证券可能需要独立覆盖策略。


## 2026-12-24 日更数据签名溯源桥接

- 源码验收头：`3c53829e9260fce9e7b1611d7778633b3acd50be`。
- 增加版本化OHLCV规范描述和SHA-256；该schema摘要同时进入日更幂等键和签名快照清单。
- 日更报告持久化供应商批次SHA-256、最新实际行情时间`available_through`和任务完成/检索时间。
- 新增`sign_daily_update_snapshot`：仅允许签发覆盖完整、状态成功且与持久化`UpdateRunStore`记录完全一致的报告。签名绑定供应商ID、内部快照/运行ID、批次摘要、schema摘要、数据可用时间、检索时间和外部治理的签名密钥ID。
- 调用方伪造或修改报告无法通过持久化记录比对；未来可用时间会被SignedDatasetManifest校验拒绝。
- Push/PR安全验收均通过，完整后端测试 **949项通过**；Push/PR归档验证均通过。依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证均通过。
- 边界：签名只认证记录的摄取声明，不证明供应商数据真实性、上游完整性、交易日历正确性或签名密钥治理；签名器/验证器和可信供应商白名单仍是外部控制。



## 2026-12-24 研究队列强制登记与数据来源证明验收

- 精确源码头：`47303db34e0aebaa2bf1ad166d5a3ce8cfca48de`。
- 全球研究队列默认要求`ResearchExperimentRecorder`；缺少记录器时在领取任务前拒绝执行，任务保留`QUEUED`状态。非登记模式仅允许显式迁移/隔离测试使用。
- 日更数据集签名必须核对持久化`UpdateRunStore`中的完整原始报告，要求覆盖完整、状态成功、供应商、批次SHA-256和检索/可用时间齐全；伪造或脱离持久化记录的报告不能签发数据集清单。
- 回测摘要指标增加业务范围检查；无效指标会先形成持久化`FAILED`实验记录，再抛出校验错误。
- Push/PR安全验收和归档验证均通过；完整后端测试**950项通过**；依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证通过。
- 仍未关闭：所有外部runner/搜索路径尚未证明全面迁移；上游实验族完整性独立审计、生产签名密钥与供应商治理、跨数据库恢复原子协调、多主机HA/fencing、真实境内行情和交易日历认证、券商沙盒联调及生产部署仍未完成。PR #2继续保持Draft/Open，实盘交易与对账恢复导入器保持关闭。



## 2026-12-24 实验族签名Runner静默屏障验收

- 精确源码头：`b151273e80633038cd690e71ff0ad3929fc3297a`。
- 新增独立签名的`RunnerQuiescenceAttestation`，绑定实验族、封存库存摘要/数量、注册Runner库存摘要、屏障ID及活动运行数；必须为零活动运行。
- 生成实验族签名前，必须使用独立验证器校验Runner屏障与封存库存完全匹配；实验族签名进一步绑定Runner屏障摘要。
- Runner屏障有效期最长15分钟；过期、尚未生效、库存不匹配、活动任务非零或签名无效均拒绝。
- Push/PR安全验收与归档验证均通过；后端测试**952项通过**；依赖一致性、pip-audit、compileall、生产wheel构建和72项wheel内容验证通过。
- 剩余边界：屏障只能证明受信Runner控制器对其注册Runner库存的声明，不能独立证明所有外部/自定义Runner和搜索路径都已登记、所有实验都已上报。独立上游完整性审计、Runner控制器和签名密钥治理、跨数据库原子恢复、多主机HA/fencing、真实境内行情/交易日历和券商沙盒仍未关闭。

## 2026-12-24 研究队列租约接管安全门禁

- 源码提交：`2eb31ee9cfc9d189db7d3761e96a926ff4e04ef4`；测试修正提交：`10a89dd0dc7b2bd42ecd92c0931457768ce7631f`。
- 过期`RUNNING`租约不得仅凭超时接管；必须由注入的独立Worker状态验证器针对原Worker ID与原lease token验证，且仅字面值`False`允许接管。缺失、未知或异常均fail-closed。
- `previous_attempt_fenced`更名为`previous_attempt_commit_fenced`，只表示旧队列提交被隔离，不表示进程已被杀死。
- 测试覆盖无权威验证器、未知状态、明确停止和旧Worker仍运行等路径。
- 精确头`10a89dd0dc7b2bd42ecd92c0931457768ce7631f`：Push/PR安全验收均通过，后端**954项测试通过**；Push/PR归档验证均通过；依赖一致性、pip-audit、compileall、生产wheel构建及72项wheel内容验证通过。
- 未关闭：生产环境可信Worker存活/租约fencing权威、多主机HA、跨进程终止与故障转移验证。不得宣称exactly-once或生产级多主机恢复；PR #2仍Draft/Open，实盘交易和对账恢复导入器保持关闭。


## 2026-12-24 — Final queue test correction and exact-head revalidation

Latest tested branch head: `10a89dd0dc7b2bd42ecd92c0931457768ce7631f`.

- Corrected two legacy queue tests to configure explicit untracked compatibility mode on the queue instance, rather than passing a constructor option to `run_one`. Runtime default remains recorder-required and fail-closed.
- Exact-head push and PR security/acceptance both passed **954 backend tests**; push and PR archive validation both passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.
- Runner quiescence proof and family attestation changes remain included: independent signed zero-active-run barrier, exact sealed inventory binding, 15-minute maximum validity, and barrier digest bound into the family signature.

This is a test-fixture correction plus exact-head revalidation; it does not relax the queue's default recorder requirement or any production safety boundary.

## 2026-12-24 统一账本数据库身份加固

- 源码提交`3ba8d98d8e5efd056c6e59d4cf0f37ecb6ca6233`：统一成交协调器拒绝`:memory:`等每连接独立内存数据库，并将持久化SQLite文件路径规范化后再构造预算、订单和会计账本，确保各子账本使用同一数据库文件。
- 测试提交`3eef74acf16ff9982305a0274ed2ed8d114ed463`：新增内存数据库拒绝和四个账本数据库路径完全一致的测试。
- 精确验收头`679a4b937579a324642436c989d28d5fb60a61d2`：Push/PR安全验收均通过，后端**956项测试通过**；Push/PR归档验证均通过。
- 该修复只加固PAPER统一成交交易的共享数据库边界；没有启用隔离成交补账、没有创建或消费恢复nonce/receipt、没有解除隔离或对账锁。
- 仍未关闭：跨账本补账恢复协调器、生产级事务/HA/fencing、独立全账户审查、生产券商信任根与境内真实行情/交易联调。实盘和补账导入器继续关闭。


## 2026-12-24 — Unified ledger database identity hardening

Exact tested source head: `74ff1ba40477e83f2b14bc7ec143b85483f952f9`.

- `UnifiedFillCoordinator` now accepts only `str`/`Path` persistent database paths, rejects `:memory:` and SQLite URI aliases (including shared-cache memory URIs), rejects malformed path strings, and canonicalizes the path to one resolved absolute filesystem location.
- The same canonical database path is passed to the risk-budget, order-lifecycle and accounting ledgers, preventing accidental per-connection in-memory databases from splitting what is intended to be a single SQLite transaction.
- Tests cover memory/URI rejection, invalid path input types and canonical shared-path identity across all sub-ledgers.
- Exact-head push and PR security/acceptance passed **957 backend tests**; push and PR archive validation passed. Dependency consistency, pip-audit (no known vulnerabilities), compileall, production wheel build and 72-entry wheel verification passed.

This hardens the single-file atomic PAPER posting foundation. It does not implement or enable the quarantined-fill recovery importer; the recovery commit protocol remains non-executable, and no nonce is consumed, no reservation is released and no account is unlocked.


## 2026-12-24 研究时点、签名时效与持久化队列边界加固

- 精确源码验收头：`9c1d533fee8d0704d761c80147ad651d5d26e148`。
- 研究候选证据增加严格类型与不可变容器校验：因子值/权重拒绝布尔值和非有限数；候选评估时点、因子观测时点及审查时点执行前视偏差检查；无效因子有效期和评分阈值fail-closed。
- 实验族签名证明有效期限制为最多15分钟；验证时要求审查时间具有真实UTC offset，拒绝无效时区对象。
- 全球研究队列拒绝`:memory:`及SQLite URI等非持久化别名，并规范化数据库绝对路径，确保队列状态落在明确的持久化文件中。
- 精确头Push/PR安全验收均通过，完整后端测试**973项通过**；Push/PR归档验证均通过。compileall通过，pip-audit未发现已知漏洞，生产wheel构建成功，72项wheel内容检查通过。
- 此次仅强化研究治理、证据和持久化队列边界；不代表所有外部Runner已迁移，不证明上游实验族完整性已独立认证，也不关闭跨数据库恢复原子协调、多主机HA/fencing、真实境内行情与券商沙盒等生产缺口。PR #2仍保持Draft/Open，实盘交易与对账恢复导入器继续关闭。

## 2026-12-24 单笔已实现盈亏与统一成交回执绑定

- 源码提交：`5b1c6661ba7235d14f28026b913a24b9dd0fb3dc`；回归测试提交：`a0dfd4daca2c4a4e419303db8309dda7c6e66854`；测试夹具修正提交：`151f14d22b2b5ea2038da22a7d4a9c478553df11`。
- 内部账本审计新增逐笔 `realized_pnl` 与不可变统一成交回执直接比对，防止同时篡改会计成交明细及账户累计盈亏后仅靠汇总求和蒙混通过。
- 精确头 `151f14d22b2b5ea2038da22a7d4a9c478553df11`：完整后端 **980项测试通过**；Push/PR安全验收和归档验证四项工作流全部成功；依赖审计未发现已知漏洞，编译、生产wheel构建和72项wheel内容检查通过。
- 仍未关闭：这不是独立券商对账或生产认证；恢复协调器仍未实现，恢复导入器保持禁用，隔离成交不补记、恢复nonce不消费、UNKNOWN预留不释放、账户不解锁；多主机HA/fencing、生产身份/KMS、真实境内行情与券商沙盒联调仍待完成。

## 2026-12-24 现金与FIFO净持仓对不可变成交回执重建

- 源码提交：`110831368894ca8a80ab9762e9689c7da34ecee4`；测试夹具修正：`1864dc1c91f79517a4aa396ece165683911200df`。
- 内部审计从账户初始现金和不可变统一成交回执重建现金余额；按关联订单方向/证券和回执数量重建净持仓，并与FIFO批次汇总比较。异常触发MISMATCH及账户锁定。
- 新增现金篡改与持仓批次数量篡改测试；全卖回归改为完整的统一买入/次日卖出路径。
- 精确头`1864dc1c91f79517a4aa396ece165683911200df`：后端**982项测试通过**；Push/PR安全验收及归档验证四项工作流全部成功；依赖审计无已知漏洞，编译、生产wheel构建及72项内容检查通过。
- 未关闭：不是券商独立现金/持仓对账；企业行动、外部资金划转、生产开仓持仓导入仍需受治理的来源事件；多主机HA/fencing、生产KMS/HSM、境内行情及券商沙盒仍未完成。实盘与隔离成交恢复导入器保持关闭。

## 2026-12-24 开户初始现金、现金余额与FIFO成本来源闭环

- 源码提交：`110831368894ca8a80ab9762e9689c7da34ecee4`、`707cfe559f0e1cb71fc7e596896c084824a8cd47`、`59b3c3e4fff026f5d859e5430130619b3ce53ad2`。
- 初始现金必须匹配不可变`ACCOUNT_OPENED`事件；现金余额与净持仓从不可变统一成交回执重建；每个存续FIFO批次须绑定真实买入回执，校验批次ID、证券、买入日、单位成本和数量上限。
- 回归覆盖现金、初始现金、FIFO数量及单位成本篡改；完整买入/次日卖出路径通过。
- 精确头`59b3c3e4fff026f5d859e5430130619b3ce53ad2`：后端**984项测试通过**；Push/PR安全验收和归档验证四项工作流全部成功；pip-audit无已知漏洞，编译、生产wheel及72项内容验证通过。
- 仍未关闭：独立券商对账、企业行动与外部资金划转来源事件、生产开仓持仓导入治理、KMS/HSM、跨主机HA/fencing、境内行情与券商沙盒联调。实盘与隔离成交恢复导入器继续关闭。

## 2026-12-24 不可变会计成交事件与统一回执绑定

- 源码提交：`7f49dff87cc1a13b282e1c62dd1f5e26f8f29959`；字段边界修正：`3bf9321bbae9f70e2025d727eac501cf3a81a321`、`b5ed7333ac2d7867d93a690b9e37b658a5310e61`。
- 每笔统一成交回执必须恰好对应一条不可变会计入账事件；校验唯一性、事件身份和回执中的成交/金额/风险字段，缺失、重复或不一致即锁定。
- 精确头`b5ed7333ac2d7867d93a690b9e37b658a5310e61`：后端**985项测试通过**；Push/PR安全验收与归档验证四项工作流全部成功；依赖审计无已知漏洞，编译、生产wheel及72项内容验证通过。
- 未关闭：内部SQLite事件不可变性不等于WORM或外部独立信任；独立券商对账、生产密钥治理、跨主机HA/fencing、真实境内行情与券商沙盒仍未完成。实盘与恢复导入器继续关闭。

## 2026-12-24 不可变会计事件现金流水连续性核验

- 源码与回归测试提交：4d1dafc9c9c5de1a785b2e11db8cc961983b37b0。
- 内部审计按事件顺序核验现金流水：开户初始现金、每笔买卖现金变化及相邻事件的前后余额必须连续一致；发现断链或金额计算不一致即MISMATCH并锁定账户。
- 新增绕过append-only触发器后篡改事件现金起始值的回归测试；精确头完整后端986项测试通过，Push/PR安全验收和归档验证四项工作流成功，pip-audit无已知漏洞，编译、生产wheel及72项内容检查通过。
- 仍为单机PAPER内部一致性，不等于券商独立对账、WORM或生产认证；实盘和隔离成交恢复导入器继续关闭。

## 2026-12-24 策略适应历史证据追加式保护与输入校验

- 源码与测试提交：f440234fbaaeab70c18f33da9ec3d7a5fe693ba7。
- 策略观察证据新增禁止UPDATE/DELETE触发器；拒绝bool伪装PnL数值、无效时间/分区；权重提案严格校验有限数值、正整数样本阈值和策略标识。
- 精确头后端989项测试通过；Push/PR安全验收、Push/PR归档验证均成功；pip-audit无已知漏洞，编译、生产wheel及72项内容检查通过。
- 该SQLite追加式约束不等于外部WORM；策略适应仍只生成研究建议，不自动改变实盘权重或取得交易权限。


## 2026-12-24 — Research runner and accounting-scope audit

**Verified repository entrypoints**
- Governed queued execution: `ResearchExperimentQueue.run_one`; recorder required by default before queue claim.
- Durable execution wrapper: `ResearchExperimentRecorder.run_experiment`.
- Governed backtest wrapper: `ResearchExperimentRecorder.run_backtest`.
- Low-level engine: `EventBacktester.run`; not self-governing and must not be treated as a complete family-inventory entrypoint.
- Compatibility escape hatch: `require_experiment_recorder=False` remains in the public queue constructor and is used by compatibility tests. We have not proven that no deployment/custom caller can select it. Full runner migration and family completeness therefore remain open.

**Accounting gaps confirmed**
- Current ledger records account opening and unified fills; no governed APIs were found in the audited module inventory for deposits/withdrawals or corporate actions (dividends, splits, rights issues, mergers, delistings).
- Adding those events safely requires one coherent event schema and atomic writer, stable source/idempotency identity, provenance and approval policy, cash/position/cost-basis replay, and corresponding `audit_account` reconstruction and tamper tests. Do not seed balances or mutate accounting tables directly.
- External cash movement, corporate-action processing and production opening-position import remain blocked pending that design and independent source evidence.

**Scope limitation:** this is a targeted repository/module audit, not proof that all third-party or deployment-specific runner callsites have been enumerated. No code or tests changed in this audit note. The recovery commit coordinator remains non-executable; no quarantined fill is imported, no recovery nonce is consumed, no UNKNOWN reservation is released, and no account is unlocked.


## 2026-12-24 PAPER资金与公司行动计算精度边界

- 精确源码头：`776c84af30f0318b2d42ea2210bb1ec9f716378c`；Push/PR安全验收与Push/PR归档验证四项CI全部成功。
- 后端完整测试1,006项通过；依赖一致性、Python编译、生产wheel构建通过；pip-audit未发现已知漏洞；生产wheel 73项内容验证通过。
- 纯计算层已使用显式高精度Decimal上下文，限制输入有效位数/指数和数量范围，避免默认精度静默舍入；新增4项回归测试。
- 未关闭：资金划转和公司行动仍无正式不可变事件写入器；尚无双人身份提供方、外部来源签名/allowlist治理、同一事务内现金/持仓/FIFO原子更新及统一重放审计。不得以纯计算结果直接修改账本或手工种子余额。
- 生产身份/KMS/HSM、外部WORM、多主机HA/fencing、独立券商对账、境内正式行情与券商沙盒联调仍未完成。实盘交易及隔离成交恢复导入器继续关闭。


## 2026-12-24 账务事件封套与双人审批契约

- 新增 `qiyun.accounting_event_contract`，以规范来源命名空间+来源事件ID构建幂等身份，绑定原始来源载荷SHA-256及完整事件摘要；事件条款递归冻结。
- 来源签名校验必须配置独立验证器和可信密钥allowlist，且验证器literal True；双人审批要求两名不同审批人且均不同于发起人，绑定相同请求摘要、有效时间窗和不同nonce。
- 精确源码头 `82c0d1fbe27bb64d997b7951cdf25de37fa8406c`：后端1,016项测试通过；四项Push/PR安全验收与归档验证均成功；依赖一致性、编译、生产wheel构建通过；pip-audit无已知漏洞；74项wheel内容验证通过。
- 未关闭：纯契约模块不等于生产身份认证、持久化nonce防重放、来源密钥治理、真实上游来源验证或账务写入权限；没有资金/持仓数据库写入、原子事务和重放审计。所有真实入账仍禁止绕过未来统一协调器。


## 2026-12-24 账务事件金额与数量语义约束

- 现金入金/出金条款与cash_delta精确绑定principal及fee；现金划转不得携带证券/持仓数量变更。
- 分红事件绑定合资格数量、每股金额、总额、预扣和净额，并要求算术一致；允许净额为零，不推断税收政策。
- 拆股/合股/送股要求证券和整数比例；权利发行、并购转换、退市结算等未定义语义的事件类型fail-closed拒绝。
- 精确源码头 `56926b37233021cdbfb75d4fad8b3d64642e8db5`：后端1,020项测试通过；四项Push/PR安全验收及归档验证成功；依赖一致性、编译、生产wheel构建通过；pip-audit无已知漏洞；74项wheel内容验证通过。
- 未关闭：没有可用现金/预留现金校验、数据库入账、双人审批nonce持久化、身份认证、来源密钥治理、持仓/FIFO原子调整或账务重放审计。


## 2026-12-24 — Atomic PAPER cash events

- Implemented a shared-database atomic writer for cash deposits, withdrawals and cash dividends.
- Durable append-only journals now retain event receipts, raw signed source evidence, two approver signatures/timestamps and consumed nonces.
- Exact idempotent retries return the original receipt; source payload conflicts, duplicate/stale source sequences, invalid approvals, reused nonces, locked accounts and cash overdrafts fail closed.
- Internal audit replays cash-changing events and unified fills in event order, checks the account cash aggregate, and cross-checks source/approval evidence.
- Exact tested source head `3b50f1b369ec1e866ecef97e5525ded24304b2dd`: 1,029 backend tests passed; push security/acceptance and archive validation succeeded; dependency, security, compile, wheel and 74-entry checks passed.
- Still open: production identity/key governance, externally trusted provider onboarding, independent dividend entitlement/record-date evidence, share corporate-action FIFO lot transformation and replay, cash reservation/withdrawal policy integration, WORM, multi-host recovery coordination, broker sandbox and domestic market-data credentials.
