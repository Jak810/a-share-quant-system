# V1.35 测试报告

- Full backend unit suite: **429 passed, 0 failed**.
- Command: `PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`
- ResourceWarning promoted to errors: passed.
- `python -m compileall -q backend`: passed.
- ZIP CRC integrity check: passed after archive creation.

新增/扩展覆盖：
- 成交阶段缺少完整 ETF 穿透、行业/主题、相关性或流动性证据时拒绝。
- 成交后持仓数量必须与会计批次 + 本笔成交精确一致。
- 成交后行业集中度超限时，纸面成交不入账，账户风险锁定，后续订单/成交入口拒绝。
- 完全卖出后允许空持仓组合，并验证成交后风险报告及会计状态。
- 成交组合风险摘要和快照哈希写入不可变证据表。
- 内部审计发现组合风险证据缺失时锁定账户。
- 订单创建入口检查组合风险锁。

测试通过仅代表当前纸面参考实现的自动化测试通过，不代表生产数据认证、券商联调或实盘准入。
