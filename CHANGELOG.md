# Changelog

## Unreleased - news ablation review fixes
- 新闻消融两组使用独立初始化的风险运行时，避免一组影响另一组。
- 负向新闻可以按 T+1 可卖数量减持基线策略已有多头，且不能开空。
- 假阳性率改为 FP/(FP+TN)；3 日与 5 日远期收益改为共用明确定义。

## Unreleased - global news intelligence and event-driven research
- 在既有新闻登记、规则分析和 RSS 元数据采集之上增加持牌感知适配器；路透/彭博/FT/CNBC 明确阻断。
- 新闻流水线保留原文、来源、发布时间、采集时间和修订时间；无翻译后端时标记 blocked_no_backend。
- 新闻信号接入自主研究说明、只做多回放和统一风险边界；情绪不是价格保证，合成评估已标明。
- 新增配对消融：同一策略在无新闻与叠加新闻下比较次日/3日/5日结果、风险调整收益、回撤、精确率和成本后表现；合成结果不得当作预测价值证据。

## Unreleased - global quant research platform expansion
- 在既有策略族与回测/风险路径上扩展八族算法库，子方法按 genuine / approximation / blocked / blocked_on_data 标注。
- 价值、质量、成长、资金流、Level-2、隐含波动率按输入合同实现；缺数据失败，不假装完成。
- 机器学习使用本地 numpy 实现，不把 xgboost/sklearn/torch 加入 CI 锁文件。
- 自主研究可生成假设、做 walk-forward 与过拟合拒绝，并按风险调整分数排名；永不授予实盘权限。
- ETF 结算周期必须显式给出；补充竞价时段、涨跌幅和流动性冲击检查。

## Unreleased - strategy family algorithm correction
- 每个策略族使用独立算法、参数和研究周期转换；未知策略族明确失败，禁止静默回退到 SMA(5,20)。
- 组合优化改为带约束最小方差，不再调用波动率风险溢价生成器。
- 统计套利改为 Engle-Granger 残差 z-score；市场中性区分 beta 中性对冲权重与只做多近似。
- 波动率风险溢价在缺少隐含波动率或卖波工具时阻断，不再把低实现波动选股写成完整实现。
- 新增 `backend/tests/test_strategy_families.py` 验证各算法定义性行为。

## Unreleased - institutional requirements 5-10
- 实现此前仅登记的策略族本地基线，并统一走 EventBacktester。
- 新增执行会计门面、扩展绩效排名、运行模式隔离、策略版本进化与暂停/回滚。
- 增加要求追溯矩阵和 1–10 验收报告。实盘授权仍不可绕过。

## Unreleased - institutional requirements 1-4
- 新增行情快照版本、质量评分和覆盖/冲突登记，复用既有摄入与质量模块。
- 新增可复现回测清单，并区分理论收益、模拟执行收益和可执行市场收益。
- 研究实验可自动运行；满足版本化客观标准的策略可自动进入 PAPER。实盘授权仍必须人工批准。
- 新增统一风险运行时，研究/回测/PAPER 共用版本化政策，禁止静默回退到代码默认参数。

## Unreleased - remaining roadmap delivery
- 修复阻断买入后卖出被丢弃的问题：涨停/停牌买入会重试，后续卖出在买入口成交前保持等待。
- 新增持久化退出意图账本：订单失败、涨跌停、部分成交或撤单不会取消平仓义务；仅授权策略/风控/操作员/平仓确认/书面系统规则可取消意图。
- EventBacktester / PlanBacktester 接入集合竞价逐单分配证据；默认日线开盘价模型仍标注为简化模拟。
- 新增候选级回测门禁、显式板块交易规则、研究转换/回测/排名/人工准入周期、PAPER风险政策、股份拆分过账和本地模拟券商。
- 研究候选永不自动获得交易权限。系统仍不连接真实券商。
- 本轮自动化测试使用合成夹具，不构成真实历史数据或真实券商验收。

## 1.55.2 - 2026-12-22
- 修复账户解锁审批的证据时效竞态：最终审批人在同一 `BEGIN IMMEDIATE` 写事务中重新检查四类报告的新鲜度、时间跨度和配置的数据源策略。
- 若报告在双人审批期间过期或不再符合来源策略，解锁申请原子标记为 REJECTED，写入不可变审计事件，账户保持锁定。
- 为对账引擎增加可注入时钟，便于确定性测试时间边界。
- 新增回归测试覆盖首位审批后报告过期、第二位审批不得解锁。
- 全量测试 537 项通过（Python 3.13，`-W error::ResourceWarning`）。
- 此修复加固账户级解锁流程，不等于完成 G-002 的 UNKNOWN 订单权威状态恢复，也不提供真实券商身份信任根。


## 1.55.1 - 2026-12-22
- 在 `AlgorithmResearchRegistry.record_implementation` 状态转换处增加来源许可白名单，防止绕过全球发现收件箱许可门禁。
- 未知、research-only、CC 类及专有许可不能直接进入实现状态。
- 审计事件记录许可ID及许可门禁结果。
- 新增两项回归测试；全量测试 536 项通过。
- 本次修复不提供许可法律意见，不验证来源声明真实性，也不开放自动执行或生产交易权限。

## V1.55.0（全球智能研究平台工程增量；非生产准入版本）

- 新增 `global_research.py`：全球算法分类、来源发现收件箱、许可门禁、数据集清单、持久化实验队列、幂等、SQLite事务认领、worker租约恢复、运行器来源回显和实验指标schema校验。禁止直接执行发现到的任意代码；必须注入部署方可信运行器。
- 新增 `public_research_sources.py`：Crossref、arXiv、GitHub公开元数据发现连接器；缺失许可信息一律UNKNOWN，不推断代码使用权。
- 新增 `rss_news_connector.py`：HTTPS域名白名单RSS/Atom元数据连接器，只获取标题/链接/发布时间/摘要哈希，不抓取全文。
- 新增 `news_intelligence.py`：透明中英关键词新闻/政策分类、方向/影响/来源可信度/不确定性/新颖度和证券别名映射；不冒充完整NLP/LLM。
- 新增 `research_panel.py`：来源、统计、A股微观结构、反方四角色审查；否决优先，通过后仍需人工审查，永不授予执行权限。
- 新增专项测试覆盖发现去重、许可阻断、点时数据集门禁、实验任务与租约恢复、运行器输出绑定、新闻分析和研究审查。
- G-010/G-011/G-012更新为新增本地基础能力，仍需真实全球连接器、授权数据、隔离算力、独立统计验证、生产级LLM治理和端到端验收。
- 本版本不连接券商，不获取生产交易权限，不代表全球数据覆盖或研究结果具有盈利能力。
## V1.52.0（工程整改增量；非生产准入版本）

