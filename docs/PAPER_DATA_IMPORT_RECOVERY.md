# PAPER 数据安全导入与恢复

本功能只操作 PAPER 模拟账户，不接受券商凭据，不包含实盘下单能力。

## 部署前置条件
1. 在 Cloudflare Worker Secrets 中设置 PAPER_DATA_KEY，使用独立随机值，至少 32 个字符；不要复用 MOBILE_PASSWORD 或券商密码。
2. 应用 D1 migration 0003_paper_import_recovery.sql，再部署 Worker。
3. 数据操作需要已登录的手机端会话，并同时提供 X-Qiyun-Data-Key。
4. 不要把密钥放进网页、Git、URL、工单或聊天。

## 数据包格式
JSON 必须包含 schema_version=1、environment=PAPER、batch_id、account、sessions、payload_sha256。account 包含 account_id、initial_cash、created_at。每条 session 包含 session_date、cash、market_value、total_asset、realized_pnl、unrealized_pnl、positions 数组、data_sha256、calendar_sha256。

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
