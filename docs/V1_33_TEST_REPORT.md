# V1.33 测试报告

- 基线：V1.32 `a-share-quant-system-v132-independent-evidence-chain.zip`
- 新增模块：`backend/qiyun/unified_portfolio_risk.py`
- 修改模块：`backend/qiyun/risk_exposure.py`
- 新增专项测试：`backend/tests/test_unified_portfolio_risk.py`（12项）
- 全量命令：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`
- 结果：414 tests，全部通过；ResourceWarning提升为错误。
- 编译：`python -m compileall -q backend`，通过。

## 验证边界

测试证明当前自动化测试覆盖的代码路径满足预期，不证明真实数据源身份、市场数据真实性、模型参数合理性、券商外部账本一致性或生产高可用。

V1.33新增组合风险报告尚未强制接入订单预留/成交原子事务；当前默认阈值仅为接口示例，不是已批准的正式投资风险政策参数。没有连接券商、没有真实订单、没有推送 GitHub。
