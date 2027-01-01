# 免费手机后台方案（Cloudflare Workers + D1）

## 目标与边界

本方案把现有 GitHub Pages PWA 保留为手机界面，增加独立 API 和持久化数据库。第一阶段仅提供 PAPER 账户只读展示；不连接券商、不创建真实订单、不开放实盘。数据库为空时 API 明确返回 `connected:false`，页面必须显示“未连接”，不得填充示例净值或持仓。

## 为什么选 Cloudflare

Workers/D1 免费层存在请求、CPU、存储和行读写配额；额度可能调整，超限时服务可能拒绝请求。因此这不是 SLA，也不能承诺生产级可用性。部署前应以 Cloudflare 官方当前文档为准：

- https://developers.cloudflare.com/workers/platform/limits/
- https://developers.cloudflare.com/d1/platform/pricing/
- https://developers.cloudflare.com/d1/platform/limits/
- https://developers.cloudflare.com/workers/configuration/cron-triggers/

## 当前代码

- `cloudflare/worker/src/index.js`：健康检查、密码登录、短期 Bearer 会话令牌、登出、只读账户概览和日净值历史。
- `cloudflare/worker/migrations/`：D1 schema migrations，必须按顺序执行。
- `cloudflare/worker/wrangler.toml`：部署配置，D1 database ID 已填入 PR 分支。
- API 只允许指定 Pages Origin，并要求自定义请求头；会话令牌只保存在页面内存中，不写入 localStorage/sessionStorage；刷新后需重新登录。
- 登录密码只作为 Cloudflare Worker Secret 配置，不得写入仓库或网页。
- 登录尝试按 Cloudflare 提供的客户端 IP 摘要计数：每个 IP 在 15 分钟窗口最多 5 次，超限返回 429；成功登录后清除该 IP 的失败/尝试计数。IP 原文不写入数据库。
- 密码摘要比较采用固定长度摘要的逐字符常量时间比较。配置密码至少 12 个字符；缺失或过短时登录关闭。
- Bearer token 有效期 8 小时；过期 session 在新登录时清理。
- 手机端已增加 Worker 登录表单和只读概览请求：Worker 地址仅接受 HTTPS 的 `workers.dev` 域名，密码只用于登录请求，令牌仅存页面内存。Python SQLite PAPER 账本尚未同步到 D1，也没有每日调度或数据供应商接入。因此本 PR 合并后也不代表后台已经上线。

## 部署前必须由账户所有者完成

1. 在 Cloudflare 创建 D1 数据库 `qiyun-paper`，确认 ID 与 `wrangler.toml` 一致。
2. 按顺序执行 `migrations/` 下全部 SQL migration。
3. 配置 Worker Secret `MOBILE_PASSWORD`（至少 12 字符的强随机密码），并设置 `APP_ORIGIN=https://jak810.github.io`。
4. 配置 Cloudflare 侧额外速率限制作为纵深防御；应用层限制不能替代边缘防护。
5. 部署 Worker，记录其 HTTPS URL。不要把密码、Cloudflare API Token 或任何交易账户信息发到聊天或提交到 Git。
6. 完成真实部署后的登录、登出、锁定、跨域拒绝、未授权访问、会话过期、数据读回、备份恢复测试后，才可接入手机端。不要在完成账户数据导入和恢复演练前用它保存正式模拟盘账本。

## 后续工作

- 在真实 Worker 部署后完成 iPhone Safari 登录/登出和 CORS 联调；令牌只在运行内存中保存。
- 编写 Python PAPER 日终任务，把经过验证的市场数据、交易日历摘要、成交与净值以幂等方式写入 D1；写入必须使用独立机器凭据，不得复用浏览器登录密码。
- 设计内部写入接口、签名/重放保护、审计记录和备份导出。
- 完成真实部署、空库验证、认证和恢复测试后，才可将页面状态改为“后台已连接”。

## 不承诺的能力

Cloudflare Workers 运行 JavaScript/兼容运行时，不是常驻 Python 主机；D1 也不是用户现有 SQLite 文件的自动同步目标。免费层不提供生产 SLA。真实 A 股行情许可、稳定定时运行、免费配额耗尽保护、灾难恢复和服务可用性仍需实测。实盘与券商接口继续关闭。


## GitHub Actions 一键部署（手动确认）

仓库新增工作流 `.github/workflows/deploy-cloudflare-mobile-backend.yml`。它默认不会自动部署，必须在 Actions 中手动运行并将确认项选为 `yes`。执行顺序是先应用 D1 migrations，再部署 Worker。

