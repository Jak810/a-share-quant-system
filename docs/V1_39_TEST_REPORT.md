# V1.39 测试报告

## 基线

- 输入版本：V1.38 多进程账户风险预算竞争。
- 输入 SHA-256：`f40a49e65ee440515cbaa9a839cacd4cff09091cc56ceb3d63da5b2d9c503bfa`
- 输入归档 CRC 检查：通过。
- 输入全量后端基线：445 项通过，0 项失败。

## 变更

- 修复撤单待确认期间收到部分成交后，订单状态被覆盖为 PARTIALLY_FILLED 的问题。
- 新增撤单待确认期间部分成交、随后确认撤单的预算闭环测试。

## 验证结果

- 全量后端测试：446 项通过，0 项失败。
- 测试命令：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`
- `python -m compileall -q backend`：通过。

## 生产边界

本版仅验证纸面 SQLite 事务中的顺序路径。跨来源最终成交数量证明、撤单/成交回报乱序、多进程撤单竞态、UNKNOWN权威恢复、券商接入、生产身份认证、HA和异地灾备仍未验收。不得据此认定具备实盘准入条件。
