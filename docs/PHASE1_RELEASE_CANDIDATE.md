# Phase 1 发布候选报告

结论：本候选只覆盖研究与 PAPER/SIMULATED 能力。`live_permission=false`。不连接券商，不发送真实订单。合成数据和本地演示数据不是真实市场表现证据。手机审批保持关闭：`/api/approvals` 返回 403 `mobile_approvals_disabled`。真实 iPhone 验证为 NOT VERIFIED。

券商名称：所有者券商是中信建投（China Securities，CSC，客服热线 95587）。本阶段不接入该券商，也不接入 QMT/miniQMT。

## 规则核验

2026-04-24 发布、2026-07-06 施行的规则文本：

- 上交所《交易规则（2026年修订）》，上证发〔2026〕41号：https://www.sse.com.cn/lawandrules/sselawsrules2025/trade/universal/c/c_20260424_10816492.shtml
- 深交所《交易规则（2026年修订）》：https://www.szse.cn/www/lawrules/rule/trade/t20260424_620190.html
- 北交所《交易规则》，北证公告〔2026〕17号：http://www.bse.cn/jygl_list/200028217.html
- 2027 年休市：2027-01-01 至 2027-01-03，以及 2027-02-05 至 2027-02-14。实现见 `is_exchange_open`。后续交易所修订若变更日期，需要更新该列表。

已核对：开盘集合竞价 09:15-09:25，09:20-09:25 不可撤单；深市证券及 2026-07-06 起沪市基金 14:57-15:00 收盘集合竞价且不可撤单；主板 ST 在该日前 5%、当日起 10%；科创板/创业板 20%，北交所 30%；沪深盘后固定价格 15:05-15:30。北交所盘后时段标记为 `post_close_unverified`。ETF 涨跌幅和 T+0/T+1 必须由调用方显式给出，缺失即拒绝，不得猜测。手数 100。跨境、债券、黄金、货币 ETF 的 T+0 由 `etf_settlement_t_plus` 按品种给出，不从代码猜测。新股无涨跌幅期间必须显式传入 `no_price_limit=True`。

## 基线对照

`d8a1d29` 已包含：`exit_intent.py`、`paper_account_store.py`、`unified_risk_runtime.py`、`strategy_families.py`、`backtest.py`、`walk_forward.py`、`market_rules.py`。本轮没有改写这些既有模块的核心账本和退出意图实现。新增的是对抗测试、ETF/休市/无涨跌幅规则、中国节点流水线、手机看板和演示脚本。

`4817539` 已修复并测试的市场规则缺陷：2026-07-06 起主板 ST 仍按 5%、科创板 201 股被拒、北交所 101 股被拒、15:10 被判为 closed。

本轮对抗测试没有复现新的账本或退出意图缺陷。通过的测试：

- `test_exit_intent_survives_suspension_t1_reject_cancel_and_restart`
- `test_replayed_fill_id_and_concurrent_session_writes`
- `test_sell_fees_include_stamp_duty_and_transfer_fee`
- `test_families_do_not_silently_emit_sma_orders`

## 需求对照

