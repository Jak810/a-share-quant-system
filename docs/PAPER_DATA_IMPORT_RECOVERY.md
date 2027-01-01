# PAPER 数据安全导入与恢复

本功能只操作 PAPER 模拟账户，不接受券商凭据，不包含实盘下单能力。

## 部署前置条件
1. 在 Cloudflare Worker Secrets 中设置 PAPER_DATA_KEY，使用独立随机值，至少 32 个字符；不要复用 MOBILE_PASSWORD 或券商密码。
2. 应用 D1 migration 0003_paper_import_recovery.sql，再部署 Worker。
3. 数据操作需要已登录的手机端会话，并同时提供 X-Qiyun-Data-Key。
4. 不要把密钥放进网页、Git、URL、工单或聊天。

## 数据包格式
JSON 必须包含 schema_version=1、environment=PAPER、batch_id、account、sessions、payload_sha256。account 包含 account_id、initial_cash、created_at。每条 session 包含 session_date、cash、market_value、total_asset、realized_pnl、unrealized_pnl、positions 数组、data_sha256、calendar_sha256、data_source、calendar_source。

payload_sha256 是对 schema_version、environment、account、sessions 进行递归键名排序后计算的 SHA-256；batch_id 不参与摘要。示例仅说明格式，不是可直接导入的账户数据。正式导入必须来自可追溯的 PAPER 账本导出，不得用示例金额伪装真实账户快照。batch_id 长度为 8–80 个字母、数字、下划线或连字符。每个交易日只能有一条快照；最多 90 条（与手机端最近 90 个交易日查询窗口保持一致）。资产总额必须等于现金加市值，误差不超过 0.02。

## 接口
所有接口均需先通过 POST /api/login 获取 Bearer token，并发送 X-Qiyun-Request: 1、正确的页面 Origin 和 X-Qiyun-Data-Key。

- POST /api/import：校验摘要和字段后，以 D1 batch 原子写入。重复 batch 且摘要一致时幂等返回；相同 batch ID 不同内容或账户已存在时拒绝，不覆盖。
- POST /api/backup?account_id=...：生成并保存完整 PAPER 备份包，返回备份 JSON 和摘要。
- POST /api/restore：在目标账户不存在的空白/隔离环境中校验备份包并恢复。若账户已存在则拒绝，不覆盖或合并现有数据。

## 验收步骤
1. 在隔离测试 D1 中导入专用 paper-test 测试账户。
2. 重复提交同一 batch，确认第二次返回 idempotent=true 且记录数不变。
3. 修改任意金额但保留旧摘要，确认返回 payload_digest_mismatch，数据库内容不变。
4. 对测试账户生成备份，保存完整响应包及 SHA-256。
5. 在另一套空白隔离 D1 中恢复该包，逐字段比对账户与全部快照。
6. 再次恢复相同包，确认因账户已存在而返回冲突，不覆盖现有数据。
7. 确认手机端概览能读取测试账户快照。只有完成以上步骤后，才可将数据恢复验收标记为通过。

当前 Worker 不提供从真实券商账户自动抓取或导入数据的能力。正式模拟账户数据必须由可信的本地 PAPER 账本导出流程产生。


## 本地账本导出（已提供离线命令）

仓库提供 `scripts/export_paper_package.py`，从已经存在的 `SQLitePaperAccount` 账本中导出符合上述 Worker schema 的 JSON 包。示例：

```bash
PYTHONPATH=backend python scripts/export_paper_package.py \
  --db /var/lib/qiyun/paper.sqlite \
  --account-id china-paper \
  --output /var/lib/qiyun/export/paper-package.json
```

命令只读现有账户和最多最近 90 条已持久化日终快照；没有快照时明确失败，不会创建虚假余额或补造交易日。旧版本固定 `aaaa...` / `bbbb...` 摘要或旧来源标记的快照也会被拒绝导出，必须重新生成具有可追溯摘要的新快照。输出采用临时文件后原子替换，文件权限限制为仅所有者可读写（0600），并打印 batch ID 与摘要供审计。JSON 文件包含账户财务数据，应通过受保护的运维通道传输。

当前命令是离线导出，不会自动上传 Cloudflare，也不会读取或保存 `PAPER_DATA_KEY`、手机密码或任何券商凭证。自动同步必须在中国 PAPER 运行节点上实现，并从节点密钥管理设施读取独立的数据密钥；禁止把密钥嵌入 PWA、仓库、命令行参数或日志。

## 数据来源标识的边界

当前 PaperEngine 使用生成式合成行情驱动 PAPER 测试。它会对实际参与日终快照的本地 bar 记录计算 SHA-256，并对当前阶段的规则交易日历计算摘要；来源明确标记为 `SIMULATED_SYNTHETIC_BARS` 和 `PHASE1_RULE_CALENDAR_NOT_EXCHANGE_CERTIFIED`。这些摘要证明导出内容的内部一致性，不代表授权行情、交易所官方交易日历或真实市场数据认证。接入经授权的国内行情与正式交易日历后，必须替换来源标识和证据采集器，再允许将数据标为正式市场数据。



### 节点侧自动上传命令

仓库提供 `scripts/sync_paper_package.py`。它从本地 SQLite 账本生成数据包，向 Worker 登录取得短期会话，再调用 `/api/sync`。密码和数据密钥只从进程环境读取，不写入命令行参数或输出：

```bash
export QIYUN_PAPER_API_URL="https://qiyun-mobile-api-staging.<workers-subdomain>.workers.dev"
export QIYUN_PAPER_ORIGIN="https://staging.qiyun-mobile-staging.pages.dev"
export QIYUN_MOBILE_PASSWORD="<独立的PAPER手机后台密码>"
export QIYUN_PAPER_DATA_KEY="<独立的PAPER_DATA_KEY>"
PYTHONPATH=backend python scripts/sync_paper_package.py \
  --db /var/lib/qiyun/paper.sqlite --account-id china-paper
```

实际运行前必须在中国 PAPER 节点安全地注入上述环境变量；不要把真实值写入 shell 历史、服务单元明文或仓库。建议由 systemd credentials、受限 secret file 或等效密钥管理方式提供。脚本只同步已有日终快照；没有已持久化快照会失败，不会凭空造数。

## 增量同步接口约束

持续运行的 PAPER 节点应使用 `POST /api/sync`，而不是反复调用一次性 `/api/import`。每次导出最近最多 90 条日终快照，包内可包含云端已有的重叠日期；Worker 会逐条比对已有快照摘要，只追加严格更新的交易日。重复批次不会重复写入。账户创建元数据变化、历史快照内容变化、乱序追加，以及同步包未包含云端最新日期锚点时均拒绝同步。该锚点可防止同步中断超过本地最近 90 条快照窗口后直接跳过云端历史。当前协议不独立判断锚点之后是否漏掉交易日；这部分仍依赖中国节点的连续账本与交易日历校验，正式行情接入时应将交易日历明细纳入可验证数据包。

同步调用必须在受控的中国 PAPER 节点上完成：先以手机后台密码获取短期 Bearer 会话，再通过 TLS 调用 Worker，并从节点侧密钥管理设施读取独立的 PAPER_DATA_KEY。不得从浏览器 PWA 调用该接口，也不得把数据密钥写入页面、Git 或日志。当前仍需为中国节点配置持久化运行目录、进程守护、密钥管理和网络可达性；Cloudflare Worker 不负责运行 PaperEngine。