- 将 `qiyun.execution_evidence` 接入 `UnifiedFillCoordinator.post_fill()`：成交写入强制要求独立成交报告验证器和签名报告，绑定账户/订单/证券/方向/数量/价格/费用/执行时间/来源序号/累计成交量；报告哈希、券商执行ID、来源序号、nonce与订单/预算/现金/持仓/快照证据在同一 SQLite 事务中提交。
- 新增不可变 `execution_report_evidence` 与 `execution_report_quarantine`：执行报告证据纳入账户审计；重复执行ID/nonce、乱序序号及撤单后迟到成交进入隔离并冻结账户，不静默丢弃。缺失报告或缺少独立验证器时 fail-closed。
- 新增成交报告原子入账、证据不可变、审计缺失锁定、迟到成交隔离等回归测试；当前全量测试490项通过，`-W error::ResourceWarning` 下无 ResourceWarning。G-024由 OPEN/BLOCKED 调整为 PARTIAL：本地 PAPER 账本集成已完成，生产券商来源验证器、真实成交对账与生产级分布式事务仍未完成。
- 新增 PAPER 专用 `PaperOrderAdmissionService`：HMAC 凭证哈希入库，绑定账户/订单/预算/政策/风险快照；订单、预算预留和授权在同一事务签发；支持幂等、单次消费、过期、风险管理授权撤销和环境隔离。底层纸面订单创建现默认拒绝绕过准入服务。G-023由 OPEN/BLOCKED 调整为 PARTIAL；DecisionPipeline 集成和外部密钥托管仍未完成。
- 生产 wheel 构建并隔离安装导入验证通过；wheel 54个归档条目，包含 `paper_order_admission.py`，不包含 `backend/tests`、`unsafe_builders`。G-021测试专用绕过入口隔离验收关闭。
- 修复普通A股T+1可卖数量计算：交易日早于买入日及买入当日均不可卖；买入日后按持仓数量与可卖数量取较小值。ETF等T+0品种必须使用独立规则。
- 修订GitHub导入工作流：不再硬编码V1.50归档名和固定PR分支，增加唯一归档检查、版本读取和运行ID分支；实际GitHub Actions尚未执行。
- V1.51归档基线曾有479项测试通过；成交报告与PAPER授权接入后的本次全量回归为490项通过（Python 3.13，`-W error::ResourceWarning`）。
- G-023 PAPER 专用授权参考实现已落地但决策链路/生产密钥仍未完成；G-024仅完成本地 PAPER 原子账本集成，生产来源验证和实盘对账未完成；本版本不具备实盘准入条件。

## V1.50

- 将 UNKNOWN 订单的账户级新增风险阻断放在 `RiskControlledOrderCoordinator.create_order()` 中：只要账户存在 UNKNOWN 订单，就拒绝新增订单。
- 不将 UNKNOWN 直接写入 `reconciliation_locks`，避免阻断后续经独立验证的真实成交回报入账；订单/预算仍保持 UNKNOWN 与剩余风险冻结。
- 新增测试验证 UNKNOWN 订单阻止新订单创建，同时不误用对账锁阻断成交恢复通道；另验证带有效成交快照的成交仍能如实入账并保持 UNKNOWN 状态。

## V1.49（历史实现，已由 V1.50 修正）

- 曾尝试在订单进入 `UNKNOWN` 时设置账户级 `reconciliation_locks`。
- 后续审查发现通用对账锁会连带阻断需要如实入账的权威成交回报；V1.50 改为在受控订单创建入口检查 UNKNOWN 订单，不再自动设置该通用锁。

## V1.48

- 关闭 `RiskBudgetLedger.release_committed()` 旧入口：调用方自报 `evidence_id` 不能作为已占用风险释放的独立持仓减仓/平仓证据。
- 新增负向测试，验证即使预留已转为 committed，调用旧释放入口也不会减少 reservation committed 或三级预算 committed。
- 后续必须由可信成交/持仓证据协调器，在会计、持仓、敞口和预算统一事务中释放风险；当前保持 fail-closed。

## V1.47

- 修复集成审查流程：当调用方传入非 `CentralRiskResult` 类型对象时，不再直接访问 `.exposure` 并抛出 AttributeError，而是将敞口证据判为缺失并 fail-closed。
- 新增错误类型中央风险结果回归测试，确认审查流程稳定返回 BLOCKED，不创建订单、不签发券商授权；本地全量测试465项通过。

## V1.46

- 关闭旧 `CentralRiskService.verify_result()` 对可由调用方自行构造的 `CentralRiskResult` / `ExposureSnapshot` 的信任：当前旧合同没有独立签名、时效证明或与预算预留事务绑定的证据，故一律 fail-closed。
- 新增伪造风险快照与 OPEN/UNKNOWN 预算状态负向测试，防止旧结果封装被当作可信风险授权。
- 这会阻断依赖旧 CentralRiskService 结果的集成决策路径，直到实现新的协调器签发、不可变、可独立验证的风险授权合同；这是有意的安全降级，不是功能已补齐。

## V1.45

- 将 HMACFixtureVerifier 与 HMACFixtureApprovalVerifier 从运行时 `qiyun.reconciliation` 移至测试专用支持层，避免测试密钥机制被误用为生产券商/审批身份信任根。
- 运行时继续只定义验证协议，由部署侧注入经独立管理的生产验证器；新增回归测试确认测试HMAC类不出现在运行时模块。
- V1.46 负向测试确认旧结果验证路径始终拒绝调用方构造的风险结果；完整测试报告见 `docs/V1_46_TEST_REPORT.md`。

## V1.44

- 将非受控预算预留和纸面订单构造器从 `backend/qiyun` 运行时模块移除，迁移到 `backend/tests/support/unsafe_builders.py` 测试专用层。
- 全部测试改用显式 test-support fixture；新增回归测试确保运行时类不暴露这些旁路方法。
- 此迁移关闭测试建数入口混入运行时 API 的问题；V1.45 增加生产 wheel 配置并验证测试支持代码不进入 wheel。
- 本地验证环境为 Python 3.13；不代表 GitHub Actions Python 3.11 云端运行已完成。