| 需求 | 状态 | 代码 | 测试 |
|---|---|---|---|
| 公共行情适配与来源标记 | TESTED | `public_quotes.py` | `test_recorded_fixtures_failover_without_network` |
| 故障切换 | TESTED | `failover_quote`，`china_node.py` | 同上，`test_full_day_runs_offline_and_survives_restart` |
| 陈旧、重复、缺失检测 | TESTED | `detect_quote_defects` | `test_phase1_platform.py` |
| 记录夹具，CI 不访问外网 | TESTED | `backend/tests/fixtures/quotes_*.json` | `test_recorded_fixtures_failover_without_network` |
| Tushare/BaoStock 历史库 | BLOCKED | `BlockedHistoricalVendor` | 缺令牌或包即失败 |
| 持牌大陆行情与大陆主机实测 | BLOCKED | 无 | 海外结果不是大陆证据 |
| 涨跌幅、手数、竞价、盘后 | TESTED | `market_rules.py` | `test_phase1_market_rules.py` |
| ETF T+0、涨跌幅、手数、收盘竞价 | TESTED | `etf_settlement_t_plus`，`resolve_instrument_rule` | `test_etf_t0_limits_lots_and_closing_auction` |
| 新股无涨跌幅期间 | TESTED | `no_price_limit` | `test_new_listing_no_limit_and_2027_holidays` |
| 2027 休市日历 | TESTED | `HOLIDAY_CLOSURES_2027` | 同上 |
| 北交所盘后固定价格已启动 | BLOCKED | `post_close_unverified` | `test_phase1_market_rules.py` |
| 八策略族与能力标签 | TESTED | `algorithm_library.py`，手机看板 | `test_phase1_platform.py`，手机 UI 测试 |
| 策略族不静默回退 SMA | TESTED | `family_verification.py` | `test_families_do_not_silently_emit_sma_orders` |
| 微观结构 Level-2 | BLOCKED | `microstructure_research.py` | 缺合同即失败 |
| 统计套利空头腿 | TESTED | 标记 approximation | 家族核验 |
| 回测、排序、walk-forward、PBO、成本 | TESTED | `backtest.py`，`walk_forward.py`，`research_family_analysis.py` | 既有研究测试 |
| 卖出印花税与过户费 | TESTED | `FeeSchedule.calculate` | `test_sell_fees_include_stamp_duty_and_transfer_fee` |
| 研究准入不授予实盘 | TESTED | `paper_admission.py` | 既有准入测试 |
| 统一风险硬上限 | TESTED | `unified_risk_runtime.py` | 既有风险测试 |
| PAPER 账本 WAL、幂等、恢复 | TESTED | `paper_account_store.py` | `test_paper_account_store.py`，`test_replayed_fill_id_and_concurrent_session_writes` |
| 跌停、停牌、T+1、拒单、撤单、重启后卖出意图仍在 | TESTED | `exit_intent.py` | `test_exit_intent.py`，`test_exit_intent_survives_suspension_t1_reject_cancel_and_restart` |
| 签名策略包 | TESTED | `signed_strategy_package.py` | `test_phase1_platform.py` |
| BrokerAdapter 仅 PaperBroker | TESTED | `paper_broker.py` | `test_phase1_platform.py` |
| 策略、风险、研究不导入券商模块 | TESTED | 导入扫描 | `release/logs/security-scans.txt` |
| 实盘下单路径 | BLOCKED | `reject_live_order` | `test_phase1_platform.py` |
| 中国节点全日独立运行与盘中重启 | TESTED | `china_node.py` | `test_full_day_runs_offline_and_survives_restart` |
| 手机看板：行情、策略、信号、风险、现金、成交、持仓、订单、研究、通知补拉 | TESTED | `mobile/index.html`，Worker 只读接口 | 手机 UI 测试，Worker 测试 |
| 离线、错误、未连接状态 | TESTED | 看板横幅与面板错误 | 手机 UI 测试，服务工作线程测试 |
| 渲染值转义，无 innerHTML | TESTED | `createItem` | F5 XSS 测试 |
| 手机审批 | BLOCKED | `/api/approvals` 403 | Worker 测试 |
| 演示录像 | TESTED | `scripts/record_phase1_demo.mjs` | `release/phase1-demo.sha256` |
| 真实 iPhone 安装与推送 | NOT IMPLEMENTED | 文档说明 | 未在真机验证 |
| 中信建投 CSC / QMT 接入 | BLOCKED | Phase 3 边界 | 无实盘路径 |
| 合并 PR 或部署 Pages | BLOCKED | 本交付不执行 | 部署作业保持跳过 |

## 安全与依赖审计

命令与输出文件：

- `python3 -m pip_audit -r requirements-ci-py311.lock` → `release/logs/pip-audit.txt`，无已知漏洞
- `npm audit` → `release/logs/npm-audit.txt`。Worker 没有 npm 依赖和锁文件，审计无法运行
- 密钥、券商导入、实盘路径扫描 → `release/logs/security-scans.txt`，未发现匹配
- `python3 -m pip check` → `release/logs/pip-check.txt`
- `python3 -m compileall -q backend` → `release/logs/compileall.txt`

## 可复现测试日志

