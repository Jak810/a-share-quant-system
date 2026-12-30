# 启运 A 股量化系统

**工程版本：1.55.3。** 本仓库现以根目录作为唯一正式代码树；不再使用 `v1553-audit/` 子目录，也不保留旧版 0.25 原型作为第二套运行入口。

这是个人研究与模拟交易工程，不是已验证盈利的产品，不连接真实券商、不发送真实订单，也不授予自动实盘交易权限。

全球量化研究与 A 股策略平台的八族算法、自主研究、新闻事件研究和验收边界见 `docs/GLOBAL_QUANT_PLATFORM_ACCEPTANCE.md`。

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

- 日线 OHLC 回测默认是简化开盘价执行模型，不等于集合竞价准确回测。
- 集合竞价模式要求逐订单分配证据，已接入 EventBacktester / PlanBacktester；缺少证据时 fail-closed，不得用开盘价猜测竞价成交。
- 退出意图与单笔卖出订单分离：订单失败或撤销不会取消平仓义务，详见 `docs/EXIT_INTENT_STATE_MODEL.md`。
- 多重检验排名 helper 不等于统计证据来源已完成独立认证；原始 p 值来源仍需进一步闭环。
- 候选级回测必须通过 `backtest_gates` 的质量、前视和幸存者偏差门禁；合成夹具不能代替真实数据验收。
- 研究实验可自动运行。满足 `config/paper_admission.json` 客观标准的策略可自动进入 PAPER 模拟交易。
- 实盘交易权限、实盘资金和实盘风险预算提升必须人工授权，研究或 PAPER 流程不得绕过。
- 本地模拟盘见 `docs/SIMULATED_TRADING.md`。真实券商沙盒、授权行情和真实历史数据验证仍待外部环境。

## 自动验收

GitHub Actions 在面向 `main` 和整合分支的 Pull Request、以及这两个分支的 push 上运行完整后端测试、Python 编译、依赖一致性和依赖漏洞审计。任何 CI 失败都不得合并。


## 真实历史数据初步冒烟测试（2026-12-25）

- GitHub Actions 运行：`51785664453`；报告工件：`real-data-sma-smoke`。
- AkShare `stock_zh_a_hist_em` 原始日线，证券 `600000`、`000001`，区间 2025-01-02 至 2026-12-24，共 960 条记录。
- SMA(5/20) 生成 58 个信号，日线次日开盘模型记录 57 笔模拟成交；初始资产 200,000 CNY，结束资产 199,680.97 CNY，净收益 -0.1595%，最大回撤 0.4378%。
- 原始 OHLC 规范化数据摘要：`6fc0a8fbc21db81f54b69b87e4ee3fe68d2f94f839059f6731718fd2ee3369c2`。
- 这只是数据接口和策略执行的初步连通性验证。历史停复牌/涨跌停、公司行为尚未独立核验，费率为示例参数，不能用于策略准入、盈利判断或实盘决策。
