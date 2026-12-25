# V1.17测试报告

## 本次执行结果

- 完整后端 unittest：354 passed。
- `PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`：354 passed。
- `python -m compileall -q backend`：通过。
- 测试范围新增ETF成分穿透、底层持仓合并、成分数据新鲜度/覆盖率/权重校验、行业主题分类完整性、中央服务预算预留门控。

## 重要限制

这些测试验证本地代码行为，不验证真实ETF供应商数据准确性，不代表生产数据库高可用、券商订单闭环、账户对账、生产安全或策略盈利能力。`CentralRiskService` 尚未强制接入所有旧业务入口。生产/实盘准入仍未通过。