| 命令 | 日志 |
|---|---|
| `PYTHONPATH=backend:backend/tests python3 -W error::ResourceWarning -m unittest discover -s backend/tests` | `release/logs/backend-unittest.txt`，1311 tests OK |
| `python3 scripts/check_mobile_paper_safety.py` | `release/logs/mobile-safety.txt` |
| `node --test tests/mobile_pwa/worker.test.cjs` | `release/logs/worker-tests.txt`，5/5 |
| `PLAYWRIGHT_MODULE=/tmp/pwa-tests/node_modules/playwright node --test tests/mobile_pwa/mobile-ui.test.cjs` | `release/logs/mobile-ui.txt`，6/6 |
| `PLAYWRIGHT_MODULE=/tmp/pwa-tests/node_modules/playwright node --test tests/mobile_pwa/service-worker.test.cjs` | `release/logs/service-worker.txt`，10/10，0 skipped |

GitHub Actions 运行编号以最终提交的 CI 为准，写在交付说明中。

## 本地运行中国节点

```bash
PYTHONPATH=backend python3 - <<'PY'
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json, tempfile
from qiyun.china_node import run_china_node_day
from qiyun.public_quotes import PublicQuoteAdapter
from qiyun.signed_strategy_package import ChinaNodePackageStore, StrategyPackage, sign_package
secret = b"local-paper-key"
store = ChinaNodePackageStore({"china-1": secret})
unsigned = StrategyPackage("pkg-local", 1, "china-1", {"family": "trend_momentum"}, "")
store.accept(StrategyPackage("pkg-local", 1, "china-1", {"family": "trend_momentum"}, sign_package(unsigned, secret)))
quote = json.loads(Path("backend/tests/fixtures/quotes_sina.json").read_text())
root = Path(tempfile.mkdtemp())
result = run_china_node_day(root=root, session_date=date(2026, 12, 31), adapters=[PublicQuoteAdapter("sina_public_quote", lambda code: quote)], packages=store, code="600000", now=datetime(2026, 12, 31, 10, 0, tzinfo=timezone(timedelta(hours=8))))
print(result.label, result.cash, result.positions, result.live_permission)
PY
```

手机演示：

```bash
QIYUN_DEMO_PORT=8788 node scripts/phase1_local_demo.mjs
# 浏览器打开 http://127.0.0.1:8788/ ，地址填同一地址，密码 local-demo-password
node scripts/record_phase1_demo.mjs
```

演示数据全部标记 SIMULATED/PAPER。PAPER 后台未部署时，手机页显示未连接，不伪造账户。

## 演示录像

- `/opt/cursor/artifacts/phase1-mobile-demo.mp4`
- `/opt/cursor/artifacts/phase1-mobile-demo.webm`
- 哈希：`release/phase1-demo.sha256`
- MP4 SHA-256：`d2dbee7568b684c6e93bed150c8c385d5f69898fc13c493ba14670c3b00d2a0d`
- WebM SHA-256：`de0e0ac9296cce99af28f516e695bd6b8fdb334775b5ccc3f0d152fa056ba483`
- 视口 393×852，时长约 71 秒。录像在 Chromium 中完成，不是真实 iPhone Safari。
- 录像按页面顺序平滑滚动，每个视图停留约 3 至 6 秒。离线状态带字幕“模拟离线 / SIMULATED offline”，订单错误带字幕“模拟错误 / SIMULATED error”。重新登录时不再整页刷新，因此不会闪回未登录页面。
- 检查命令：`ffmpeg -i /opt/cursor/artifacts/phase1-mobile-demo.mp4 -vf freezedetect=n=0.003:d=7 -an -f null -`。该阈值下没有超过 7 秒的冻结段。
- 竞态修复一：看板测试曾在行情面板出现后立刻断言，风险用量 `10%` 尚未渲染。现在等到各看板面板都渲染完成后再断言，断言内容不变。
- 竞态修复二：旧后台 404 测试曾在退出按钮出现后立刻读取持仓，面板仍显示“尚未读取持仓”。现在等到每个面板都显示错误或数据后再断言，断言仍要求“面板暂不可用”。
- 压力复跑日志：`release/logs/mobile-stress.txt`。

## iPhone 安装

用 Safari 打开 HTTPS 页面，点分享，再点“添加到主屏幕”。本报告编写时没有在真实 iPhone 上完成安装、离线或通知验证，状态为 NOT VERIFIED。

## 外部阻塞

