# V1.36 测试报告

- 全量后端单元测试：**437 passed, 0 failed**。
- 命令：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`
- ResourceWarning 提升为错误：通过。
- `python -m compileall -q backend`：通过。
- 新增数据库恢复专项测试：8 项通过。

新增覆盖：
- SQLite `integrity_check` 与 `foreign_key_check`。
- Online Backup API 备份与恢复。
- 备份目标已存在时拒绝覆盖。
- 恢复目标已存在时默认拒绝；显式离线覆盖路径通过。
- 损坏备份拒绝恢复。
- 事务提交前子进程强制退出，重启后未提交记录回滚且数据库完整性通过。
- 8 个并发写线程串行化，无丢失写入。

边界：这些测试不构成多机HA、异地灾备、断电/磁盘故障演练或生产负载容量证明。恢复覆盖要求所有访问目标数据库的进程先停机。
