# 免费手机后台方案（Cloudflare Workers + D1）

## 目标与边界

本方案把现有 GitHub Pages PWA 保留为手机界面，增加独立 API 和持久化数据库。第一阶段仅提供 PAPER 账户只读展示；不连接券商、不创建真实订单、不开放实盘。数据库为空时 API 明确返回 `connected:false`，页面必须显示“未连接”，不得填充示例净值或持仓。

## 为什么选 Cloudflare

截至 2026-12-25，Cloudflare Workers 免费层公布额度为每日 100,000 次请求、单次请求 CPU 时间 10 ms；D1 免费层公布 5 GB 账户总存储、单库最大 500 MB，并有每日行读取/写入配额。Cron Triggers 可定时触发 Worker，但免费额度和限额可能调整。超限时服务可能拒绝请求，因此这不是 SLA，也不能承诺生产级可用性。

官方资料：
- https://developers.cloudflare.com/workers/platform/limits/
- https://developers.cloudflare.com/d1/platform/pricing/
- https://developers.cloudflare.com/d1/platform/limits/
- https://developers.cloudflare.com/workers/configuration/cron-triggers/

## 当前代码

- `cloudflare/worker/src/index.js`：Worker API，含健康检查、密码登录、短期 Bearer 会话令牌、登出、只读账户概览和日净值历史。登录成功后令牌由 API JSON 返回；前端尚未实现，因此目前没有可用的手机登录流程。
- `cloudflare/worker/migrations/0001_initial.sql`：D1 schema。
- `cloudflare/worker/wrangler.toml`：部署配置模板。必须先替换 D1 database ID。
- API 只允许指定 Pages Origin，并要求自定义请求头；会话令牌只保存在页面内存中，不写入 localStorage/sessionStorage；刷新后需重新登录。密码只作为 Cloudflare Worker Secret 配置，不得写入仓库或网页。
- `/health` 不含账户数据；`/api/overview`、`/api/sessions` 需要登录。
- 当前 API 是只读读模型。Python SQLite PAPER 账本尚未同步到 D1，尚无每日调度、数据供应商接入或手机端登录 UI。因此本 PR 合并后也不代表后台已经上线。

## 部署前必须由账户所有者完成

1. 注册/登录 Cloudflare 免费账户并启用 Workers、D1。
2. 创建 D1 数据库 `qiyun-paper`，将数据库 ID 填入 wrangler 配置。
3. 通过 Wrangler 或 Cloudflare Dashboard 执行 `migrations/0001_initial.sql`。
4. 配置 Worker Secret `MOBILE_PASSWORD`（强随机密码），并设置 `APP_ORIGIN=https://jak810.github.io`。
5. 部署 Worker，记录其 HTTPS URL。不要把密码、Cloudflare API Token 或任何交易账户信息发到聊天或提交到 Git。
6. 在部署前完成接口安全测试；启用 Cloudflare 侧登录尝试速率限制/防暴力破解规则，并验证规则确实生效。当前登录密码摘要比较尚未实现严格的常量时间比较，且没有应用层登录失败计数/封禁机制；在这些缺口补齐并复测前，不得公开部署或输入真实账户数据。不要在未完成账户数据导入和恢复演练前用它保存正式模拟盘账本。

## 后续工作

- 将手机端登录表单和 API 状态展示接入 Worker；登录密码只在登录请求中发送，API 返回短期 Bearer Token，前端仅在运行内存中保存令牌，服务端只持久化令牌摘要。
- 编写 Python PAPER 日终任务，把经过验证的市场数据、交易日历摘要、成交与净值以幂等方式写入 D1；服务端写入必须使用独立机器凭据，不得复用浏览器登录密码。
- 设计 Worker 内部写入接口、签名/重放保护、速率限制、审计记录和备份导出。
- 完成真实部署、空库验证、登录/登出、未授权访问拒绝、跨域拒绝、数据读回、重复日幂等、备份恢复测试后，才可将页面状态改为“后台已连接”。

## 不承诺的能力

Cloudflare Workers 运行 JavaScript/兼容运行时，不是常驻 Python 主机；D1 也不是用户现有 SQLite 文件的自动同步目标。免费层不提供这里所需的生产 SLA。真实 A 股行情许可、稳定定时运行、免费配额耗尽保护、灾难恢复和服务可用性仍需实测。实盘与券商接口继续关闭。
