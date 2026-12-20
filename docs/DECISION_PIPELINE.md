# 统一决策流水线 v0.3.0

## 顺序
1. 检查证券代码、报价、延迟标识、带时区时间戳和报价新鲜度。
2. 使用基准指数日K识别 `risk_on` / `neutral` / `risk_off`。
3. 风险规避状态禁止新增买入；中性状态将单笔风险预算缩至基础值的50%。
4. 调用迁移自旧版 V05 的结构计划，形成限价候选；现价观察项永不自动执行。
5. 进入统一账户风险引擎，核对现金、持仓估值、重复持仓、浮亏、单股/组合敞口、日亏损和最大回撤。
6. 根据授权阶段返回分析结果或纸面候选；本版本不连接券商、不提交订单。

## 最小调用示例

```python
from datetime import datetime, timezone
from qiyun.models import Account, AuthorizationStage, Market, Quote
from qiyun.decision import DecisionPipeline

# bars 与 benchmark_bars 应来自经过校验的真实历史日K，按时间升序。
quote = Quote("600000", 10.50, datetime.now(timezone.utc), "provider-name", False, Market.SSE)
account = Account(total_asset=100000, cash=80000, positions=(), day_pnl=0, peak_asset=100000)
result = DecisionPipeline().evaluate(
    "600000", bars, benchmark_bars, quote, account,
    AuthorizationStage.PAPER, datetime.now(timezone.utc)
)
print(result.status, result.reason, result.shares)
```

## 限制
- 基准状态是趋势/波动代理指标，不是完整市场情绪模型。
- 90秒报价新鲜度、3.5%波动阈值为工程默认值，需按行情源与回测校准。
- 目前未纳入真实交易日历、市场宽度、行业轮动、订单簿深度和经验证的动态涨跌停规则。
- `MANUAL_LIVE` 仅产生人工复核候选，不具备实盘订单提交能力。