## V1.43 交付流程修订（不变更核心功能）

- 修复 GitHub ZIP 导入工作流与实际归档根目录不匹配的问题。
- 导入前校验归档结构与 CRC；导入后执行全量测试、ResourceWarning 严格检查、Python 编译和 JavaScript 语法检查。
- 导入通过后创建独立交付 Pull Request，不再由导入工作流直接推送默认分支。
- 常规 CI 覆盖 push / pull_request；静态审计报告作为 Actions artifact 提供。
- 增加 G-021：运行时模块仍包含测试专用的非受控预算预留/纸面订单构造方法，必须在任何生产执行适配器接入前迁移至测试专用支持层。
- 此修订未在用户 GitHub 仓库实际运行；不代表云端导入或 PR 已成功。

## V1.43

- 删除可被普通调用方直接调用的 `_reject_paper_order_uncontrolled_for_test()` 订单拒单与预算释放旁路；拒单旧入口保持 fail-closed。
- 回归测试验证调用方自报拒单编号不能改变订单终态、关闭预算预留或减少账户 reserved。
- 本版仍未实现生产级券商拒单证据认证和订单/预算/会计统一对账事务。

## V1.42

- 封闭旧版 `confirm_cancel()` 和 `reject_order()`：调用方自报 `confirmation_id` / `rejection_id` 不再构成权威终态证据，不能释放剩余风险预算；必须等待独立来源认证与统一对账事务。
- 对 `CANCELLED` 终态订单收到迟到成交回报时，写入 `LATE_FILL_AFTER_CANCEL_QUARANTINED` 追加式事件并冻结账户；在缺少券商执行时间、来源序号、累计成交量等权威证据时，不擅自入账，也不静默丢弃。
- 保留撤单待确认期间的部分成交处理：成交风险转为 committed，未成交部分保持预留，订单维持 `CANCEL_PENDING`。
- 新增迟到成交隔离测试；更新撤单确认测试以验证无权威证据时不释放预算。
- 限制：仍未实现生产级券商来源认证、订单/成交报告的统一原子恢复、乱序成交累计量协调；当前仍是SQLite单机纸面参考实现。

## V1.38

- 新增正式纸面订单入口的多进程分层预算竞争测试，覆盖账户总预算、股票分类预算、策略子预算。
- 新增相同订单并发幂等创建和账户风险锁跨进程阻断测试。
- 核对预算余额、订单/预留/nonce/事件唯一性及 SQLite 完整性。
- 结果与限制见 `docs/V1_38_MULTIPROCESS_RISK_BUDGET_COMPETITION.md` 和 `docs/V1_38_TEST_REPORT.md`。

## V1.37
- 新增三个独立进程同时调用 `UnifiedFillCoordinator.post_fill()` 的真实SQLite多进程竞争测试：同成交同payload幂等、同成交不同payload冲突、不同成交ID争用同一订单数量。
- 验证竞争后订单累计成交数量、会计持仓、统一成交记录及内部账本审计保持一致。
- 全量测试结果及边界见 `docs/V1_37_TEST_REPORT.md` 和 `docs/V1_37_MULTIPROCESS_FILL_CONCURRENCY.md`。
- 限制：尚未覆盖不同订单争用同一账户总预算的完整端到端并发，也不代表分布式/HA或真实券商生产准入。

## V1.35
- 成交阶段强制要求独立验证的成交后账户快照及完整组合风险证据；重新执行ETF底层穿透、行业/主题、相关性和流动性风险评估。
- 成交前风险持仓与会计批次核对，成交后持仓数量与账本+实际成交核对；覆盖部分成交、完全卖出和空组合。
- 在统一成交事务内复核快照哈希、组合风险摘要和中央风险重估；保存不可变成交组合风险证据。
- 成交后组合风险失败时拒绝纸面成交并锁定账户；风险锁阻止后续订单创建及成交入账，审计可识别风险证据缺失。
- 全量429项测试通过；ResourceWarning严格模式、compileall及ZIP完整性检查通过。
- 限制：仅纸面SQLite单机参考实现；生产身份认证、真实券商数据源、生产HA、双人解锁、完整VaR/ES和盘口冲击模型尚未完成。

## 0.16.0
- 新增有序行情供应商故障切换：主源获取超时/异常或空数据时才尝试备用源。
- 非空响应一旦进入数据合同、范围、来源或本地存储校验，任何错误均直接失败，不以备用源掩盖数据错误或本地冲突。
- 新增逐供应商尝试记录、最终数据来源及备用源使用标记；全部失败时不写入行情。
- 新增7项专项测试；全套157项自动化测试通过。
- 明确限制：未实现后台定时调度、真实供应商可用性监控或官方历史规则数据；本版不代表已成功联网下载真实行情。

## 0.15.0
- 新增行情覆盖审计：按调用方提供的可信交易日历核对证券×交易日预期记录，识别缺失、意外日期和重复记录。
- 新增双数据源对账：对齐证券、时间和复权口径，比较OHLC、成交量、成交额及停牌/涨跌停标记，容差显式配置。
- 新增研究准入闸门：覆盖不完整或双源存在差异时拒绝进入正式研究，不自动选择“看起来更好”的供应商。
- 新增10项专项测试；全套150项自动化测试通过。
- 明确限制：交易日历和第二数据源必须由调用方提供；本阶段没有联网抓取、没有证明供应商权威性，也没有将质量审计等同于官方数据认证。

## 0.14.0
- 新增按生效日期管理的SQLite历史规则库：证券状态、停牌状态、板块涨跌幅比例、新股无涨跌幅限制交易日数、历史行业分类。
- 规则记录强制来源、SHA-256批次标识、范围与有效起止日期；查询显式指定来源，未知日期不推断。
- 增加同来源规则有效期重叠保护、幂等写入、点时查询与连续覆盖检查。
- 新增10项专项测试；全套140项自动化测试通过。
- 明确限制：尚未导入官方历史规则数据，也未实现规则抓取、自动推导或生产级数据治理。

# 更新记录

