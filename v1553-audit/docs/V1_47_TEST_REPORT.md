# V1.47 本地回归报告

## 环境
- Python 3.13 当前临时开发容器；GitHub Actions Python 3.11 尚未运行。

## 验证结果
- 全量测试：465 passed。
- `-W error::ResourceWarning`：通过。
- `python -m compileall -q backend`：通过。
- `node --check legacy/huansu_L3EM6_volfix.js`：通过。
- Python wheel 构建：通过。

## 变更
- 集成审查对传入的中央风险结果增加类型检查；非 `CentralRiskResult` 输入的敞口、预留和摘要字段全部按缺失处理。
- 新增错误类型风险结果回归测试，确认流程返回 BLOCKED，不抛出属性访问异常，不创建订单、不签发券商授权。

## 限制
- V1.46 已关闭的旧中央风险验证路径仍保持 fail-closed。
- GitHub Actions 尚未运行；不代表生产风险服务、真实行情、券商或实盘准入已完成。
