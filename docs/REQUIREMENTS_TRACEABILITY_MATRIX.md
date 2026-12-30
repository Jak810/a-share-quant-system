# 要求追溯矩阵

本矩阵覆盖机构级要求 1–10，以及此前 Phase 1–6 与退出意图 8 项验收。状态只按当前仓库代码和自动化测试标注。合成夹具不是真实数据或真实券商验收。

| ID | 要求 | 实现 | 测试证据 | 状态 |
|---|---|---|---|---|
| P1 | 核心闭环、丢失卖出、竞价接入 | `backtest.py`, `plan_backtest.py`, `auction_backtest.py`, `sizing.py` | `test_backtest.py`, `test_auction_backtest.py`, `test_exit_intent.py` | 本地完成 |
| E1 | 持久化退出意图 | `exit_intent.py` | `test_exit_intent.py` | 本地完成 |
| E2 | 自动重试 | `exit_intent.py`, `backtest.py` | `test_exit_intent.py` | 本地完成 |
| E3 | 订单撤销≠意图撤销 | `exit_intent.py` | `test_exit_intent.py`, `test_requirements_5_10.py` | 本地完成 |
| E4 | 部分成交与防超卖 | `exit_intent.py`, `backtest.py` | `test_exit_intent.py` | 本地完成 |
| E5 | 重启恢复与对账 | `exit_intent.py`, `database_recovery.py` | `test_exit_intent.py` | 本地完成 |
| E6 | T+1/涨跌停重试约束 | `exit_intent.py`, `ledger.py` | `test_exit_intent.py`, `test_requirements_5_10.py` | 本地完成 |
| E7 | 审计轨迹 | `exit_intent.py` | `test_exit_intent.py` | 本地完成 |
| E8 | 退出意图回归集 | `test_exit_intent.py` | 同上 | 本地完成 |
| R1 | 行情基础设施 | `market_data_platform.py` 复用 ingest/store/quality | `test_institutional_platform.py` | 部分：缺授权行情 |
| R2 | 研究级回测 | 既有回测器 + `backtest_repro.py` | `test_backtest.py`, `test_institutional_platform.py` | 部分：缺真实成交层 |
| R3 | 自主研究与策略族 | `autonomous_research.py`, `strategy_families.py`, `algorithm_library.py`, `research_cycle.py` | `test_algorithm_library.py`, `test_strategy_families.py` | 八族子方法分别标注，见 `docs/GLOBAL_QUANT_PLATFORM_ACCEPTANCE.md` |
| N1 | 全球新闻与事件驱动研究 | `news_adapters.py`, `news_pipeline.py` 复用 registry/intelligence/RSS | `test_news_pipeline.py`, `test_news_intelligence.py`, `test_news_event_registry.py` | 付费源与交易所 feed 按可用性阻断；新闻不授权交易 |
| R4 | 统一风险 | `unified_risk_runtime.py` | `test_institutional_platform.py` | 本地完成 |
| R5 | 执行与会计 | `execution_accounting.py` 复用 ledger/intent/broker | `test_requirements_5_10.py`, `test_unified_fill.py` | 本地模拟完成 |
| R6 | 绩效分析 | `performance.py`, `performance_analytics.py` | `test_performance.py`, `test_requirements_5_10.py` | 本地完成 |
| R7 | 可靠性与安全 | `runtime_guard.py` 复用 recovery/ntfy/mobile docs | `test_requirements_5_10.py` | 部分：缺生产监控 |
| R8 | 工程验证与追溯 | 本矩阵 + CI workflow | 全量 unittest / compileall / pip check / pip-audit | 本地完成 |
| R9 | 验收与发布 | `docs/ACCEPTANCE_REQUIREMENTS_1_10.md` | CI 与本地门禁 | 不宣称生产就绪 |
| R10 | 自主进化 | `strategy_evolution.py` | `test_requirements_5_10.py` | 本地完成；实盘人工门保留 |

## 策略族实现说明

状态只使用 **genuine** / **long-only approximation** / **blocked**。未通过定义性行为测试的策略族不得标为完成。研究周期按策略族转换参数并回测；未知或未实现策略族明确失败，禁止静默回退到 SMA(5,20) 或 trend。

| 策略族 | 状态 | 定义性行为 | 测试 | 限制 |
|---|---|---|---|---|
| momentum | genuine | 时序动量状态切换 | 既有 `test_signals.py` | 只做多基线 |
| trend | genuine | SMA 交叉 | 既有 `test_signals.py` | 只做多基线 |
| mean_reversion | genuine | 滚动 z-score 均值回复 | 既有 `test_signals.py` | 只做多基线 |
| statistical_arbitrage | long-only approximation | Engle-Granger 协整、残差 z-score 开平仓；完整计划含多空两腿 | `test_strategy_families.py` | 纸面账本不能融券，`require_hedge=True` 失败 |
| multi_factor | genuine | 动量、反转、低波动截面 z-score 加权合成 | `test_strategy_families.py` | 仅价格衍生因子，不是基本面因子库 |
| market_neutral | long-only approximation | 对冲权重的市场 beta 接近 0；只做多账面 beta 显著为正 | `test_strategy_families.py` | 不能做空对冲，`require_neutrality=True` 失败 |
| volatility_risk_premium | blocked | VRP = 隐含波动率 − 实现波动率；缺隐含波动率或无卖波工具时失败 | `test_strategy_families.py` | 禁止用最低实现波动选股冒充 VRP |
| ml_statistical | genuine | 仅用滞后收益的滚动 ridge 预测，未来价格不影响当前预测 | `test_strategy_families.py` | 线性模型，不是深度网络 |
| portfolio_optimization | genuine | 最小化方差，权重和为 1 且满足上限，方差不高于等权 | `test_strategy_families.py` | 长约束最小方差，不是完整机构优化器 |
| dynamic_allocation | genuine | 正动量证券按逆波动分配，动量失败则空仓 | `test_strategy_families.py` | 研究配置，不是实盘配置器 |
| regime_detection | genuine | 用宇宙波动与收益划分 risk_on / risk_off，而不是 SMA | `test_strategy_families.py` | 规则状态机 |
| ensemble | genuine | 多成员投票达到门槛才开仓 | `test_strategy_families.py` | 成员仍是本地基线 |