## 0.9.0
- 新增日线事件驱动回测：收盘后信号仅允许在后续交易日开盘成交，防止同日开盘价前视偏差。
- 纳入显式停牌/涨跌停成交约束、现金与T+1纸面账本、佣金/税费及不利滑点基点。
- 新增净收益、已平仓胜率、Profit Factor、最大回撤、费用、滑点成本、拒绝原因与逐日权益曲线报告。
- 新增扩展训练窗口Walk-forward时间切分；仅生成时间窗，不自动训练或调参。
- 修复逐日权益曲线在多证券同日行情下重复采样的问题；重复订单ID、无行情证券和无后续交易日订单均明确拒绝并计数。
- 新增16项回测专项测试；全套97项自动化测试通过。
- 明确限制：不模拟部分成交、真实市场冲击、真实交易日历和动态涨跌幅规则；不接券商、不执行实盘订单。


## 0.2.0
- 新增旧版 `qyPlanV05` 核心策略算法的可审计 Python 迁移：ATR14、排除当日K线的20/60日结构、结构止损、三档目标与买点候选。
- 现价候选明确标记为观察项，禁止自动执行。
- 新增 OHLC 完整性、历史长度、止损距离上限测试。
- 新增旧版函数到新版模块的迁移矩阵及现金/敞口口径审计说明。
- 运行全套自动化测试：23项通过；原始 JavaScript `node --check` 通过。

## 0.1.0
- 初始模块化项目骨架、基础风控、A股交易时段、T+1、纸面订单和时间序列切分。

## 0.3.0
- 新增统一决策流水线，串联行情质量、市场状态、策略计划和账户风控。
- 新增基准指数 risk_on / neutral / risk_off 透明状态识别及波动率风险缩放。
- 明确拒绝当前未实现的 guarded_auto 自动执行阶段。
- 新增行情时区、过期/未来时间、延迟状态检查。
- 新增决策流水线专项测试。


## v0.4.0
- 新增无未来函数的确认分型识别，显式区分分型发生索引与确认索引。
- 新增逐笔成交订单流统计：主动买卖量、方向未知量、买卖失衡、大单成交量。
- 增加数据源一致性、时区、时间顺序、价格/成交量有效性校验。
- 明确普通逐笔成交数据不等同于Level-2盘口深度；未知方向不猜测。
- 新增8项测试；该版本模块仍处于研究层，未接入实盘决策。


## 0.5.0
- 新增市场宽度统计：上涨/下跌/平盘家数、涨跌停计数、成交额与成交额集中度；停牌样本排除。
- 新增行业相对强度排名，按行业成分股等权涨跌幅、上涨比例及成交额进行透明排序。
- 新增组合两两收益率相关性诊断，按共同日期对齐，不对缺失数据填零；样本不足或零方差不输出相关值。
- 新增6项测试；全套45项自动化测试通过。
- 明确以上功能是研究统计模块，尚未接入统一决策链，也不代表实时行情或资金净流入判断。

## 0.6.0
- 新增九类统一接口合同：MarketData、DataQuality、MarketState、Opportunity、ResearchReport、StrategyArtifact、DecisionPlan、RiskAuthorization、ExecutionReport。
- 合同校验带时区时间、来源/批次追溯、证据、失效条件、策略哈希、生产审批、授权期限及成交数量边界。
- 明确拒绝当前版本签发自动执行授权；执行报告只接受纸面、影子和人工确认模式。
- 新增《V1.0功能验收总表》，覆盖12个核心中心、六项新增工程能力、九类接口及全局验收门槛。
- 新增10项接口合同测试；全套自动化测试55项通过。

## 0.7.0
- 新增FIFO纸面交易账本：现金、买入费用成本化、卖出费用扣除、已实现/未实现盈亏、T+1可卖数量和重复成交防护。
- 新增策略评分卡与仅研究用途的权重调整建议；不自动修改生产策略。
- 新增8项账本与策略评分测试。


## 0.8.0
- 新增确定性分析员、反方审查员、风险审查员三角色研究审查；证据须包含来源、批次、带时区时间和理由。
- 新增候选排序器，对调用方传入的候选集合进行可追溯评分；风险否决优先级最高，所有结果 `executable=False`。
- 新增SQLite研究事件记忆，支持持久化、来源引用、严格JSON和事件ID幂等写入。
- 新增16项专项测试；全套81项自动化测试通过。
- 明确本版不是LLM多智能体，也未接入真实全A扫描数据或生产数据库服务。


## [0.10.0] - 2026-12-20
### Added
- 严格OHLCV CSV导入、来源与复权口径约束、SHA-256批次指纹。
- 行情时间、OHLC关系、停牌成交量、涨跌停显式标记和重复记录校验。
- 新增8项行情导入专项测试。
### Limitations
- 尚未连接真实行情供应商；本阶段只提供可审计的本地数据接入接口。


## [0.11.0] - 2026-12-20
### Added
- 新增证券主数据模型，显式记录交易所、板块、行业、上市/退市日期、ST/ETF与有效状态。
- 新增基于已导入行情批次的候选扫描、ST/ETF/停牌/历史长度/流动性/波动率过滤。
- 新增透明的动量、流动性、稳定性研究评分，逐项证据、批次哈希与排除原因统计。
- 新增10项扫描器专项测试；全套自动化测试115项通过。
### Limitations
- 未接入真实全A证券主数据或行情供应商；扫描器只处理调用方传入的数据。
- 评分仅为排序代理指标，未经过样本外校准，不构成买入信号。
- 尚无正式交易日历、历史ST状态、行业历史成分、动态涨跌幅规则和实时扫描服务。


## [0.12.0] - 2026-12-20
### Added
- MarketDataProvider协议、BarRequest请求合同和统一同步入口。
- SQLite历史行情研究库，来源/复权/批次追溯、重复写入幂等及冲突拒绝覆盖。
- 交易日历独立存储，未知日期保持未知，不推断交易日。
- 新增10项供应商适配与行情存储专项测试；全套测试125项通过。
### Limitations
- 尚未接入任何真实行情供应商或官方交易日历；本阶段提供的是适配边界与本地存储，不是自动行情服务。


