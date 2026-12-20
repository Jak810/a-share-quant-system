# AkShare日线适配器

## 定位
`backend/qiyun/akshare_provider.py` 是可选的历史日线供应商适配器，实现 `MarketDataProvider` 协议，可与 `sync_provider()` 和 `SQLiteMarketStore` 配合。它属于研究/回测数据接入层，不连接券商，不发出订单。

## 安装
```bash
pip install -e ".[market-data]"
```

## 使用约束
构造 `AkShareDailyProvider` 时必须传入 `flags_resolver(code, session_date)`。解析器必须返回且只返回三个布尔字段：`suspended`、`limit_up`、`limit_down`。这些字段必须来自可信的历史规则/状态数据。缺失、未知或类型不正确时适配器拒绝数据，不以固定10%/20%/30%比例推断。

AkShare `stock_zh_a_hist` 的 `成交量`按手计，适配器乘100转为股；`成交额`保持人民币元。复权口径映射：`raw -> ""`、`forward -> "qfq"`、`backward -> "hfq"`。日线日期标记为Asia/Shanghai时区15:00，不代表该时间是逐笔成交时间。

## 示例
```python
from datetime import date
from qiyun.akshare_provider import AkShareDailyProvider
from qiyun.market_store import BarRequest, SQLiteMarketStore, sync_provider

# 必须接入你已核验的历史状态库；示例不提供虚构的规则数据。
def historical_flags(code, session_date):
    return historical_rules.lookup(code, session_date)

provider = AkShareDailyProvider(flags_resolver=historical_flags)
request = BarRequest(("600000",), date(2024, 1, 1), date(2024, 12, 31), "forward")
report = sync_provider(provider, request, SQLiteMarketStore("research_market.db"))
print(report)
```

## 未解决事项
- 当前适配器只实现日线，不提供全量证券主数据、官方交易日历、历史ST/上市状态、历史行业成分或历史涨跌停/停牌状态。
- 停牌日通常不会由历史K线接口返回；要完整构建交易日面板，需另行接入权威交易日历和证券状态源。
- 本次自动化测试使用模拟AkShare响应，未进行联网取数、服务SLA、许可或数据质量背书。
- 供应商数据需进行抽样对账、复权连续性检查和数据版本留档后，才可用于正式研究。
