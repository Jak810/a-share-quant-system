# 要求 1–10 验收报告

结论：**研究/模拟能力有本地实现和测试，不具备生产或实盘准入条件，也不声称盈利。**

| 要求 | 状态 | 成熟度 | 证据 | 限制 |
|---|---|---|---|---|
| 1 行情基础设施 | incomplete | 本地研究级 | 快照版本、质量评分、既有摄入/质量模块 | 无授权实时/历史供应商和官方日历 |
| 2 回测引擎 | incomplete | 本地研究级 | T+1/涨跌停/竞价证据/可复现清单/分层收益 | 无可执行市场真实成交层 |
| 3 自主研究 | incomplete | 本地基线 | 分策略族算法与定义性行为测试、失败记忆、多重检验、PAPER 自动准入 | 统计套利/市场中性仅为只做多近似；VRP 阻断；不是完整全球方法库 |
| 4 组合风险 | complete（模拟） | PAPER 参考 | 统一风险运行时、版本化政策、硬上限 | 非独立生产风险服务 |
| 5 执行会计 | complete（模拟） | PAPER 参考 | 信号/意图/订单/成交分离、T+1、撤单不取消意图、模拟对账 | 无真实券商回报 |
| 6 绩效分析 | complete（研究） | 研究级 | Sharpe/Sortino/Calmar/胜率/换手/成本及非总收益排名 | 依赖输入权益曲线质量 |
| 7 可靠性安全 | incomplete | 本地防护 | 模式隔离、健康检查、PAPER 拒绝实盘凭证；移动部署文档保留 | 无生产监控、KMS、实盘隔离部署 |
| 8 工程验证 | complete（仓库） | CI 门禁 | 全量测试、compileall、pip check、pip-audit、追溯矩阵 | 以最终 CI 结果为准 |
| 9 验收发布 | incomplete | 审查候选 | 本报告与缺口清单 | 未满足实盘发布条件，不得发布为生产 |
| 10 自主进化 | complete（模拟） | PAPER 参考 | 版本登记、劣化暂停/回滚、PAPER 自动进入 | 实盘授权必须人工 |

## 策略族诚实状态

| 策略族 | 状态 | 说明 |
|---|---|---|
| statistical_arbitrage | long-only approximation | 协整残差 z-score 已实现；完整配对需要做空，当前账本不支持 |
| multi_factor | genuine | 动量/反转/低波动合成；不是基本面因子库 |
| market_neutral | long-only approximation | 可计算 beta 中性对冲权重；可执行订单不能做空 |
| volatility_risk_premium | blocked | 需要隐含波动率和卖波工具；低波选股不是 VRP |
| ml_statistical | genuine | 滚动线性预测；不是深度模型 |
| portfolio_optimization | genuine | 长约束最小方差及权重约束 |
| dynamic_allocation | genuine | 动量筛选加逆波动配置 |

发布决定：在 GitHub Actions 全部门禁通过前，不将本分支视为可合并发布。即使 CI 通过，也只达到研究/模拟审查条件。
