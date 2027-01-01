# 中国侧 PAPER 节点部署准备

## 当前状态与边界

仓库已提供 systemd 服务模板，但**尚未部署到任何中国大陆主机**。运行节点必须由项目所有者提供/开通；本仓库不能代替购买云主机、完成实名/备案或配置主机账户。

此节点只运行合成行情 PAPER 引擎和只读数据同步，不连接中信建投，不获取真实行情，不发送真实委托。默认服务仅监听 `127.0.0.1:8788`，不应对公网开放。Cloudflare Worker/PWA 仍是独立的手机展示端。

## 运行要求

- 中国大陆 Linux 主机，支持 systemd，建议使用受支持的 Python 3.11 环境。
- 持久化本地磁盘；禁止把状态目录放在 `/tmp`、容器临时层或无持久卷的文件系统。
- 出站 HTTPS 可访问 Cloudflare Worker；无需开放入站公网端口。
- 为 `qiyun` 服务账户建立目录：`/var/lib/qiyun/paper-engine`、`/var/log/qiyun`。
- 将代码部署到 `/opt/qiyun/a-share-quant-system`，并安装仓库锁定依赖。

## 一次性安装（管理员执行）

以下示例假定代码已部署到上述目录，且系统已有 Python 3.11：

```bash
sudo useradd --system --home /var/lib/qiyun --shell /usr/sbin/nologin qiyun
sudo install -d -o qiyun -g qiyun -m 0700 /var/lib/qiyun/paper-engine
sudo install -d -o qiyun -g qiyun -m 0750 /var/log/qiyun
sudo install -d -o root -g root -m 0700 /etc/qiyun/credentials

cd /opt/qiyun/a-share-quant-system
sudo python3 -m venv /opt/qiyun/venv
sudo /opt/qiyun/venv/bin/pip install -r requirements-ci-py311.lock
```

如主机 Python 不是 3.11.18，应先按项目 CI 锁定版本准备运行时；不要直接忽略版本差异。

## 安全注入凭证

从受控管理渠道分别取得当前 staging 的手机后台密码和 `QIYUN_STAGING_PAPER_DATA_KEY`。不要把密钥发到聊天、写进仓库、写进命令行参数或 shell 历史。

将两个独立凭证文件放入：
- `/etc/qiyun/credentials/mobile-password`
- `/etc/qiyun/credentials/paper-data-key`

管理员创建文件后设置 `root:root` 所有者和 `0600` 权限。systemd 通过 `LoadCredential` 在运行时把它们注入服务；同步脚本只读取凭证文件，不会把密码或数据密钥写入日志。若 staging 密钥轮换，必须同步更新主机凭证文件。

## 安装和启动服务

```bash
sudo cp deploy/systemd/qiyun-paper-engine.service /etc/systemd/system/
sudo cp deploy/systemd/qiyun-paper-sync.service /etc/systemd/system/
sudo cp deploy/systemd/qiyun-paper-sync.timer /etc/systemd/system/

# 服务使用固定的虚拟环境解释器
sudo sed -i 's#/usr/bin/python3#/opt/qiyun/venv/bin/python#g' /etc/systemd/system/qiyun-paper-engine.service
sudo sed -i 's#/usr/bin/python3#/opt/qiyun/venv/bin/python#g' /etc/systemd/system/qiyun-paper-sync.service

sudo systemctl daemon-reload
sudo systemctl enable --now qiyun-paper-engine.service
sudo systemctl enable --now qiyun-paper-sync.timer
```

同步定时器按 UTC 工作日 08:10 运行（即北京时间 16:10）。中国节假日无新快照时，同步器只会重传最近 90 个已持久化快照，云端按摘要幂等处理；它不会生成新交易日或伪造账户余额。

## 验收

```bash
sudo systemctl status qiyun-paper-engine.service
sudo systemctl list-timers qiyun-paper-sync.timer
sudo journalctl -u qiyun-paper-engine.service -n 100 --no-pager
sudo journalctl -u qiyun-paper-sync.service -n 100 --no-pager
sudo ls -l /var/lib/qiyun/paper-engine/
```

确认 `paper.sqlite` 已产生，并且账本内有真实运行生成的 PAPER 日终快照后，才会成功同步。若没有快照，脚本会失败并明确拒绝导出空包。同步成功日志只包含账户 ID、批次 ID、摘要和写入条数，不输出凭证。

## 上线前必须完成

1. 在中国节点实际安装并启动服务，确认 SQLite 文件在持久化磁盘。
2. 手工执行一次同步脚本，检查 Worker 返回的 `inserted_sessions` 和手机端快照。
3. 检查定时器、主机重启后的自动恢复、磁盘空间、备份和恢复演练。
4. 用真实授权的国内行情源和交易所正式日历替换合成数据前，手机端必须继续明确标记 `SIMULATED/PAPER`。
5. 本文档和服务模板不授予实盘权限；`live_permission` 仍为 false，审批仍关闭。

## Staging 端点

当前模板指向已部署的 staging Worker 和 PWA。生产环境部署时，必须先建立独立生产 Worker、D1、PWA 和密钥，再修改服务环境配置；严禁把 staging 账户数据同步到生产数据库。
