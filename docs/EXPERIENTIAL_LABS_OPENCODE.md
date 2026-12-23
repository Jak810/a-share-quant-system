# Experiential Labs + OpenCode（可选开发工具）

本配置只为开发环境增加一个可选的 OpenCode 模型入口，不属于量化系统运行时依赖，不会连接行情、券商或交易执行模块。

## 配置内容

仓库根目录的 `opencode.json` 注册了自定义 provider：
- Provider：`explabs`
- Model：`gpt-6-luna`
- Base URL：`https://api.experientiallabs.ai/v1`
- Credential 环境变量：`EXPLABS_API_KEY`

配置文件只引用 `{env:EXPLABS_API_KEY}`，不含 API Key。**不要把密钥写入仓库、代码、聊天记录或截图。**

本配置采用 OpenCode 2.x 的 `providers` 格式；官方安装命令安装当前 2.x。若环境中已有 OpenCode 1.x，需先升级到 2.x，不能直接假设配置格式兼容。

## 不使用 Terminal 的启用方式

本分支已在 `.devcontainer/devcontainer.json` 配置 `postCreateCommand`，并添加安装脚本。Codespaces 重建容器时会自动安装 OpenCode CLI；安装过程不会读取或传输 API Key。

1. 先把 PR 合并到目标分支，或在 Codespaces 中切换到本分支。当前 PR 是 Draft，尚未合并。
2. 在 GitHub 网页打开 Settings → Codespaces，新增 Secret：
   - Name：`EXPLABS_API_KEY`
   - Value：粘贴你自己在 Experiential Labs 创建的 API Key
   - Repository access：只授权 `Jak810/a-share-quant-system`
   官方设置入口：https://github.com/settings/codespaces
3. 在 Codespaces 网页编辑器中打开 Command Palette，选择 `Codespaces: Rebuild Container`。重建会执行仓库中的安装脚本；不需要打开 Terminal 或输入命令。
4. 等待 Codespace 重建完成。若 GitHub 页面显示创建日志或错误，请把错误截图发来，不要截图或展示密钥。

GitHub 官方说明：新增 Codespaces Secret 后，需要停止并重新启动现有 Codespace 才能注入；Dev Container 配置变更则需要重建容器。参见：
- https://docs.github.com/en/codespaces/managing-your-codespaces/managing-your-account-specific-secrets-for-github-codespaces
- https://docs.github.com/en/codespaces/developing-in-a-codespace/rebuilding-the-container-in-a-codespace

## 先验证，不自动产生推理费用

可先仅查询此 API Key 可访问的模型：
```bash
curl -sS https://api.experientiallabs.ai/v1/models \
  -H "Authorization: Bearer $EXPLABS_API_KEY"
```
该 GET 请求用于列出可调用模型；它不是模型推理请求。模型 ID 必须以响应中的 `data[].id` 为准。若列表中没有 `gpt-6-luna`，不要猜测或强行调用。

## 费用与安全边界

- Experiential Labs 官方 Quickstart 当前说明：新组织首次推理调用前需要完成 $1 银行卡验证（临时预授权）；未完成时推理请求返回 HTTP 402。
- 本项目不会自动发起推理请求、银行卡验证或充值。用户未明确批准前，不进行任何可能计费的推理调用。
- 不要把 API Key 放入 GitHub Actions 日志、提交记录、Issue、PR 或截图。
- 第三方模型只能作为辅助开发工具；所有代码改动必须审查和测试。
- 量化系统的生产交易授权、策略准入及风控规则不因接入该模型而改变。

## 官方资料

- OpenCode 安装：https://opencode.ai/docs/
- OpenCode 自定义 Provider：https://opencode.ai/docs/providers
- Experiential Labs Quickstart：https://docs.experientiallabs.ai/docs/quickstart
- Experiential Labs Coding Agents：https://docs.experientiallabs.ai/docs/coding-agents