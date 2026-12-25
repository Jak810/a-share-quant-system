# V1.46 本地安全回归报告

## 环境
- Python 3.13 当前临时开发容器；非 GitHub Actions 结果。
- SQLite 临时数据库。

## 结果
- 全量测试：464 passed。
- ResourceWarning 严格错误模式：通过。
- `compileall`：通过。
- Legacy JavaScript `node --check`：通过。
- Python wheel 构建：通过；52 个 wheel 条目；测试支持目录、unsafe fixture 与 HMAC fixture 均未进入 wheel。
- Coverage.py 分支覆盖报告：总覆盖率 83%（5,736 statements，2,218 branches；该指标仅用于识别未覆盖代码，不等于正确性证明）。
- wheel 安装烟测：安装到隔离 target 后可导入 `qiyun`，且运行时 reconciliation 模块不含 HMAC 测试验证器。

## 变更
- `CentralRiskService.verify_result()` 不再接受调用方构造的 `CentralRiskResult` 与 `ExposureSnapshot`；当前始终返回拒绝。
- 新增伪造风险结果测试，分别覆盖预算状态 OPEN 与 UNKNOWN。

## 影响与限制
- 依赖旧 `CentralRiskService` 结果验证的 PAPER/MANUAL_LIVE 决策链将被阻断。
- 这是为避免缺乏独立证据的风险结果被当作授权而做的安全降级。
- 新的中央协调器签发、快照签名/时效/nonce验证与事务绑定仍待实现。
- 不代表生产风险服务、真实券商或实盘系统已完成。
