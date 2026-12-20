# 历史交易规则数据规范（v0.14.0）

## 目的
按历史生效日期保存规则，避免将当前证券状态或交易制度错误套用到历史回测。模块只负责存储、校验和点时查询，不负责从代码前缀或行情涨跌幅推断规则。

## 支持的规则类型
| rule_type | scope_type | value |
|---|---|---|
| `security_status` | `security` | `NORMAL` / `ST` / `STAR_ST` / `DELISTED` |
| `suspension` | `security` | 布尔值 |
| `price_limit_pct` | `board` | (0,1]之间的小数，例如0.10表示10% |
| `ipo_no_limit_sessions` | `board` | 非负整数 |
| `industry` | `security` | 非空行业分类字符串 |

## 每条记录的强制字段
- `effective_from`：生效起始日，包含该日。
- `effective_to`：生效结束日，包含该日；`None`表示持续有效。
- `source`：数据供应方/官方来源标识。查询时必须指定，禁止静默混用来源。
- `batch_sha256`：导入批次内容的SHA-256标识；它用于追溯，不代表来源签名或真实性认证。
- `scope_type`与`scope_key`：明确规则适用证券或板块，不允许模糊匹配。

## 冲突与未知处理
1. 同一规则类型、范围、来源的有效期不得重叠；冲突写入会被拒绝。
2. 完全相同记录可幂等重复导入。
3. 指定日期没有匹配记录时返回`None`，不得以今天的状态回填。
4. `coverage()`只有在请求区间被连续规则记录完整覆盖时才返回`True`。
5. 不同来源的数据分开保存；使用者必须明确选定来源并进行交叉核验。

## 重要限制
当前没有内置官方历史数据，也没有自动下载器。`price_limit_pct`与`ipo_no_limit_sessions`是可存储的规则参数，不足以单独计算每日价格上下限；还需前收盘价、除权除息处理、价格最小变动单位、特殊证券状态及当时有效的交易所细则。新股上市阶段、临时规则、停复牌和行业分类变更必须由可信数据源提供。

## 使用示例
```python
from datetime import date
from qiyun.rule_history import HistoricalRule, HistoricalRuleStore

store = HistoricalRuleStore("rules.sqlite")
r = HistoricalRule(
    rule_type="security_status", scope_type="security", scope_key="600000.SH",
    effective_from=date(2024, 1, 1), effective_to=date(2024, 3, 31),
    value="ST", source="verified_source", batch_sha256="a" * 64,
)
store.add_rules([r])
status = store.resolve("security_status", "security", "600000.SH", date(2024, 2, 1), "verified_source")
```