- 中信建投（CSC，95587）API、QMT/miniQMT：Phase 3，当前无接入。
- 持牌大陆行情、Tushare 令牌、BaoStock 运行环境。
- 大陆主机与交易所级时钟。
- 真实 iPhone 送达与 ntfy 生产配置。
- 生产身份、KMS/HSM、多主机高可用。
- 北交所盘后固定价格的施行日期尚未由交易所通知确认。

## Phase 2 PAPER 验证计划

至少连续 5 个交易日，分开记录：

1. 可用性：交易时段内行情与 PAPER 服务可用分钟比例。
2. 完整性：预期证券与交易日面板的缺失、重复。
3. 正确性：涨跌幅、手数、T+1、费用、卖出意图重试与账本对账。
4. 延迟：交易所时间戳与接收时间戳之差，以及信号到 PAPER 记录的延迟。

任一项失败都不得写成可实盘。

## 最终 Phase 1 批次

本批次在 `0112da9` 之后继续同一分支。PAPER-only，`live_permission=false`，手机审批保持 403 `mobile_approvals_disabled`。未合并，未部署。

| 需求 | 状态 | 证据 |
|---|---|---|
| Service Worker 在 `online` 与 `visibilitychange` 后由页面自动检查更新 | TESTED | `mobile/index.html` 的 `checkForUpdates()`；`tests/mobile_pwa/service-worker.test.cjs` 不再由测试调用 `registration.update()` |
| 中国节点连续 PAPER 引擎：行情、信号、风险、仓位、分配、订单、部分成交、撤单、账本 | TESTED | `backend/qiyun/paper_engine.py`，`backend/tests/test_paper_engine.py` |
| 卖出意图在阻断、拒单、撤单后保留并重试 | TESTED | 复用 `exit_intent.py`；引擎快照含 ACTIVE/COMPLETED 意图 |
| 行情断开重连、重复/迟到成交、重启恢复、对账告警 | TESTED | `test_paper_engine.py` |
| 手机四模块：行情、账户风险、策略、交易 | TESTED | `mobile/index.html`，`scripts/phase1_paper_server.py`，`tests/mobile_pwa/paper-engine-ui.test.cjs` |
| 看板数值来自后台轮询，含离线与恢复 | TESTED | 同上 |
| 北交所盘后未核验规则保持 BLOCKED | TESTED | `post_close_unverified`，`test_phase1_market_rules.py` |
| 缺失 ETF 涨跌幅或结算周期时失败关闭 | TESTED | `market_rules.py`，`full_market_screen.py` |
| 动态演示录像 | TESTED | 本地 `/opt/cursor/artifacts/phase1_paper_engine_live_demo.mp4`，时长 58 秒，Chromium iPhone 视口，不是真实 iPhone。CI 工作流 `.github/workflows/phase1-demo-video.yml` 在最终提交上重新录制并上传 artifact |
| 真实 iPhone | NOT IMPLEMENTED | 未在真机验证 |
| 合并或部署 | BLOCKED | 部署作业保持手动且跳过 |

本地引擎演示：

```bash
QIYUN_DEMO_PORT=8788 python3 scripts/phase1_paper_server.py
# 浏览器打开 http://127.0.0.1:8788/ ，地址填同一地址，密码 local-demo-password
```

本地录像哈希：

- MP4 SHA-256：`1bc7cf049dc1cddacf067a457ec7634333ad1f683663dd036564b935544efc71`
- WebM SHA-256：`df0c30d75a3e5ce9d80d3bbb647c0d00972c51aafa26c1a3d8c17d8ff116c80e`
- 视口 393×852，Chromium，不是真实 iPhone Safari
- 画面含 SIMULATED/PAPER 标签、K 线自动更新、净值曲线、八个策略族、部分成交、撤单、退出意图、通知、离线与恢复

本轮本地测试：

- 后端 1316 tests OK，`release/logs/backend-unittest.txt`
- Worker 5/5，`release/logs/worker-tests.txt`
- 手机 UI 6/6，`release/logs/mobile-ui.txt`
- Service Worker 11/11，0 skipped，`release/logs/service-worker.txt`
- PAPER 引擎 UI 1/1，`release/logs/paper-engine-ui.txt`

