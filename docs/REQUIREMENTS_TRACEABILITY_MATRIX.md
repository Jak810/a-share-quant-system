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
| R3 | 自主研究与策略族 | `autonomous_research.py`, `strategy_families.py` | `test_institutional_platform.py`, `test_requirements_5_10.py` | 本地基线完成 |
| R4 | 统一风险 | `unified_risk_runtime.py` | `test_institutional_platform.py` | 本地完成 |
| R5 | 执行与会计 | `execution_accounting.py` 复用 ledger/intent/broker | `test_requirements_5_10.py`, `test_unified_fill.py` | 本地模拟完成 |
| R6 | 绩效分析 | `performance.py`, `performance_analytics.py` | `test_performance.py`, `test_requirements_5_10.py` | 本地完成 |
| R7 | 可靠性与安全 | `runtime_guard.py` 复用 recovery/ntfy/mobile docs | `test_requirements_5_10.py` | 部分：缺生产监控 |
| R8 | 工程验证与追溯 | 本矩阵 + CI workflow | 全量 unittest / compileall / pip check / pip-audit | 本地完成 |
| R9 | 验收与发布 | `docs/ACCEPTANCE_REQUIREMENTS_1_10.md` | CI 与本地门禁 | 不宣称生产就绪 |
| R10 | 自主进化 | `strategy_evolution.py` | `test_requirements_5_10.py` | 本地完成；实盘人工门保留 |

## 策略族实现说明

| 策略族 | 实现 | 限制 |
|---|---|---|
| statistical_arbitrage | 双证券残差 z-score，只做多滞后一方 | 纸面账本不支持融券做空 |
| multi_factor | 动量减波动截面排名 | 研究基线，不是完整因子库 |
| market_neutral | 相对等权宇宙的残差动量，只做多 | 无法做空对冲 |
| volatility_risk_premium | 持有最低实现波动证券 | 不是期权波动率溢价 |
| ml_statistical | 滞后收益的滚动线性得分 | 不是深度模型 |
| portfolio_optimization | 逆波动选择 | 不是完整均值方差求解器 |
| dynamic_allocation | 等权动量为正才持有一篮子 | 规则配置，不是实盘配置器 |