## [0.13.0] - 2026-12-20
### Added
- 新增可选AkShare日线适配器，支持raw/qfq/hfq映射、成交量手转股、上海时区收盘时间和供应商日期/重复数据校验。
- 历史停牌/涨跌停状态必须由调用方注入可信解析器，缺失时拒绝同步，不根据固定比例猜测。
- 新增5项适配器测试；全套测试目标为130项。
### Limitations
- AkShare为可选外部依赖；本次不代表已成功联网取数，也未验证实时供应商可用性或数据授权。
- 尚无官方历史ST、停牌、涨跌停状态和交易日历完整数据源；不得将适配器输出直接作为实盘依据。

## 0.17.0
- 新增SQLite更新任务台账与按日/区间/复权口径幂等运行键，成功任务重复调用返回既有结果，运行中任务拒绝并发重复执行。
- 新增调用式每日更新编排：供应商故障切换、有限重试、尝试次数记录、来源追溯与更新后可信交易日历覆盖审计。
- 覆盖不完整、合同错误或来源不一致时任务失败关闭；不自动补造交易日、不把未知日历当周末规则。
- 新增9项专项测试；全套166项自动化测试通过。
- 本版不启动后台常驻进程；需由外部调度器调用。未证明真实供应商联网连续可用，也未提供推送告警服务。


## [0.18.0] - 2026-12-20
### Added
- 新增解释性机会扫描器，组合基础候选筛选、市场宽度和行业相对强度排名。
- 新增按有效证券主数据计算的市场快照覆盖率门槛；覆盖不足时阻止报告进入研究候选状态。
- 新增重复/未知/非上市证券和快照日期一致性校验，保留来源、批次哈希及逐项评分证据。
- 新增8项专项测试；全套174项自动化测试通过。
### Limitations
- 不代表已接入真实全A股行情或完成全市场扫描；输入证券主数据和行情快照由调用方提供。
- 综合分是透明启发式研究排序，不是预测收益、买入信号或执行授权。


## [0.19.0] - 2026-12-20
### Added
- 新增多维市场风险状态评估：基准趋势、市场上涨比例、跌停压力和20日波动率。
- 市场宽度样本量不足时拒绝将局部样本解释为全市场确认；缺少宽度时明确标注降级模式。
- 风险预算乘数有明确上限，极端波动或跌停压力触发暂停新增风险。
- 新增8项风险状态专项测试。
### Safety
- 风险评估只提供预算建议，不创建订单、不替代账户硬风控；阈值尚待样本外校准。


## [0.20.0] - 2026-12-20
### Added
- 新增按策略、市场状态、样本分区记录已实现净盈亏的SQLite证据库。
- 新增分组绩效统计：样本数、胜率、净盈亏、盈利因子和顺序回撤。
- 新增训练集/独立测试集双门槛权重建议；独立测试失败时禁止建议上调。
- 事件记录要求带时区时间与来源引用；相同事件幂等，冲突事件ID拒绝。
### Safety
- 仅生成研究建议，不修改生产权重、不连接券商、不产生订单。
- 该模块统计调用方提供的已实现结果；尚未自动从真实券商成交回报采集数据。

## [0.21.0] - 2026-12-20
### Added
- 新增 `walk_forward.py`：按时间顺序生成扩展窗口的训练/验证/测试折，支持分区间 embargo，拒绝无隔离或样本不足的窗口。
- 新增滚动收益评估：复利总收益、最大回撤、年化尺度Sharpe估计和正收益期比例。
- 新增换手率驱动的交易成本敏感性情景，逐折报告验证集与独立测试集结果。
- 新增过拟合差距（训练收益减测试收益）提示及研究状态，不将通过结果视为实盘授权。
- 新增9项专项测试；全套196项自动化测试通过。
### Safety / Limitations
- 输入必须是调用方已生成的时间序列收益与换手率；本模块不拟合模型、不生成策略信号、不自动选择参数。
- 成本以每期换手率乘基点估算，不能替代逐笔成交级佣金、印花税、冲击成本和涨跌停/停牌约束；正式结论仍应使用事件驱动回测复核。
- 多折测试不自动消除多重检验、幸存者偏差或数据挖掘偏差；结果只进入研究复核，不修改生产权重。


## [0.22.0] - 2026-12-20
### Added
- 新增 `portfolio_risk.py`：按账户总资产汇总持仓市值、总敞口、现金权重和个股集中度HHI。
- 按调用方提供的历史行业分类汇总行业敞口；行业未知时明确列出缺口，不自动猜测或回填。
- 接收已有收益相关性诊断结果，对当前同时持有的高正相关证券对给出集中风险提示。
- 账户资产/现金异常、持仓代码重复、持仓股数或现价缺失、总敞口超过配置上限时 fail-closed。
- 新增9项组合风控专项测试。
### Safety / Limitations
- 行业30%阈值仅为可配置诊断阈值，不是用户已确认的正式硬限制；超过时警告，不擅自阻断。
- 相关性依赖调用方提供的同频、同口径收益序列及已计算结果；不自动获取行情。
- 本模块只做组合风险诊断，不分配订单、不签发交易授权、不接券商。


## [0.23.0] - 2026-12-20
### Added
- 新增 `allocation.py`：按候选评分顺序生成研究用途的组合资金分配建议。
- 同时执行单股25%、总敞口50%、单笔止损风险2%、现金余额及100股整手约束；上限均可通过 `RiskConfig` 配置。
- 已持仓证券不建立第二个买点仓位；未知行业在启用行业上限时拒绝配置。
- 可选行业敞口上限；不擅自把行业30%设为用户已确认的硬限制。
- 高相关候选相对现有或本轮已分配持仓折半单笔风险预算；相关性输入异常时拒绝生成计划。
- 新增11项资金分配专项测试；完整测试集共216项。
### Safety / Limitations
- 输出为研究/模拟配置建议，不签发授权、不创建订单、不连接券商。
- 相关性折半是保守启发式，不是组合优化器；缺失相关性会明确提示，不推断为低相关。
- 未纳入实际交易费用、滑点、涨跌停可成交性和实时盘口；正式下单前仍需逐笔风控复核。


