# 启运 A 股量化系统

**工程版本：1.55.3。** 本仓库现以根目录作为唯一正式代码树；不再使用 `v1553-audit/` 子目录，也不保留旧版 0.25 原型作为第二套运行入口。

这是个人研究与模拟交易工程，不是已验证盈利的产品，不连接真实券商、不发送真实订单，也不授予自动实盘交易权限。

## 目录

- `backend/qiyun/`：量化研究、A 股数据、策略、回测、风险、账本、执行合同和研究治理代码。
- `backend/tests/`：完整自动化测试。
- `config/`：风险和费用示例配置；示例费率不代表个人券商实际费率。
- `docs/`：架构、研究流程、验收矩阵、缺口清单和阶段说明。
- `legacy/`：只读历史 Scriptable 原型，不作为当前交易执行入口。
- `requirements-ci-py311.lock`：CI 固定依赖集合。

## 运行测试

使用 Python 3.11：

```bash
python -m pip install -r requirements-ci-py311.lock
python -m pip check
pip-audit --local
PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests -v
python -m compileall -q backend
```

项目采用源码目录运行，不提供 pip wheel、editable install 或 ZIP 安装包。CI 锁文件包含行情适配器测试依赖；真实数据下载仍需遵守供应商许可和接口限制。

## 研究与回测边界

- 日线 OHLC 回测是简化开盘价执行模型，不等于集合竞价准确回测。
- 集合竞价合同要求逐订单分配证据；当前尚未完整接入 EventBacktester / PlanBacktester。
- 多重检验排名 helper 不等于统计证据来源已完成独立认证；原始 p 值来源仍需进一步闭环。
- 历史证券属性、幸存者偏差、前视偏差和数据质量门禁必须按具体数据源和时间点提供证据。
- 策略研究候选不自动获得准入或交易权限；人工审批仍是必要条件。
- 真实历史数据验证、手机推送和模拟盘属于后续验收阶段，不能用合成数据代替真实数据验收。

## 自动验收

GitHub Actions 在面向 `main` 和整合分支的 Pull Request、以及这两个分支的 push 上运行完整后端测试、Python 编译、依赖一致性和依赖漏洞审计。任何 CI 失败都不得合并。
