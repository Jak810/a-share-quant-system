# V1.16 测试报告

执行环境：本地隔离项目副本；SQLite临时文件数据库；未连接券商、未发送订单。

## 自动化结果

命令：

```bash
PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests
python -m compileall -q backend
```

结果：

- 全量后端 unittest：**332 passed**。
- `ResourceWarning`升级为错误：通过。
- `compileall`：通过。
- 中央预算测试覆盖：三级预算、预算缺失/不足、幂等键冲突、Decimal等价输入、部分成交、重复/冲突成交ID、成交超额、确认撤单释放、UNKNOWN冻结、成交风险回收及其幂等、风险回收超额、并发预留、账户隔离、股票/ETF分类预算、审计事件追加限制、重启后状态读取。

## 未覆盖/未验收

- 尚未与真实券商订单、成交、持仓和资金流水对账。
- 尚未接入所有应用决策入口；不能声称策略已无法绕过中央预算服务。
- 尚未实现UNKNOWN订单权威恢复、迟到成交处理和双人复核解冻。
- 尚未实现ETF成分穿透、市场价值敞口账及集中度风险账。
- SQLite WAL仅提供本机数据库事务能力，不代表多主机高可用、灾备或防篡改审计。
- 尚未进行长时间并发压力、故障注入、磁盘损坏、备份恢复或生产部署验收。

因此，本版本是中央损失风险预算账本的本地参考实现，不是实盘交易准入版本。GUARDED_AUTO仍禁止；MANUAL_LIVE仍不创建/提交订单；不得连接真实券商。
