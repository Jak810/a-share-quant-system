# 十二项平台能力统一验收报告

结论：**本报告只验收研究与模拟能力。系统不连接真实券商、不发送真实订单、不授予实盘权限。合成夹具和通过的 CI 不是真实数据验收，也不构成盈利或生产就绪证据。**

本轮在 PR #34 既有工作上继续交付，包括新闻消融的三项修复：两组对照各自克隆独立风险运行时；负向新闻只能减持 T+1 可卖多头；假阳性率按 `FP/(FP+TN)` 计算，并使用明确的 3 日与 5 日远期收益。没有削弱这些修复，也没有开放做空、期权或实盘。

状态只使用 **complete / approximation / incomplete / BLOCKED**。

## 本地验证

| 检查 | 结果 |
|---|---|
| `PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests` | 1294 tests, OK |
| `python -m compileall -q backend` | 通过 |
| `python -m pip check` | No broken requirements found |
| `pip-audit -r requirements-ci-py311.lock` | No known vulnerabilities found |

GitHub Actions 已在提交 `ac0b6afe6d259d28ffacc4bf123c4a96795212fe` 上通过。全量验收运行 `52811594031` 报告 1294 tests OK。静态审计运行 `52811594071` 成功。Cloudflare 手机后台校验运行 `52811594080` 成功。手机 PWA 构建运行 `52811594036` 成功，部署作业按拉取请求规则跳过。

## 1. 国内行情、历史数据、交易日历与质量监控

状态：**approximation**。官方交易所日历与持牌行情为 **BLOCKED**。

已完成：

- 既有 AkShare 日线适配器 `akshare_provider.AkShareDailyProvider` 保持不变，仍要求可信停牌/涨跌停解析器。
- 新增公开日历适配器 `AkShareCalendarProvider`（`tool_trade_date_hist_sina`）。该来源不是官方休市安排，标记为 approximation。
- 新增 ETF 日线适配器 `AkShareEtfDailyProvider` 和证券名称列表 `AkShareSecurityNameProvider`。名称列表不能单独构成主数据；交易所、板块、上市日和 ST 必须由解析器提供。
- `trading_calendar.py` 把显式开市日写入 `SQLiteMarketStore`，覆盖区间内每个自然日。空开市列表失败，不按工作日猜测。`official=True` 直接拒绝。
- `quality_monitor.py` 只在存储日历覆盖完整时把 `trading_calendar_verified` 设为真。缺日历时数据集不合格。
- 持牌供应商 `licensed_market_vendor.py` 对 Wind/Choice/iFinD 失败关闭。

证据测试：`backend/tests/test_domestic_market_data.py`，以及既有 `test_akshare_provider.py`、`test_market_store.py`、`test_data_quality.py`。

未完成：联网 SLA、官方日历、历史 ST/停牌权威库、持牌实时行情。自动化测试使用模拟 AkShare 响应。

## 2. 全市场筛选

状态：**approximation**。没有自动拉取全 A 股主数据，因此不能把一次调用写成已完成的全市场实盘扫描。

`scan_universe` 新增上市天数、允许板块和板块规则过滤，默认值保持原行为。`screen_full_market` 要求点时属性、开市日，以及 SSE/SZSE/BSE 与 ETF 覆盖；缺交易所或 ETF 结算周期时状态为 `BLOCKED_INCOMPLETE_UNIVERSE`。ST、停牌、流动性、上市状态继续沿用原筛选。`scan_opportunities` 现在可以把点时属性传入宇宙扫描。

证据：`test_domestic_market_data.py`、`test_universe.py`、`test_opportunity_scan.py`。

## 3. 基本面与资金流的点时数据

状态：**BLOCKED**（真实供应商数据）。点时引擎本身为 **complete**。

`fundamental_pit.py` 要求公告日不早于报告期末，可用时间不早于公告日。`fundamentals_as_of` / `capital_flow_as_of` 在可用时间之前不返回记录。AkShare 财务报表和资金流适配器在缺少方法或可用时间解析器时失败。持牌基本面供应商拒绝采集。

证据：`test_fundamentals_families_microstructure.py`。夹具分数只证明合同，不证明真实财务数据可用。价值/质量/成长/资金流子方法在没有点时数据时仍为 blocked_on_data。

## 4. 八个策略族独立核验

状态：按子方法区分。`family_verification.verify_eight_families` 逐族调用自己的生成器；微观结构族在缺少盘口合同时必须失败；任何静默 SMA 回退都会使核验失败。

| 策略族 | 状态 | 说明 |
|---|---|---|
| multi_factor | genuine（价格因子）/ BLOCKED（价值、质量、成长、资金流缺数据） | 缺合同即失败 |
| statistical_arbitrage | approximation | 不能做空贵的一腿 |
| machine_learning | genuine | 本地 numpy 实现 |
| trend_momentum | genuine | 默认多周期，不是静默 SMA |
| volatility | genuine（预测/择时/目标）/ BLOCKED（VRP） | 无期权与卖波工具 |
| portfolio_optimization | genuine；因子中性为 approximation | 执行仍只做多 |
| market_microstructure | BLOCKED | 缺 Level-2/逐笔/竞价证据时拒绝用收盘价冒充 |
| adaptive_reinforcement | genuine；表格 Q-learning 为 approximation | 不是生产强化学习 |

证据：`test_fundamentals_families_microstructure.py`、`test_strategy_families.py`、`test_algorithm_library.py`。

## 5. 市场微观结构

状态：**BLOCKED**（Level-2 与逐笔 feed）。研究算法在调用方提供合同时可运行，记为 complete 的合同实现。

