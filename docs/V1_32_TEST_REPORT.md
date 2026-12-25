# V1.32 测试报告

- 基线：V1.31 `a-share-quant-system-v131-fill-snapshot-attestation.zip`
- 全量命令：`PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests -v`
- 结果：402 tests，全部通过。
- 对账专项：20 tests，全部通过。
- `python -m compileall -q backend`：通过。
- ZIP 完整性检查：通过。

测试通过只证明当前自动化测试覆盖范围内的行为，不代表生产认证、真实券商对账、生产高可用或实盘准入。
