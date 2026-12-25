# V1.43.1 交付流程修正记录

## 修正内容
- 修复导入工作流与实际归档名称、顶层目录不一致的问题。
- 导入前执行 ZIP CRC 和项目结构检查。
- 导入后先执行全量单元测试（ResourceWarning 视为错误）、Python 编译和旧版 JavaScript 语法检查。
- 使用独立交付分支 `delivery/import-v1.43` 创建 Pull Request；不再由导入工作流直接推送默认分支。
- 常规 CI 在 push、pull_request 和手动触发时运行。
- 静态审计报告作为 Actions artifact 上传，不再由审计工作流自动提交到默认分支。

## 使用前提
1. 将 `a-share-quant-system-v143-delivery-fixed.zip` 上传到 GitHub 仓库根目录。
2. 在仓库 Actions 页面手动运行 `Import Qiyun Quant Project`。
3. 工作流测试全部通过后才会创建导入 PR。
4. 检查 PR diff、CI 和权限设置后，由仓库所有者决定是否合并。

若仓库策略禁止 `GITHUB_TOKEN` 创建 Pull Request，需在仓库 Settings -> Actions -> General 检查允许 Actions 创建和批准 Pull Requests 的设置。不要把个人访问令牌写入源码或工作流文件。

## 验证边界
此工作流尚未在用户的 GitHub 仓库实际执行；因此目前只验证了工作流文本、归档结构和本地测试，不代表 GitHub 云端导入已成功。