首次运行前，在 GitHub 仓库 Settings → Secrets and variables → Actions → New repository secret 添加：

- `CLOUDFLARE_API_TOKEN`：Cloudflare API Token。先在 Cloudflare Dashboard → Workers & Pages 创建一个名为 `qiyun-mobile-api` 的临时 Hello World Worker 并部署一次（这是为了避免给自动化 Token 过宽的“创建 Worker”权限）。然后创建自定义 API Token，授权范围尽量限制为该 Worker 的 Workers Editor，以及该账户的 D1 Edit；不要授予整个账户的 Workers Admin。若 Cloudflare 当前界面无法将 Worker Editor 限定到单个 Worker，则先暂停，不要改用全账户 Admin，联系我再调整部署方案。
- `CLOUDFLARE_ACCOUNT_ID`：Cloudflare Account ID（不是 D1 Database ID）。

不要把 Token 发到聊天、Issue、PR 或代码文件中。部署工作流不会要求 GitHub 保存 PAPER 登录密码；Worker 部署后，应在 Cloudflare Dashboard 的 Worker Settings → Variables and Secrets 中单独添加 Secret `MOBILE_PASSWORD`（至少 12 位强随机密码），并确认普通变量 `APP_ORIGIN` 为 `https://jak810.github.io`。

工作流使用固定版本 Wrangler 4.177.0。首次部署前需先在 Dashboard 创建同名 `qiyun-mobile-api` Worker；官方权限模型下，新建 Worker 需要 Workers 产品级 Admin，而部署已有 Worker 只需该 Worker 的 Editor，因此先创建再给 CI 最小权限。D1 migration 需要 D1 Edit。工作流只部署只读 PAPER API 和表结构，不导入账户数据，不启动定时任务，也不接券商。完成后仍须执行健康检查、Safari 登录/登出、限速、CORS、未授权访问及恢复演练；在此之前页面不得视为已连接。


## 独立 PAPER staging 环境（与生产资源隔离）

仓库另提供 `.github/workflows/deploy-paper-staging.yml`。它只允许手动触发，并要求输入 `confirm_staging=yes`。工作流会幂等创建/复用独立 Cloudflare D1 数据库 `qiyun-paper-staging` 和 Pages 项目 `qiyun-mobile-staging`，部署独立 Worker `qiyun-mobile-api-staging`，应用全部 D1 migrations，部署手机 PWA 预览版，并执行健康、CORS、未认证访问和 PAPER-only 检查。它不读取或修改生产 D1，不部署生产 Worker，也不启用实盘或审批。

### 首次运行前的 GitHub 配置

在仓库 Settings → Secrets and variables → Actions 中配置以下 **staging 专用** secrets：

- `CLOUDFLARE_STAGING_API_TOKEN`：Cloudflare API Token，需具备该账户的 D1 Edit、Workers Scripts Edit、Pages Edit，以及读取 Workers 子域名所需的只读权限。不要复用生产 token；不要授予不必要的账户管理员权限。
- `CLOUDFLARE_ACCOUNT_ID`：Cloudflare Account ID。
- `QIYUN_STAGING_MOBILE_PASSWORD`：至少 24 个字符的独立随机密码。
- `QIYUN_STAGING_PAPER_DATA_KEY`：至少 32 个字符的独立随机密钥。

密码和密钥只放在 GitHub Secrets，绝不能发到聊天或提交到仓库。首次运行时，工作流会创建独立 D1 和 Pages 项目；若 Cloudflare 账户策略禁止自动创建资源，应按工作流日志提示授予最小必要权限后重试，不要改用生产资源。

### 运行与验收

1. 打开 GitHub Actions → **Provision and deploy isolated PAPER staging**。
2. 选择包含该工作流的分支（当前 PR #34 分支），输入 `yes` 后手动运行。
3. 必须等部署和自动安全检查全部通过；工作流摘要会给出 staging 手机预览地址和 Worker URL。
4. 在 iPhone Safari 打开 staging 手机预览，填入摘要中的 Worker URL 和 staging 密码，验证登录、退出、空库状态、数据读取、断网/恢复与安装到主屏幕。
5. 只有完成真实 iPhone 验收及数据备份/恢复演练后，才可评估是否进入正式环境。

注意：staging 初始 D1 是空库，不会凭空生成真实行情或模拟账户数据；页面应显示未连接/无数据，而不是伪造净值。Cloudflare 免费额度不构成 SLA。当前部署仍是 PAPER 只读展示，不代表交易系统已具备真实行情、券商接入或实盘能力。
