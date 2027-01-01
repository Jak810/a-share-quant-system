# 机构级平台要求 1–4 落地说明

本文记录在 PR #34 既有成果之上新增的能力。系统仍不连接真实券商，不发送真实订单。合成夹具结果不是真实数据验收。

## 1. 行情基础设施

已复用：`data_ingest`、`SQLiteMarketStore`、`audit_coverage`、`reconcile_sources`、`audit_market_bars`、`SignedDatasetManifest`、`session_of`、公司行为合同、历史规则库。

本轮新增：`market_data_platform.py` 提供快照版本、质量评分、覆盖缺口和双源冲突登记；可识别开盘/收盘竞价与连续竞价时段。

仍需外部条件：授权历史/实时行情、官方交易日历例外、点时公司行为和退市主数据。

## 2. 研究级回测

已复用：EventBacktester / PlanBacktester 的 T+1、涨跌停、停牌、整手、费用、滑点、部分成交上限、退出意图重试、集合竞价逐单证据、walk-forward 与市场状态模块。

本轮新增：`backtest_repro.py` 用数据/代码/参数/执行假设哈希固定可复现清单，并区分理论收益、模拟执行收益和可执行市场收益。缺少真实成交时，可执行层保持为空。

## 3. 自主研究与 PAPER 准入

已复用：公开元数据发现连接器、许可门禁、信号基线、多重检验排名、实验登记。

本轮变更：达到 `config/paper_admission.json` 客观标准的策略可自动进入 PAPER。研究实验不再要求逐项人工审批。`grant_live_permission` 始终拒绝；实盘权限、实盘资金和实盘风险预算提升必须人工授权。

研究转换按策略族写入各自参数并调用对应算法，未知策略族明确失败，禁止静默改写成 SMA(5,20)。

策略族状态：
- genuine：momentum、trend、mean_reversion、multi_factor、ml_statistical、portfolio_optimization、dynamic_allocation、regime_detection、ensemble。
- long-only approximation：statistical_arbitrage（Engle-Granger 残差 z-score，但不能做空对冲腿）、market_neutral（可计算 beta 中性对冲权重，但不能执行空头）。
- blocked：volatility_risk_premium。VRP 定义为隐含波动率减实现波动率；缺少隐含波动率或卖波工具时失败，不得用低实现波动选股代替。

## 4. 统一风险

已复用：`load_runtime_policy`、硬上限 2%/25%/50%、`assess_market_risk`、`size_long_quantity`、组合风险与预算账本。

本轮新增：`UnifiedRiskRuntime` 作为研究/回测/PAPER 的同一计算入口。必须加载版本化政策文件，禁止用代码默认值静默替换。MANUAL_LIVE 继续拒绝未批准草案。

## 明确不声称

- 不声称已接入真实行情商或真实券商。
- 不声称全球策略族均已实现。
- 不声称合成回测等于可执行市场表现。