## [0.24.0] - 2026-12-20
### Added
- 新增 `pretrade_gate.py`：将行情、数据质量、市场状态、策略研究、样本外验证、组合风控、资金分配七类证据汇总为交易前审查包。
- 强制检查证据状态、SHA-256格式、时区、时间新鲜度及交易意图字段；缺失、未知、失败、过期或未来证据均 fail-closed。
- 生成确定性审查ID、检查明细、阻断原因和警告，便于审计追踪。
- 新增13项交易前安全闸门测试。
### Safety / Limitations
- `READY_FOR_HUMAN_REVIEW` 仅表示所需证据齐备，不等于交易许可；不会创建订单、签发券商授权或连接券商。
- 当前仍需上层调用方提供七类证据及其可信哈希；本模块不自动证明证据内容真实，也不替代真实交易规则、行情和账户核验。
- `MANUAL_LIVE` 也只生成人工复核资料；`GUARDED_AUTO` 明确阻断。

## [0.25.0] - 2026-12-20
### Added
- 新增 `integration.py`：串接机会扫描报告、市场风险状态、账户组合风险、资金分配、Walk-forward研究门槛和统一交易前审查。
- 仅接受明确提供的入场/止损参考；缺失不推断。市场数据观测时间单独传入并接受时效检查，不以任务运行时间冒充行情时间。
- 明确区分Walk-forward研究门槛与独立样本外审批；没有独立审批声明即阻断。
- 统一输出 `READY_FOR_HUMAN_REVIEW` 或 `BLOCKED`，并固定 `order_created=false`、`broker_authorized=false`。
- 新增12项端到端集成测试，覆盖完整研究路径、数据质量失败、过期行情、缺少独立审批、风险预算为零、覆盖率不足、账户异常和自动交易阻断。
### Safety / Limitations
- 集成器消费上游报告，不负责下载真实行情、生成策略信号、拟合策略或验证上游声明的真实性。
- 数据质量、策略研究和独立审批仍由调用方明确提供；上线前必须绑定可核验报告及审批记录。
- `READY_FOR_HUMAN_REVIEW` 仅表示输入证据通过当前代码检查，不是交易许可；不创建订单、不连接券商。

## V1.15 - Unified Risk Policy Runtime

- Inject a single versioned risk-policy snapshot into application decision, portfolio-risk, and allocation paths.
- Track policy identity and SHA-256 content digest in decision and pre-trade evidence.
- Require central policy snapshots for PAPER and MANUAL_LIVE application flows; MANUAL_LIVE additionally requires full approval and effectiveness.
- Keep GUARDED_AUTO disabled and preserve low-level research-only compatibility APIs.

## V1.16 — 中央风险预算账本参考实现

- 新增SQLite事务型账户/股票ETF分类/策略三级损失风险预算账本。
- 实现原子预留、幂等请求、部分成交转占用、确认撤单/拒单释放未成交余额、UNKNOWN冻结、经外部证据引用的已占用风险回收。
- 增加并发预算检查、账户隔离、政策版本快照字段和追加式事件记录。
- 明确市场价值敞口账与集中度风险账不属于本模块，不得与损失风险预算混算。
- 该账本尚未强制接入所有应用入口；SQLite实现不是多主机生产级高可用账本，不能据此开放实盘交易。

## V1.17 - ETF look-through and independent exposure ledgers

- Added dated/versioned ETF component snapshots with source, coverage, weight-closure and freshness validation.
- Added bottom-up market-value exposure aggregation; direct holdings and ETF look-through exposures to the same underlying security are combined.
- Added separate sector/theme concentration ledger with explicit unknown classifications.
- Added `CentralRiskService` facade to validate policy/stage/look-through data before reserving V1.16 loss-risk budget.
- Added tests for missing/stale/incomplete ETF data, invalid weights, overlap aggregation, classification gaps and budget reservation denial.
- This is not yet wired into every legacy decision/allocation/pre-trade entry point; production readiness remains blocked.

## V1.19 - Order lifecycle and budget atomicity
- Added a paper-only order lifecycle ledger bound to existing central budget reservations.
- Order creation, fills, reservation changes, and hierarchical budget movements share one SQLite transaction.
- Added idempotent client order IDs and fill IDs, partial/full fill handling, cancel confirmation, UNKNOWN freeze, and explicit reconciliation reference workflow.
- Added append-only order lifecycle events and adversarial lifecycle tests.
- No broker connectivity, live order submission, or production HA claim.

## V1.20 - 独立对账与账户异常锁定

- 新增证据绑定的独立对账报告导入与不可变原始报告存储。
- 增加订单、成交、持仓、现金报告接口；订单/成交与本地生命周期账本核对，预算账本做层级数值不变量检查。
- 增加确定性 HMAC fixture verifier、重复报告幂等、同序号冲突与序号倒退拒绝。
- 缺失报告、来源认证失败或账本差异触发账户 fail-closed 锁定。
- 明确持仓/现金比较依赖纸面快照；尚未形成生产级五方全量账本对账，也没有券商连接或自动解锁。
- 修复中央风险服务 SQLite 连接显式关闭；全量 ResourceWarning 严格模式检查未发现告警。

## V1.21 - Persistent paper accounting ledger
- Added a durable SQLite paper accounting ledger for cash, FIFO lots, fills, realized P&L and append-only accounting events.
- Added atomic fill posting, exact Decimal string persistence, fill idempotency/conflict rejection, and A-share T+1 sellability checks.
- Added dedicated accounting-ledger tests and documented production limitations; no broker integration or live order submission.

## V1.22 - Unified paper fill transaction

- Added a single SQLite transaction coordinator spanning central risk budget, order lifecycle, cash and position accounting.
- Added immutable unified fill commit records and exactly-once idempotency checks.
- Added rollback and restart-recovery tests. Paper-only; no broker connectivity or live order submission.

## V1.23 - Unified transaction write boundary

- Closed the independent `commit_fill`, `record_fill`, and `apply_fill` legacy write APIs with fail-closed `PermissionError` responses.
- Kept `UnifiedFillCoordinator.post_fill` as the supported paper-fill write path across budget, order, cash, and positions.
- Added regression tests proving legacy calls have no ledger side effects and the coordinator remains functional.
- Documented remaining SQLite/process-boundary, lifecycle, risk-recalculation, and reconciliation limitations.

## V1.24 - Internal multi-ledger audit and fail-closed account lock
- Added per-account cross-ledger invariants across orders, fills, budget reservations/hierarchies, accounting fills, cash and lots.
- Any missing ledger or invariant mismatch records an audit run and locks the account.
- Unified fill posting now refuses accounts locked by reconciliation/internal audit.
- Added positive and negative audit tests; no broker connectivity or live order submission.

