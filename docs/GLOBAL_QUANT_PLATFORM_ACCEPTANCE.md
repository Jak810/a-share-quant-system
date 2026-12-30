# 全球量化研究与 A 股智能策略平台验收报告

结论：**本报告只验收研究与模拟能力。系统不连接真实券商、不发送真实订单、不授予实盘权限。合成夹具结果不是真实数据验收，也不构成盈利或生产就绪证据。**

优先级执行顺序：先保持 PR #34 既有闭环，再扩展八族算法库、自主研究、A 股规则、统计验证、PAPER 准入与监控，最后更新安全与验收文档。没有重建回测器、账本或风险引擎。

## 1. 架构与集成

| 能力 | 复用模块 | 本轮扩展 |
|---|---|---|
| 八族算法库 | `strategy_families.py` 信号入口、`EventBacktester` | `algorithm_library.py` 子方法、输入合同、能力标签 |
| 自主研究 | `autonomous_research.py`、`research_cycle.py`、失败记忆 | 假设生成、参数变体、walk-forward、过拟合拒绝、风险调整排名 |
| 质量与偏差 | `data_quality.py`、`backtest_gates.py`、`walk_forward.py`、`multiple_testing.py` | 研究引擎调用可信度门禁；合成数据保持 exploratory |
| A 股规则 | `market_rules.py`、`auction.py`、`ledger.py` T+1 | ETF 结算必须显式给出；开收盘竞价时段；涨跌幅与冲击/流动性上限 |
| 排名 | `performance_analytics.py` | 在 Sharpe/回撤/成本之外惩罚换手和波动，奖励流动性 |
| 生命周期 | `strategy_evolution.py`、`paper_admission.py` | 晋升 PAPER / 退役；劣化暂停或回滚 |
| 风险 | `unified_risk_runtime.py` 硬上限 2%/25%/50% | 自主研究记录必须经过统一风险运行时，不得绕过 |

研究转换继续按策略族写入参数。未知策略族明确失败，禁止静默回退到 SMA(5,20)。

依赖选择：CI 锁文件已包含 numpy/pandas。未引入 xgboost、scikit-learn、torch。机器学习子方法是本地 numpy 实现：二阶梯度提升（XGBoost 风格）、自助随机森林、单隐层 MLP、滚动 ridge。缺少这些本地实现时不会静默改用其他策略族。

## 2. 八族状态（按子方法）

状态只使用 **genuine / approximation / blocked / blocked_on_data / incomplete**。

### 2.1 多因子

| 子方法 | 状态 | 说明 |
|---|---|---|
| momentum | genuine | 价格动量 |
| reversal | genuine | 短期反转 |
| value | blocked_on_data | 算法按 `FundamentalSnapshot.earnings_yield/book_to_price` 实现，缺基本面即失败 |
| quality | blocked_on_data | 需要 ROE 与杠杆 |
| growth | blocked_on_data | 需要盈利或收入增长 |
| liquidity | blocked_on_data | `HistoricalBar` 无成交量，需 `VolumeBar` |
| capital_flow | blocked_on_data | 需要净流入合同 |

价格三因子合成仍可在无基本面时运行；一旦权重引用价值/质量/成长/流动性/资金流而合同缺失，立即失败。

### 2.2 统计套利

| 子方法 | 状态 | 说明 |
|---|---|---|
| cointegration | genuine | Engle-Granger + Dickey-Fuller |
| spread_zscore | genuine | 残差 z-score 开平仓 |
| mean_reversion | genuine | 单证券滚动 z-score，复用既有信号 |
| pairs_trading | approximation | 完整配对需要做空贵的一腿；纸面账本只做多便宜腿 |

### 2.3 机器学习

| 子方法 | 状态 | 说明 |
|---|---|---|
| xgboost | genuine | 本地二阶梯度提升，不是 xgboost 软件包 |
| random_forest | genuine | 本地自助树森林 |
| neural_network | genuine | 本地 numpy MLP，不是深度生产栈 |
| time_series_forecast | genuine | 滚动 ridge，未来价格不影响当前预测 |

### 2.4 趋势与动量

| 子方法 | 状态 | 说明 |
|---|---|---|
| trend_following | genuine | SMA 状态 |
| breakout | genuine | 收盘突破 |
| cross_sectional_momentum | genuine | 截面收益排名 |
| multi_timeframe | genuine | 快慢动量必须同向 |

### 2.5 波动率

| 子方法 | 状态 | 说明 |
|---|---|---|
| forecasting | genuine | EWMA 实现波动预测 |
| timing | genuine | 预测波动超阈值则降暴露 |
| targeting | genuine | 按目标波动缩放暴露 |
| risk_premium | blocked | VRP=隐含波动−实现波动；收割需要卖波/期权工具 |

低实现波动选股不是 VRP。

### 2.6 组合优化

| 子方法 | 状态 | 说明 |
|---|---|---|
| mean_variance | genuine | 长约束均值方差，权重和为 1 |
| risk_parity | genuine | 风险贡献趋于相等，低波资产权重更高 |
| risk_budgeting | genuine | 风险贡献贴近给定预算 |
| factor_neutrality | approximation | 可对给定因子暴露做中性化；执行层仍不能做空 |
| minimum_variance | genuine | 既有最小方差路径保留 |

