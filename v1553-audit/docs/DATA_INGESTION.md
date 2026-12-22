# 历史行情 CSV 导入规范（v0.10.0）

本模块只定义本地研究数据导入边界，不代表已连接行情供应商。编码 UTF-8，首行为表头，必须包含以下列：

```csv
code,timestamp,open,high,low,close,volume,amount,source,adjustment_basis,suspended,limit_up,limit_down
000001.SZ,2026-01-05T15:00:00+08:00,10,10.5,9.8,10.2,100000,1020000,vendor_name,raw,false,false,false
```

## 字段约束
- `code`：证券代码，保留交易所后缀以避免代码冲突。
- `timestamp`：ISO-8601且必须带时区；日线建议使用交易日收盘时刻。
- `open/high/low/close`：有限正数，必须满足 OHLC 关系。
- `volume/amount`：有限非负数；停牌行必须显式为零。
- `source`：数据供应商或文件来源标识；一个批次只允许一个来源。
- `adjustment_basis`：`raw`、`forward` 或 `backward`；一个批次只允许一种口径。
- `suspended/limit_up/limit_down`：必须明确填写 true/false；禁止导入器猜测交易状态。

## 导入后审计字段
导入结果包含来源、行数、证券集合、时间集合、复权口径和原始 CSV UTF-8 内容的 SHA-256。哈希仅用于识别文件内容，不是供应商签名，也不能证明行情真实。

## 当前不处理
- 不自动补齐缺失交易日，不把缺失行当作停牌。
- 不自动复权，不处理分红、送转、配股等公司行为。
- 不根据固定涨跌幅推断涨停/跌停；ST、创业板、科创板、北交所、新股及规则变更须由可信上游规则服务提供标记。
- 不从网络拉取行情，不声称已有 AkShare、TuShare、交易所或券商连接。
- 导入成功不等于数据完整、准确、获授权或可用于实盘。