## V1.25 - Order lifecycle transaction boundary hardening
- Added atomic paper-order rejection across order state, reservation status, all three hierarchical reserved balances, and append-only order/budget events.
- Added budget-event recording for cancel confirmation and UNKNOWN reservation freeze.
- Blocked standalone terminal budget release; terminal release must pass through the lifecycle transaction.
- Disabled UNKNOWN cancellation recovery based solely on a caller-supplied confirmation identifier; UNKNOWN remains frozen until an evidence-verifying reconciliation coordinator exists.
- Added regression coverage for atomic rejection and fail-closed UNKNOWN recovery.
- No broker connectivity, live order submission, production identity verification, or automated account unlock.

## V1.26 - Evidence-bound reconciliation and dual-control unlock
- Added unlock requests bound to the latest successful reconciliation report-hash set; PASS never unlocks automatically.
- Added signature-verifier injection and two-distinct-approver workflow; duplicate approvers cannot count twice.
- Final approval rechecks latest reconciliation status, current report hashes and account lock under one SQLite write transaction before unlocking.
- Added immutable approval and reconciliation audit-event records, plus regression tests for missing verifier, duplicate approver and stale evidence.
- HMAC approval verifier is test-only; no production identity provider, broker trust root, live trading or broker connectivity is included.

## V1.27 - Central risk revaluation reference engine
- Added a Decimal-based fail-closed central revaluation service bound to risk policy ID/version/content hash.
- Recomputes portfolio stop-risk for BUY and SELL; SELL is limited by explicitly supplied sellable quantity and does not automatically release budget.
- Includes execution fee/slippage costs, account-equity-based per-trade cap, deterministic digest, and strict invalid-number/stop validation.
- Added seven focused tests.
- Important: this is not yet wired into `UnifiedFillCoordinator.post_fill`; caller-supplied fill risk remains an open write-boundary gap. Position/quote authenticity, ETF look-through, industry/theme/correlation and tail-risk integration remain incomplete. Paper/reference only; no broker connectivity or live trading.

## V1.28
- 将中央风险重估服务接入统一成交写入入口；未配置服务、缺少输入、订单字段不匹配、风险申报与重算不一致、政策版本不匹配均拒绝成交写入。
- 将风险重估摘要和政策标识绑定到成交幂等载荷与结果。
- 修复内部账本审计使用 SQLite `SUM(TEXT)` 可能发生浮点精度转换的问题，改用 Decimal 精确求和。
- 新增强制重估拒绝路径测试；详见 `docs/V1_28_FILL_RISK_REVALUATION_ENFORCEMENT.md`。
- 该版本仍是纸面参考实现；行情/账户快照未认证，且预留/订单创建阶段尚未强制重估，不构成实盘准入。

## V1.29 - Snapshot-verified atomic risk reservation and paper-order creation
- Added `RiskControlledOrderCoordinator` as a fail-closed path requiring an injected portfolio snapshot verifier; absence or failed verification blocks order creation.
- Bound account/source/time/nonce/equity/positions to a canonical SHA-256 snapshot digest; enforced snapshot freshness and per-account nonce replay protection.
- Recomputed risk centrally and atomically wrote account/asset/strategy reservations, reservation record, paper order, append-only events and immutable evidence in one SQLite transaction.
- Bound order idempotency digest to snapshot digest, revaluation digest, policy identity/version/hash and order terms; budget failure leaves no order or reservation.
- Added tests for missing/invalid verifier, stale/tampered snapshot, nonce replay, atomic rollback, idempotency and policy binding.
- The verifier is an integration contract; the included test verifier is not production authentication. Quote/account data sources, ETF look-through and full portfolio risk controls remain incomplete. SQLite remains a single-host paper reference. Legacy low-level reserve/order APIs remain present and must be closed at the application boundary before production use. No broker connectivity or live order submission.


## V1.30 - Legacy order-entry closure and snapshot lifecycle hardening
- Closed public `RiskBudgetLedger.reserve()`; direct low-level budget reservation now raises `PermissionError` and points to `RiskControlledOrderCoordinator.create_order()`.
- Closed public `OrderLifecycleLedger.create_paper_order()`; standalone order creation can no longer bypass snapshot verification and central revaluation.
- Closed the legacy `CentralRiskService.assess_and_reserve()` facade because it accepted caller-declared risk amounts and bypassed the trusted snapshot/revaluation flow. `DecisionPipeline` therefore fails closed when supplied only this legacy result path.
- Kept low-level uncontrolled fixture helpers private for existing ledger/state-machine unit tests only; they are not application entry points and must never be exposed by a production service/API.
- Revalidated snapshot source attestation and freshness after acquiring the SQLite write lock; snapshots expiring while waiting for the transaction are rejected before any reservation/order writes.
- Rejected non-finite snapshot timestamps and non-finite system-clock readings.
- Added tests for closed public bypasses and in-transaction expiry. Full suite: 393 passed with ResourceWarning promoted to errors; compile and archive checks recorded in `docs/V1_30_TEST_REPORT.md`.
- Paper/reference only. The test verifier is not production authentication; SQLite is single-host only; no broker connectivity, live order submission, or GitHub push.

## V1.31 - Fill-stage snapshot attestation and replay protection
- `UnifiedFillCoordinator.post_fill()` now requires a distinct fill-stage account snapshot and injected verifier; missing verifier/snapshot fails closed.
- Validates snapshot account/source/nonce, finite timestamp, canonical content hash and freshness; repeats freshness and source verification inside the SQLite write transaction.
- Requires central risk inputs (positions and equity) to exactly match the attested snapshot and snapshot account to match the order account.
- Adds immutable snapshot evidence and per-account nonce replay protection in the same transaction as fill, budget, order, accounting and unified-commit writes.
- Binds snapshot digest/nonce to the fill idempotency payload.
- Full strict suite: 397 passed; compileall passed. Test verifier is not production authentication; snapshot timing semantics, independent broker reconciliation, ETF/industry/theme/correlation/liquidity risks and production HA remain open. No broker connectivity, live order submission or GitHub push.

