# V1.36 数据库完整性、备份恢复与故障测试

## 范围

V1.36 基于 V1.35，增加单机 SQLite 参考账本的完整性检查、在线备份、保守恢复工具，以及并发写入和进程崩溃专项测试。没有改变真实交易边界：仍然是纸面系统，不连接券商、不提交真实订单。

## 新增能力

- `qiyun.database_recovery.check_database(path)`：执行 `PRAGMA integrity_check` 与 `PRAGMA foreign_key_check`，并报告页数、空闲页和 journal mode；缺失/不可读数据库抛出异常，不自动修复。
- `backup_database(source, destination)`：使用 SQLite Online Backup API，在目标目录创建临时备份，完成完整性及外键检查、fsync 后原子发布；拒绝覆盖已有备份。
- `restore_database(backup, destination, overwrite=False)`：先验证备份，再复制到目标目录临时文件、复核后原子发布。默认拒绝覆盖已有目标。
- `overwrite=True` 仅用于明确授权的离线恢复。调用者必须先停止所有可能访问目标数据库的进程；SQLite 无法由此工具证明外部进程已全部退出。

## 故障与并发验证

- 8 个并发写线程使用 `BEGIN IMMEDIATE` 和 busy timeout，验证写入串行化且无丢失。
- 子进程在事务写入后、提交前强制退出；重启后验证未提交数据回滚且数据库完整性正常。
- 备份、恢复、外键损坏拒绝、损坏文件拒绝、备份覆盖保护和恢复覆盖保护均有测试。

## 重要限制

- 这是单机 SQLite 的一致性参考实现，不是高可用/分布式账本。
- Online Backup API 产生一致性备份，但不提供异地复制、备份加密、密钥托管、备份保留策略或自动灾备切换。
- 原子文件替换不等于可以安全覆盖正在被其他进程打开的数据库。恢复必须在停机窗口执行。
- `integrity_check` / `foreign_key_check` 不能证明账本业务语义正确；恢复后仍须运行全系统内部账本审计与独立对账。
- 本轮并发测试验证 SQLite 写锁语义，不等于多主、多机或生产负载容量验证。
- 进程崩溃测试覆盖事务提交前中断；不代表已覆盖断电、磁盘控制器故障、文件系统损坏、WAL丢失或主机灾难。
