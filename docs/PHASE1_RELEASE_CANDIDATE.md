# Phase 1 发布候选报告

结论：本候选只覆盖研究与 PAPER/SIMULATED 能力。`live_permission=false`。不连接券商，不发送真实订单。合成数据不是真实市场表现证据。手机审批保持关闭：`/api/approvals` 返回 403 `mobile_approvals_disabled`。真实 iPhone 验证为 NOT VERIFIED。

## 规则核验

2026-04-24 发布、2026-07-06 施行的规则文本：

- 上交所《交易规则（2026年修订）》，上证发〔2026〕41号：https://www.sse.com.cn/lawandrules/sselawsrules2025/trade/universal/c/c_20260424_10816492.shtml
- 深交所《交易规则（2026年修订）》：https://www.szse.cn/www/lawrules/rule/trade/t20260424_620190.html
- 北交所《交易规则》，北证公告〔2026〕17号：http://www.bse.cn/jygl_list/200028217.html

已核对：开盘集合竞价 09:15-09:25，09:20-09:25 不可撤单；深市证券及 2026-07-06 起沪市基金 14:57-15:00 收盘集合竞价且不可撤单；主板 ST 在该日前 5%、当日起 10%；科创板/创业板 20%，北交所 30%；沪深盘后固定价格 15:05-15:30。北交所规则文本含盘后固定价格章节，但公告写明 3.7.1 至 3.7.10 施行时间另行通知，因此北交所盘后时段标记为 `post_close_unverified`。

## 已复现并修复的缺陷

在 `d8a1d29` 上复现：

```text
ST_LIMIT_ON_2026_07_06 0.05
STAR_201_REJECTED 买入数量必须符合该证券交易单位
BSE_101_REJECTED 买入数量必须符合该证券交易单位
SESSION_1510 closed
```

修复后回归测试：`backend/tests/test_phase1_market_rules.py`。

## 本地命令

```bash
PYTHONPATH=backend:backend/tests python3 -W error::ResourceWarning -m unittest discover -s backend/tests
python3 scripts/check_mobile_paper_safety.py
python3 -m compileall -q backend
python3 -m pip check
python3 -m pip_audit -r requirements-ci-py311.lock
node --test tests/mobile_pwa/worker.test.cjs
PLAYWRIGHT_MODULE=/tmp/pwa-tests/node_modules/playwright node --test tests/mobile_pwa/mobile-ui.test.cjs
PLAYWRIGHT_MODULE=/tmp/pwa-tests/node_modules/playwright node --test tests/mobile_pwa/service-worker.test.cjs
```

本地结果：后端 1303 tests OK；安全门通过；pip check 无损坏依赖；锁文件 pip-audit 无已知漏洞；Worker 5/5；手机 UI 4/4；服务工作线程 10/10，0 skipped。GitHub Actions 运行编号以最终提交的 CI 为准，写在交付说明中，不在本文件事后改写提交。

## 需求对照

| 需求 | 状态 | 代码 | 测试 |
|---|---|---|---|
| 行情适配、时间戳、故障切换、陈旧/重复/缺失检测 | TESTED | `public_quotes.py`，既有 AkShare 路径 | `test_phase1_platform.py` |
| Tushare/BaoStock 历史库 | BLOCKED | `BlockedHistoricalVendor` | 同上，缺令牌/包即失败 |
| 持牌大陆行情与大陆主机实测 | BLOCKED | 无 | 海外结果不是大陆证据 |
| 交易规则：涨跌幅、手数、竞价、盘后 | TESTED | `market_rules.py` | `test_phase1_market_rules.py` |
| 北交所盘后固定价格已启动 | BLOCKED | `post_close_unverified` | 同上 |
| 八策略族独立且不回退 SMA | TESTED | `strategy_families.py`，`family_verification.py` | `test_phase1_platform.py`，`test_strategy_families.py` |
| 微观结构 Level-2 | BLOCKED | `microstructure_research.py` | 缺合同即失败 |
| 统计套利空头腿 | TESTED | 标记 approximation | 家族核验 |
| 回测、排序、walk-forward、PBO、成本 | TESTED | 既有 `backtest.py`、`walk_forward.py`、`research_family_analysis.py` | 既有研究测试 |
| 研究准入不授予实盘 | TESTED | `paper_admission.py`，`research_cycle.py` | 既有准入测试 |
| 统一风险硬上限 | TESTED | `unified_risk_runtime.py`，`risk_governance.py` | 既有风险测试 |
| PAPER 账本 WAL、幂等、恢复 | TESTED | `paper_account_store.py` | `test_paper_account_store.py` |
| 卖出意图不丢失 | TESTED | `exit_intent.py` | `test_exit_intent.py` |
| 签名策略包：坏签名、未知密钥、篡改、重放、回滚、断线沿用 | TESTED | `signed_strategy_package.py` | `test_phase1_platform.py` |
| BrokerAdapter 仅 PaperBroker | TESTED | `paper_broker.py` | `test_phase1_platform.py` |
| 策略/风险/研究不导入券商模块 | TESTED | 导入扫描 | `test_phase1_platform.py` |
| 实盘下单路径 | BLOCKED | `reject_live_order` | 同上 |
| 手机看板、离线、通知序号 | TESTED | `mobile/index.html`，Worker 只读接口，`notification_outbox.py` | Worker/UI/SW 测试，`test_phase1_platform.py` |
| 手机审批 | BLOCKED | `/api/approvals` 403 | Worker 测试 |
| 真实 iPhone 安装与推送 | NOT IMPLEMENTED | 文档说明 | 未在真机验证 |
| CSC/QMT 券商接入 | BLOCKED | Phase 3 边界 | 无实盘路径 |

## 架构与运行

中国节点负责行情、策略、风险、PAPER 执行和账户状态。美国节点负责研究、回测和签名策略包。iPhone 只做监控与告警。中国节点在断线时继续使用最后一份已批准策略包。

```bash
PYTHONPATH=backend python3 -m qiyun.cli --help
```

PAPER 后台未部署时，手机页只显示未连接和 SIMULATED/PAPER 占位，不伪造账户。

## iPhone 安装

用 Safari 打开 HTTPS 页面，点分享，再点“添加到主屏幕”。本报告编写时没有在真实 iPhone 上完成安装、离线或通知验证，状态为 NOT VERIFIED。

## 外部阻塞

- 中信证券等券商 API、QMT/miniQMT：Phase 3，当前无接入。
- 持牌大陆行情、Tushare 令牌、BaoStock 运行环境。
- 大陆主机与交易所级时钟。
- 真实 iPhone 送达与 ntfy 生产配置。
- 生产身份、KMS/HSM、多主机高可用。

## Phase 2 PAPER 验证计划

至少连续 5 个交易日，分开记录：

1. 可用性：交易时段内行情与 PAPER 服务可用分钟比例。
2. 完整性：预期证券与交易日面板的缺失、重复。
3. 正确性：涨跌幅、手数、T+1、费用、卖出意图重试与账本对账。
4. 延迟：交易所时间戳与接收时间戳之差，以及信号到 PAPER 记录的延迟。

任一项失败都不得写成可实盘。