### 2.7 市场微观结构

| 子方法 | 状态 | 说明 |
|---|---|---|
| order_books | blocked_on_data | 算法按 Level-2 档位合同实现，仓库无盘口源 |
| order_flow | blocked_on_data | 复用 `orderflow.analyze_trade_flow`，需带方向逐笔 |
| liquidity | blocked_on_data | 需要成交额 |
| volume_distribution | blocked_on_data | 需要成交量序列 |
| opening_auctions | blocked_on_data | 候选级成交需要逐单竞价分配证据 |

日线收盘价不得冒充微观结构信号。`generate_family_orders("market_microstructure")` 失败关闭。

### 2.8 自适应与强化学习

| 子方法 | 状态 | 说明 |
|---|---|---|
| regime_detection | genuine | 波动与收益状态机 |
| dynamic_allocation | genuine | 正动量 + 逆波动 |
| strategy_selection | genuine | 按状态在合格族中选得分最高者 |
| reinforcement_learning | approximation | 离散状态表格 Q-learning，不是生产级 RL |

## 3. 独立行为测试

测试文件：`backend/tests/test_algorithm_library.py`、`backend/tests/test_strategy_families.py`。

覆盖：基本面合同缺失失败；价值/质量/成长在夹具上选出高分证券；流动性与资金流合同；XGBoost 风格/森林/MLP/ridge 预测可复现；截面动量与多周期分歧；EWMA 与波动目标；均值方差/风险平价/风险预算/因子中性；盘口与订单流夹具；状态选择与 Q 表；自主研究无实盘权限；ETF 结算显式化；BSE 30% 涨跌幅；竞价时段；换手惩罚排名；生命周期不得授予实盘。

## 4. 自主研究能力

`generate_hypotheses` 按族生成默认假设和 lookback 变体。`run_autonomous_research` 在实验预算内回测、做 walk-forward、用样本内外均值差检测过拟合、按风险调整分数排名并拒绝弱势候选。常规研究无需逐项人工审批。合成夹具不得自动进入 PAPER。`live_permission` 恒为 False。

## 5. 数据质量与偏差控制

候选级回测仍走 `evaluate_backtest_credibility`：缺质量证据、非点时公司行为、缺宇宙时点、未包含退市证券、竞价模式缺证据时不得评为 CANDIDATE。信号时间不得晚于最后一根 K 线。自主研究在缺少这些证据时只记录 exploratory 阻断，不把合成结果写成真实样本外认证。

## 6. 回测与统计验证

回测继续使用 `EventBacktester`：下一交易日执行、T+1、停牌、涨跌停、费用、滑点、退出意图。研究评估读取权益曲线、费用和滑点。Walk-forward 使用既有 `make_windows` 隔离区。多重检验与 PBO 仍由 `multiple_testing.py` 和 PAPER 标准约束。本轮自动化结果来自合成夹具，已在测试与本文标明。

## 7. 排名与 PAPER 标准

排名分数使用风险调整收益、回撤、波动、换手、成本、流动性和样本外标记，不按总收益单独排序。PAPER 自动准入仍只读取 `config/paper_admission.json`：FDR、PBO、回撤、观察数、OOS Sharpe、点时与幸存者偏差控制。未满足则拒绝。实盘授权、实盘资金和实盘风险预算提升必须人工批准。

## 8. 风险与授权边界

- 统一风险运行时继续执行 2% 单笔、25% 单票、50% 总暴露硬上限，状态乘数只能收紧。
- AI 生成策略必须经过同一风险入口，不能自带交易权限。
- `StrategyEvolutionRegistry.grant_live` 与 `PaperAdmissionRegistry.grant_live_permission` 继续拒绝。
- PAPER 模式拒绝实盘凭证和实盘 endpoint。

## 9. 测试与 CI

本地门禁（提交前）：

- `PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests`
- `python -m compileall -q backend`
- `python -m pip check`
- `pip-audit --local`（CI 锁文件环境）

当前已验证提交 `0aff960441eafaf18c3c06c1ba3f94b38f9facb2` 的结果：

- 全量测试 1271 项通过（本地与 GitHub Actions 日志均为 `Ran 1271 tests ... OK`）
- Full acceptance run `52806840386`：success
- Static audit run `52806840544`：success
- 实现修复提交 `a888f7cddbf065016e69f59dff2cc24c95d11628` 的 CI 为 full acceptance `52803958872` 与 audit `52803959038`，结论均为 success

任何 CI 失败都不得视为验收通过。

## 10. 全球新闻情报与事件驱动研究

本节把新闻模块接到既有登记库、规则分析、自主研究、排名、生命周期和统一风险路径。新闻不得直接授权交易，系统保持 A 股只做多。

### 10.1 适配器与实际可用性