## GitHub Actions（提交 `1a691e6`）

`61bfa98` 的演示工作流缺少 numpy，服务工作线程测试也有竞态。`69b0559` 补上依赖后，部署工作流里的服务工作线程套件仍偶发失败：新 worker 停在 waiting，页面控制器仍是旧缓存。`1a691e6` 在自动更新检查后通知 waiting worker skip waiting。该提交上的工作流全部完成：

| 工作流 | 结论 | 链接 |
|---|---|---|
| Qiyun full acceptance | success | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870063 |
| Qiyun static code audit | success | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870027 |
| Cloudflare mobile backend validation | success | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870104 |
| Mobile PWA cache tests | success | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870080 |
| Deploy free mobile PWA | success，deploy 作业 skipped | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870161 |
| Phase 1 PAPER demo video | success | https://github.com/Jak810/a-share-quant-system/actions/runs/52982870119 |

CI 录像 artifact：https://github.com/Jak810/a-share-quant-system/actions/runs/52982870119/artifacts/18337072032

下载后的 MP4 SHA-256 与 CI 日志一致：`c7f60c05b1fe4d589adfff93a2912b56d28c7fa5c3ae506de89865fbd05f7363`。WebM：`9db146f9fa027130eb5edef1782d05556ba0a90f3195d9d53ae2c3fbee003a2f`。时长 58 秒。该哈希与本地录像哈希不同，因为 CI 重新录制了一次实时 PAPER 引擎画面。录像在 Chromium iPhone 视口完成，不是真实 iPhone。

本报告提交会再次触发 CI。报告提交号与该提交上的 artifact 以交付说明为准。

## 提交

`1a691e6a6a0236a4d42d18d34288f5c668b3c25c` 是功能与 CI 修复提交。随后的报告提交号在推送后写入交付说明。

## 手机终端升级

本轮把手机看板升级为 iPhone 视口下的 PAPER 交易终端。`live_permission=false`。不连接券商，不发送真实订单。手机审批保持 403 `mobile_approvals_disabled`。未合并，未部署。录像在 Chromium 的 393×852 视口完成，不是真实 iPhone。

界面使用深色行情终端布局、底部模块栏、安全区和 44 像素触控目标。A 股约定为红涨绿跌。价格使用等宽数字。`prefers-reduced-motion` 时关闭闪烁和过渡。K 线由引擎分钟线聚合为 1m、5m、15m、1h、1D，支持缩放、拖动和十字光标 OHLC 读数，并叠加均线与成交量。图表为页面内 canvas，没有引入第三方图表库。

### 数据流

| 模块 | 持久化 | API | 界面 |
|---|---|---|---|
| 行情与K线 | `engine.sqlite` 的 `bars` | `/api/dashboard` 的 `quotes` 与 `terminal.bars`，`/api/market` | `#market`、`#kline`、`#chart-readout`、`#engine-clock` |
| 账户与持仓 | `meta` 现金与批次、`fills` | `/api/dashboard` 的 `terminal.account` 与 `terminal.positions`，`/api/cash`，`/api/positions` | `#account-summary`、`#positions`、`#position-detail`、`#allocation` |
| 风险 | `equity` 回撤、风险政策上限 | `/api/dashboard` 的 `terminal.limit_utilisation` 与 `drawdown_curve`，`/api/risk` | `#risk-gauges`、`#drawdown-curve`、`#risk` |
| 策略 | `strategies` | `/api/strategies`，`/api/dashboard` 的 `strategies` | `#strategies`、`#strategy-detail` |
| 交易 | `orders`、`order_events`、`fills`、`exits.sqlite` | `/api/orders`，`/api/dashboard` 的 `terminal.order_timelines` 与 `terminal.exit_retries` | `#orders`、`#order-timeline`、`#exits`、`#exit-retries` |

自动测试 `tests/mobile_pwa/paper-engine-dataflow.test.cjs` 会暂停引擎、单步推进，并核对界面上的价格、步进、成交、撤单、退出重试、持仓和策略回测与当时的 API 响应一致。证据写在 `release/logs/ui-dataflow.txt` 与 `release/logs/ui-dataflow.json`。同一测试覆盖加载中、陈旧行情、断线重连、离线、后台 500 和损坏的 dashboard 响应。