## V1.32 - Independent account evidence chain and report consistency
- Added configurable per-report authoritative source policy for ORDERS/FILLS/POSITIONS/CASH.
- Added report freshness and cross-report timestamp-skew checks, plus strict semantic validation for orders, fills, positions and cash values.
- Bound dual-control unlock approvals to complete signed evidence envelopes (source, account, report type, as-of, sequence, payload digest and signature), not payload hashes alone.
- Added regression tests for stale evidence, time skew, invalid numeric payloads, source-policy mismatch and envelope-bound approval digests.
- Full strict suite: 402 passed; reconciliation suite: 20 passed; compileall passed. HMAC remains test-only; source policy configuration is not itself authentication. No broker connectivity, live order submission or GitHub push.

## V1.33 - Unified bottom-up portfolio risk assessment
- Added a fail-closed unified portfolio risk report combining ETF look-through, underlying security aggregation, sector/theme concentration, high-correlation connected clusters and liquidity exit-day estimates.
- Required a complete, fresh pairwise correlation matrix for all current underlying holdings when more than one underlying security is present; stale, insufficient, duplicate, extra or missing pair evidence blocks the report.
- Required fresh liquidity observations for every underlying security and blocked when estimated liquidation days exceed the configured threshold.
- Fixed a classification-integrity gap: conflicting sector/theme metadata for the same underlying security across direct holdings and ETF components now blocks the exposure snapshot.
- Added deterministic evidence digest binding limits, ETF exposure digest, correlation observations and liquidity evidence.
- Added focused tests for look-through aggregation, concentration breaches, correlation clusters, missing/stale data, liquidity and classification conflicts.
- This assessment module is not yet mandatory in order reservation/fill transaction paths; PASS is not a trade authorization. Paper/reference only; no broker connectivity, live orders or GitHub push.

## V1.34 - Unified portfolio risk enforced at order reservation
- Bound ETF look-through, security classification, liquidity and correlation evidence into the canonical signed portfolio snapshot.
- Required current holdings to reconcile exactly to attested position quantities and marks.
- Evaluated projected post-order holdings: BUY adds proposed market value; SELL reduces only attested holdings. Projected ETF, sector/theme, correlation-cluster and liquidity checks now gate reservation/order creation.
- Added an explicit valid zero-invested exposure state for a fully exited portfolio.
- Rehashed the full snapshot and reran portfolio and central stop-risk calculations after acquiring the SQLite write lock; evidence mutation or calculation drift aborts before writes.
- Persisted the projected portfolio-risk evidence digest in the immutable order evidence record and request idempotency digest.
- Added tests for missing evidence, holding reconciliation, concentration breaches, projected BUY breaches, full exit and in-transaction evidence mutation.
- Paper/reference only. Production source authentication, policy approval integration, broker data, HA/DR, full covariance/tail-risk and realistic market-impact modelling remain unimplemented. No broker connectivity, live orders or GitHub push.

## V1.36 — SQLite 完整性、备份恢复与故障验证

- 新增 SQLite integrity_check / foreign_key_check。
- 新增 SQLite Online Backup API 在线一致性备份、验证后原子发布。
- 新增默认拒绝覆盖的恢复流程；显式离线覆盖需调用方授权。
- 新增 8 线程并发写、事务提交前进程崩溃回滚、损坏数据库拒绝、备份/恢复和覆盖保护测试。
- 明确单机 SQLite 参考实现不等于 HA、异地灾备或生产级恢复能力。

## V1.39.1 — Final delivery governance baseline
- Added the frozen final-delivery master plan covering all previously approved scope, the global algorithm research platform, and the global news/policy/event engine.
- Added a traceable gap register with explicit OPEN/PARTIAL/EXTERNAL/BLOCKED statuses and closure criteria.
- No broker connectivity, live trading, or production credentials were added.

## V1.40 — Algorithm research governance foundation
- Added a SQLite-backed research-only candidate registry with immutable experiment, validation, approval, and lifecycle event records.
- Enforced dataset cutoff timestamps, content hashes, bias-control checklist completeness, and independent human approval (discoverer/validator cannot self-approve).
- Research release candidates remain explicitly non-executable; no production deployment or broker permission is created.
- Added six automated tests. This is governance infrastructure, not the complete global research platform.


## V1.41 — Global news and policy evidence foundation
- Added source registry with explicit trust tier and license-policy metadata.
- Added immutable article metadata ingestion, content-hash story clustering across reposts, publication/retrieval timestamp checks, evidence-linked event records, and point-in-time event queries.
- Raw article text is not stored; no crawler, paid feed, NLP classifier, truth verifier, or trading signal is implemented.
- Added eight automated tests.

## 1.53.0

- 新增本地资源成本预算治理：按账户/资源类别/UTC月份硬限额，任务前预留、任务后按实际费用结算、取消释放、幂等及不可变审计。
- 新增多进程并发预算竞争测试；更新最终交付缺口登记册，G-019调整为PARTIAL，等待供应商计量与告警接入。
- 将DecisionPipeline的PAPER候选接入独立PAPER准入服务：候选不自动创建订单，显式准入时必须提交可信组合快照并再次通过中央风险/预算校验。


## 1.54.0

- 新增独立权威订单终态报告接入合同：必须注入外部来源验证器，校验账户/订单/证券/方向/数量/累计成交量/来源/序号/时间/nonce，并拒绝无签名、过期、乱序及冲突报告。
- 对权威CANCELLED/REJECTED报告，在单机SQLite `BEGIN IMMEDIATE`事务内原子写入不可变报告证据、更新订单终态、释放未成交预算并记录追加式审计事件。
- 若券商报告累计成交量高于本地已入账数量，不释放预算、不伪造取消成功，锁定账户并要求先经统一成交报告协调器入账。
- 报告序号按来源/账户全局单调递增；重复序号、nonce重放、内容冲突触发账户锁定。
- 新增5项专项测试。该实现仅为单机PAPER参考适配；真实券商来源信任根、UNKNOWN全账户对账恢复、跨进程/多节点生产事务和真实账户验收仍未关闭。

## 1.55.3

- 修复对账PASS门禁：四类外部报告齐全不再足以判定账户对账通过；必须同时提供独立本地持仓与现金账本快照，并且包含positions/cash字段且逐项一致。
- 缺失本地快照、缺字段或快照类型无效均失败关闭并锁定账户，避免在没有本地现金/持仓账本比对时错误解锁。
- 新增回归测试，确保完整券商报告但缺少本地快照时不能获得PASS。
- 该参考实现仍不具备真实券商信任根或生产级持仓现金账本；不得据此宣称UNKNOWN恢复已完成。