`microstructure_research.py` 覆盖开盘/收盘竞价失衡、盘口失衡、订单流、流动性容量和成交量分布。竞价打印必须落在竞价时段。`Level2FeedAdapter` 拒绝取数。日线收盘价不能代替盘口。

证据：`test_fundamentals_families_microstructure.py`、`test_auction.py`、`test_orderflow.py`。

## 6. 全球新闻情报

状态：**approximation**。付费通讯社与交易所公告 feed 为 **BLOCKED**。

既有 `news_adapters.py` 与 `news_pipeline.py` 保留。路透/彭博/FT/CNBC 为 blocked_license；上交所/深交所/北交所公告为 blocked_on_data；白名单 RSS 只取元数据。不绕过付费墙。消融仍使用独立风险运行时、T+1 可卖减持、`FP/(FP+TN)` 和 1/3/5 日远期收益。真实世界增量价值仍为 blocked_on_data。

证据：`test_news_pipeline.py`、`test_decision_and_broker_sandbox.py`。

## 7. 可解释决策流水线

状态：**complete**（研究/模拟决策记录）。实盘授权为 **BLOCKED**。

`explainable_decision.decide` 记录市场、策略、新闻、组合和风险贡献、风险检查、原因和转录摘要。`live_permission` 恒为假。请求实盘直接拒绝。负向新闻只能在可卖数量大于 0 时形成研究性减持。

证据：`test_decision_and_broker_sandbox.py`。既有 `DecisionPipeline` 仍只产生 PAPER 候选或人工复核，不提交订单。

## 8. 券商沙盒

状态：**complete**（进程内模拟沙盒）。真实沙盒凭证为 **BLOCKED**。

`broker_sandbox.py` 定义适配器合同和 `SimulatedBrokerSandbox`：连接、重连、重复客户订单号、断线未知状态、迟到成交、重复迟到成交、部分成交、撤单、现金与持仓对账。`RealBrokerSandboxAdapter` 在构造时拒绝。真实凭证键继续被拒绝。

证据：`test_decision_and_broker_sandbox.py`、`test_simulated_broker.py`。

## 9. 生产风险治理

状态：**complete**（研究/模拟治理规则）。生产身份与实盘审批为 **BLOCKED**。

`risk_governance.py` 执行 2%/25%/50% 硬上限和策略限额。变更与异常恢复需要两名不同授权审批人，并复用 `verify_dual_approval`。同一审批人两次不能通过。任何实盘变更请求被拒绝。

证据：`test_governance_ops_security_mobile.py`、`test_accounting_event_contract.py`。

## 10. 生产运维与灾备

状态：**approximation**（单机调度、监控、告警、备份检查）。多主机高可用与跨区域灾备为 **BLOCKED**。

`ops_runtime.PersistentScheduler` 把任务写入 SQLite。到期任务可查询并标记完成。`monitor_and_alert` 在数据不可靠时写入 critical 告警。备份复用 `backup_database`。`assert_deployment_isolation` 拒绝 live 模式。

证据：`test_governance_ops_security_mobile.py`、`test_database_recovery.py`、`test_daily_update.py`。

## 11. 生产安全

状态：**approximation**。KMS/HSM 与外部身份提供商为 **BLOCKED**。

`security_controls.py` 提供本地身份目录、角色授权、KMS 接口和哈希链审计。篡改审计记录后 `verify()` 失败。`enable_live` 与真实下单被访问控制拒绝。依赖审计以 CI 锁文件为准。

证据：`test_governance_ops_security_mobile.py`。

## 12. 手机控制界面

状态：**approximation**。代码已扩展，生产部署与真实推送仍未验收。

`mobile/index.html` 在既有登录之上增加持仓、订单、告警、报告只读面板，并通过纯文本 DOM 渲染防止 XSS，面板加载失败不会导致登录退出。Worker 增加 `/api/positions`、`/api/orders`、`/api/alerts`、`/api/reports`，响应固定 `live_permission: false`。由于手机端登录使用共享密码（`MOBILE_PASSWORD`）而非独立用户身份，本版本临时关闭手机审批 UI 与 `/api/approvals` 接口（返回 403 `mobile_approvals_disabled`、`approvals_enabled: false`、`live_permission: false`），不将其宣称为真实双重审批。`MobileControlService.enable_live` 拒绝。手机端不能开启实盘。

证据：`test_governance_ops_security_mobile.py`。D1 迁移见 `cloudflare/worker/migrations/0004_mobile_control.sql`。未部署的 Worker 不能当作已上线后台。

## 剩余缺口

- 官方交易日历、持牌行情、权威历史 ST/停牌、真实全市场主数据自动更新。
- 持牌或已核验的点时财务报表与资金流。
- Level-2、逐笔成交和候选级竞价分配证据。
- 持牌历史新闻、交易所公告 feed、翻译后端。
- 真实券商沙盒凭证。
- 生产身份、KMS/HSM、WORM、多主机高可用和独立实盘验收。
- 融券与期权。

在这些外部条件满足前，平台保持研究与模拟状态。

## 最终提交与 CI

已核验提交：`ac0b6afe6d259d28ffacc4bf123c4a96795212fe`。

| 工作流 | 运行编号 | 结论 |
|---|---|---|
| Qiyun full acceptance | 52811594031 | success，1294 tests |
| Qiyun static code audit | 52811594071 | success |
| Cloudflare mobile backend validation | 52811594080 | success |
| Deploy free mobile PWA | 52811594036 | success；deploy 作业 skipped |

本节之后若只追加 CI 记录，以该记录提交自身的 CI 结果为最终交付头。通过 CI 仍不构成盈利或生产就绪证据。
