# V1.55.3 独立复验记录（2026-12-22）

## 复验对象
- 输入归档：`a-share-quant-system-v1.55.3-engineering.zip`
- 解压目录：独立临时目录
- 项目版本：`1.55.3`（`pyproject.toml`）
- 复验环境：Python 3.13

## 本轮实际执行结果

| 检查项 | 结果 | 证据/命令 |
|---|---|---|
| 全量单元测试 | 538 项通过，0 失败 | `PYTHONPATH=backend:backend/tests python -W error::ResourceWarning -m unittest discover -s backend/tests` |
| Python 编译 | 通过 | `python -m compileall -q backend` |
| Legacy JavaScript 语法 | 通过 | `node --check legacy/huansu_L3EM6_volfix.js` |
| GitHub Actions YAML | 3 个文件解析通过 | PyYAML `safe_load` |
| wheel 构建 | 通过 | `python -m pip wheel . --no-deps --no-build-isolation` |
| wheel 独立安装 | 通过 | 新建 venv 后安装 wheel |
| 运行时导入 | 通过 | `import qiyun, qiyun.reconciliation` |
| 测试支持代码泄漏 | 未发现 | wheel 60 个归档条目；未包含 `tests/` 或 `unsafe_builders` |

本次重新构建 wheel SHA-256：
`da262706c9e7cf3355e14195d8b34c521c07efbc2deb3d713665176531481c1e`

## 复验发现与限制

1. 538 项测试是本次独立解压副本的本地自动化测试结果；历史 `V1_55_TEST_REPORT.md` 记载 534 项、`V1_55_2_ACCEPTANCE.md` 记载 537 项，属于各自历史时间点记录，不应改写为本次结果。
2. `ReconciliationEngine.reconcile()` 在缺少调用方传入的 `paper_snapshot` 时拒绝 PASS；但该快照仍是调用方传入的 Mapping，并非系统独立持久化的权威现金/持仓账本。因此 G-002 仍未关闭。
3. 最终交付缺口登记册中的 G-001/G-002/G-003/G-004 等生产级缺口仍然有效；测试通过不代表生产券商身份信任根、真实成交回报、权威 UNKNOWN 恢复、多节点事务或灾备已完成。
4. 全球算法研究和新闻事件模块具备本地基础代码与测试，但真实持续数据连接、付费/授权来源、隔离执行集群、独立统计验证、生产 LLM 多智能体和全流程发布监控未验收。
5. 本次没有连接真实券商、没有真实订单、没有真实行情供应商连续运行验证，也没有进行中国境内部署。
6. 本次复验仅验证归档本身。GitHub `main` 仍是另一条代码基线（仓库 `pyproject.toml` 为 `0.25.0`）；V1.55.3 尚未导入 GitHub，也未创建 PR。

## 结论

V1.55.3 工程归档的本地测试、语法检查、YAML 解析、wheel 构建与隔离安装复验通过。它是可复现的工程研究/纸面交易版本，不是已完成生产验收或具备实盘准入条件的交易系统。G-002 及其他生产级外部依赖/安全缺口必须继续关闭。