### 重复订单缺陷

`4cdbe5c` 的演示录像约 00:25，策略模块显示 `ValueError: 重复订单ID，拒绝回测`。原因是 `strategy_families._order` 只用日历日期生成订单号。同一交易日的多根盘中 K 线会得到相同订单号，`EventBacktester` 拒绝回测。修复后订单号包含到微秒的时间戳。回归测试：`test_same_day_intraday_signals_keep_unique_order_ids`。

订单号唯一之后，回测会继续处理同一天的多根盘中 K 线。退出重试编号原先也只含日期，第二次重试会触发 `订单标识已存在，拒绝重复订单`。`backtest.py` 的 halt、limit、t1、try 和部分成交编号改为完整时间戳。回归测试：`test_intraday_exit_retries_do_not_reuse_attempt_ids`。真实错误仍显示在策略面板，没有吞掉。

CI 录像里 T+1 退出阻断仍会在同一秒复用 `block-{intent}-{HHMMSS}`，第二次提交触发 `订单标识已存在，拒绝重复订单`。PAPER 引擎的阻断、重试、买卖单、退出意图和告警编号改为持久化单调序号，阻断编号同时保留微秒时间戳。同一逻辑成交仍使用 `fill-{order_id}`，重复成交不会重复入账。回测的 halt、limit、t1、try 和部分成交编号追加本次运行内的序号。策略订单号在同一微秒时间戳后再追加序号。回归测试：`test_same_second_exit_blocks_do_not_reuse_order_ids`、`test_same_timestamp_strategy_orders_get_distinct_sequence_ids`。重复编号错误仍会写入告警，修复去掉的是碰撞本身。

### 暴露上限

PAPER 账本曾把总暴露做到接近 100%，而界面显示的上限是 50%。`size_long_quantity` 只按这一笔订单计算 50% 空间，没有扣掉已有持仓；同一步里的后续买单也看不到前一笔成交。现在买单在下单前按当前持仓和最新价计算总暴露和单票权重。会突破 50% 总暴露或 25% 单票上限的买单记为 `REJECTED`，原因写入订单时间线的 `RISK_CHECK`。界面限额与这次检查使用同一组数字：总暴露 0.50，单票 0.25。没有放宽上限。回归测试：`test_buy_that_would_breach_exposure_limit_is_rejected`。

### 本轮本地测试

- 后端 1321 tests OK
- Worker 5/5
- 手机 UI 6/6
- Service Worker 11/11
- PAPER 引擎 UI 2/2
- 数据流与故障状态 3/3

本地预录时长 164.76 秒，Chromium 393×852 视口。录像包含设置页诊断、按钮与滚轮缩放、拖动到更早K线、结构化十字光标、周期切换、配置环图、风险限额拒单、撤单，以及完成后的退出重试。CI 录像与截图以最终提交上的 Phase 1 PAPER demo video 工作流为准。

### 手机终端视觉

`mobile/index.html` 按参考终端的版式重做，数值仍来自 PAPER 引擎。页眉为 QIYUN QUANT TERMINAL 和 PAPER · SIMULATED 标记。四个模块使用 MARKET、PORTFOLIO & RISK、STRATEGIES、ORDER LIFECYCLE 标题，底栏为 Market / Portfolio / Strategies / Trading。行情页显示所选代码的最新价、涨跌、开高低量和时钟。K 线保留蜡烛，并叠加 MA5 与 MA10；新K线到达时用 requestAnimationFrame 过渡最后一根，避免整图闪烁。十字光标改为结构化开高低收浮层。成交量图只画所选标的，并标明后台未提供市场宽度；自选上涨下跌只统计当前返回的报价。账户页显示净清算、当日盈亏、配置环图和风险用量条。策略卡显示格式化净收益和胜率，八类策略名称及能力状态使用中文展示（独立算法、近似实现、仅做多近似、数据未接入）。订单卡显示中文成交状态与创建→风控→提交→成交进度；时间线用 HH:MM:SS，并将已识别的风险/交易阻断原因转换为可读说明。服务状态、版本信息、审批关闭说明、引擎步进和加载状态移到设置页。默认红涨绿跌，设置里可切换。引擎、数据流、50% / 25% 限额和 PAPER 限制没有改。