| 适配器 | 可用性 | 说明 |
|---|---|---|
| reuters | blocked_license | 付费通讯社，拒绝采集 |
| bloomberg | blocked_license | 付费终端，拒绝采集 |
| financial_times | blocked_license | 付费墙，拒绝采集 |
| cnbc | blocked_license | 未获再分发许可 |
| official_government | available_metadata_only | 仅在配置白名单公开 feed 后采集元数据 |
| sse_announcements / szse_announcements / bse_announcements | blocked_on_data | 交易所公告 feed 未配置，禁止爬取回退 |
| allowlisted_rss | available_metadata_only | 复用 `RSSNewsConnector`，不下载正文 |

### 10.2 采集、翻译、去重、时间戳与归档

流水线复用 `GlobalNewsEventRegistry`：同一内容哈希聚类为同一 story，避免重复事件膨胀。保留原文标题、来源、发布时间、采集时间和可选修订时间。发布时间不得晚于采集时间。翻译走可插拔接口；无许可后端时 `translation_status=blocked_no_backend`，不伪造译文。

### 10.3 事件分类、情绪与来源可信度

复用 `analyze_news`：事件类型、方向、影响强度、置信度、不确定性、证据词。传闻提高不确定性，未证实来源压低置信度。登记库限制事件置信度不得超过来源可信上限。确认事实与未证实报道分开；情绪不是价格预测保证。

### 10.4 A 股 / ETF / 行业 / 供应链映射

别名命中为直接暴露；行业同伴和 ETF 成分为间接暴露。供应链映射需要持牌参考数据，缺失时失败并标记 blocked_on_data。冲突角色会被标出。负向新闻只能研究性减持已有多头，不能开空。

### 10.5 点时回放与前视控制

事件 `available_at` 取证据采集时间的最大值。`events_as_of` / `replay_news_research` 在决策时点之前不可见未采集事件。分析时间早于采集时间会被登记库拒绝。

### 10.6 次日与 3–5 日预测评估

远期收益统一定义见 `forward_close_return`：起点为决策或成交时点当日或之后第一根K线收盘价，终点为同一证券其后第 N 个交易日收盘价，收益为 `close[t+N] / close[t] - 1`。N=1 为下一交易日，N=3 与 N=5 为明确的 3 日和 5 日窗口。`evaluate_news_predictions` 与消融报告共用该定义，不再使用约 4 日窗口。测试使用合成夹具，报告字段 `synthetic_fixture=True`，不得写成真实新闻或真实行情验证。

### 10.6.1 配对消融：无新闻基线 vs 同一策略叠加新闻

`run_news_ablation` 对同一基线策略做配对比较：

1. 基线：八族中的指定策略，默认 `trend_momentum`，不使用新闻。
2. 处理组：同一策略订单加上只做多新闻叠加。

两组使用同一数据、宇宙、费用、滑点、`EventBacktester` 执行模型和相同风险配置。若提供风险运行时，两组各自 `clone()` 出独立实例，初始状态相同，一组的状态变化不影响另一组。负向新闻可以减持基线策略已建立的多头，但只能卖出 T+1 可卖数量，不能开空。假阳性率按 `FP/(FP+TN)` 计算；没有负类观察时记为不可用。比较字段包括：下一交易日准确率与收益、3 日与 5 日远期收益、Sharpe、回撤、波动、买入精确率、假阳性率、交易次数，以及费用和滑点后的净结果。

日收益差使用配对符号检验，并对检验族做 Bonferroni 校正。单条路径上的其他指标差异不构成独立样本，对应 p 值记为 1。合成夹具下 `predictive_value_claimed=False`，`significant_after_correction=False`。缺少持牌历史新闻时，`real_world_validation=blocked_on_data`。

本仓库当前没有持牌历史新闻库，因此**没有**可报告的真实世界增量价值结果。合成对照只证明工程路径可运行。

### 10.7 测试、许可与不可用依赖

测试文件：`backend/tests/test_news_pipeline.py`，并保留既有 `test_news_intelligence.py`、`test_news_event_registry.py`。覆盖付费源失败、缺失 feed、时间戳泄漏、翻译阻断、供应链合同、只做多回放、合成评估标签、统一风险与生命周期不得授予实盘。

不可用依赖：路透/彭博/FT/CNBC 许可、交易所公告 feed、供应链参考库、许可翻译后端、真实历史新闻库。

## 11. 剩余缺口

- 授权历史/实时行情、官方日历、点时主数据、基本面、资金流、Level-2 与隐含波动率。
- 路透/彭博/FT/CNBC 许可、交易所公告 feed、供应链参考库、许可翻译后端和真实历史新闻库。
- 真实券商沙盒与生产凭证。
- 生产身份、KMS/HSM、WORM、跨主机高可用。
- 融券做空与期权/卖波工具。
- 独立全系统真实数据验收。

在上述外部条件满足前，平台保持研究/模拟审查状态。真实世界新闻增量验证仍为 blocked_on_data。合成消融结果不得写成预测价值、盈利或生产就绪证据。

十二项平台能力的统一验收见 `docs/TWELVE_AREA_PLATFORM_ACCEPTANCE.md`。新闻消融的独立风险运行时、T+1 可卖减持和 `FP/(FP+TN)` 口径保持不变。
