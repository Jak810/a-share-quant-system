# 免费手机端部署（PWA）

## 当前实现

- 纯静态 HTML/CSS/JavaScript，不需要 Node、Python 后端或付费托管。
- 通过 GitHub Pages 发布，目标地址：`https://jak810.github.io/a-share-quant-system/`。GitHub Pages workflow 将 `mobile/` 目录内容发布到站点根路径。
- 支持 Web App Manifest、Service Worker 离线缓存和 iPhone Safari“添加到主屏幕”。
- 不保存账户资料，不请求券商接口，不发送订单，也不展示伪造的行情/净值/持仓。
- 页面明确标示行情和策略接口尚未连接；PAPER 账本与 ntfy 通知代码已合并，但尚未部署为后台服务或配置真实推送。

## 启用 GitHub Pages

1. 在 GitHub 仓库打开 **Settings → Pages**。
2. 在 **Build and deployment → Source** 选择 **GitHub Actions**。
3. 将本分支变更合并到 `main` 后，`Deploy free mobile PWA` workflow 会自动构建并将 `mobile/` 目录内容发布到站点根路径。
4. 在 iPhone 用 Safari 打开部署地址，点分享按钮，再选“添加到主屏幕”。

GitHub Pages 对公开仓库的 GitHub Free 计划可免费使用。发布内容是公开网页，不得放入 API 密钥、账户资料、私人交易记录或任何秘密。

## 免费方案的边界

GitHub Pages 只托管静态文件，不能运行常驻 Python 服务，也不能持久化 SQLite 数据库。GitHub Actions runner 是临时环境，不能作为长期模拟盘数据库。后续如需持续运行 PAPER 服务，需要另行评估免费额度、休眠策略、外部持久化存储和备份；在没有经过恢复测试前，不把免费临时存储当作可靠账本。

## 后续接入门槛

后台接入前必须完成身份认证、HTTPS、CORS/CSRF 防护、密钥服务端保管、PAPER 与实盘隔离、持久卷和备份恢复测试。真实券商连接与实盘下单保持关闭。
