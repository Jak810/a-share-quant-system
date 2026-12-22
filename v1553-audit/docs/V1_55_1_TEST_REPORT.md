# V1.55.1 本地验收报告

日期：2026-12-22

## 变更
- 修复算法候选注册表的来源许可绕过：`AlgorithmResearchRegistry.record_implementation()` 现在在状态转换事务内复核许可。
- 仅 MIT、BSD-2-Clause、BSD-3-Clause、Apache-2.0 可经此路径登记为已实现。
- UNKNOWN、research-only、CC类、GPL/AGPL、专有及其他未列明许可均拒绝进入实现状态。
- 新增两项回归测试，验证拒绝后候选仍保持 DISCOVERED。

## 验证
- Python 3.13：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`，536项通过，0失败。
- `python -m compileall -q backend`：通过。
- `node --check legacy/huansu_L3EM6_volfix.js`：通过。
- 3个 GitHub Actions YAML 文件解析：通过。
- 生产 wheel：60个归档条目，不含 tests 或 unsafe_builders。
- wheel 独立 target 安装及 `qiyun.algorithm_research` 导入：通过。

## 限制
以上均为本地工程验证，不代表 GitHub Actions 云端运行、真实数据源、真实券商、生产身份密钥、生产部署或独立实盘验收通过。系统不具备实盘准入条件。
