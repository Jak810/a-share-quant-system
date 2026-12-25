# V1.55.1 算法实现许可门禁加固

## 发现的问题
V1.55.0 的 `GlobalAlgorithmDiscoveryInbox` 会按来源许可标记阻断未知许可的自动实现，但 `AlgorithmResearchRegistry.record_implementation()` 是独立入口，原先只检查候选状态，没有再次核对 `source_license`。因此调用方可绕过发现收件箱，直接将未知许可或 research-only 候选登记为 `IMPLEMENTED`。

## 修复
- 在 `record_implementation()` 内部执行第二道许可检查，形成状态转换层的强制门禁。
- 仅接受明确列入白名单的 `MIT`、`BSD-2-Clause`、`BSD-3-Clause`、`Apache-2.0`。
- `UNKNOWN`、`research-only`、CC 类、GPL/AGPL、专有许可及其他未识别许可一律拒绝。
- 拒绝时事务回滚，候选仍保持 `DISCOVERED`。
- 成功事件记录来源许可和门禁结果，便于审计。

## 测试
- 新增未知许可绕过回归测试。
- 新增 research-only 绕过回归测试。
- Python 3.13 严格 ResourceWarning 模式全量测试：536 项通过。
- `compileall`、Legacy JavaScript `node --check`、3 个 GitHub Actions YAML 解析通过。

## 边界
该门禁是保守的软件策略，不构成法律意见；不自动核实仓库实际许可证文件、依赖许可证、论文版权或专利权。未列入白名单的候选仍可研究和人工评估，但不能经此接口登记为允许衍生实现。该修复不等于自动算法实现、隔离执行集群或生产研究闭环完成。
