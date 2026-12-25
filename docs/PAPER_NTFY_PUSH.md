# PAPER 手机推送（ntfy）

当前版本提供通知发送适配器，不代表已经完成手机端实推或持续运行的模拟盘。

## 安全边界

- 仅支持 HTTPS；不允许 URL 内嵌用户名/密码、查询参数或片段。
- 使用 POST；自动重定向被禁用，避免 Authorization 凭据转发。
- topic 仅允许 1–64 位字母、数字、下划线和连字符。
- token 只从运行环境读取，不写入仓库、SQLite、通知正文或日志。
- 消息上限 4096 UTF-8 字节，标题上限 128 字节，优先级限定 1–5。
- 本模块只发送通知，不具备券商连接或下单能力。

## 环境变量

在受控运行环境中设置：

- `QIYUN_NTFY_TOPIC`：topic 名称（必填）。注意：ntfy.sh 的 topic 默认可被任何知道名称的人订阅/发布；topic 名称不是密码。敏感通知应配置 ntfy 访问控制或使用自托管实例。
- `QIYUN_NTFY_TOKEN`：ntfy 访问 token（可选；私有 topic 应配置访问控制）。
- `QIYUN_NTFY_BASE_URL`：HTTPS 服务地址，默认 `https://ntfy.sh`。

不要将 token 放入 GitHub workflow YAML、仓库文件、命令行参数或 issue。应使用运行环境的 secret store 注入。

## 使用

```python
from qiyun.ntfy_notifier import NtfyPushNotifier

notifier = NtfyPushNotifier.from_env()
receipt = notifier.send("PAPER账户日终摘要", title="启运量化", priority=3)
```

iPhone 安装 ntfy 客户端并订阅相同 topic。首次真实推送必须由用户配置 topic/token 后执行；CI 只使用 fake transport，不向公网发送消息。

## 未完成事项

- 尚无持久化 forward PAPER 日程调度器。
- 尚无手机端真实推送验收证据。
- GitHub Actions runner 是临时环境，不能把 runner 本地 SQLite 当作持久账本。
- 后续模拟盘必须先确定受控持久化存储、幂等日线处理、交易日历、可信停牌/涨跌停标记和公司行为来源，再接入每日调度。
