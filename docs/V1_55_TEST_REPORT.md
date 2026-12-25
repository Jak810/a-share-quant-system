# V1.55.0 全球智能研究平台增量测试报告

本报告仅记录本地自动化测试。完整数量以最终构建后本文件补录的实际执行结果为准。

新增专项测试文件：
- `backend/tests/test_global_research.py`
- `backend/tests/test_news_intelligence.py`
- `backend/tests/test_research_panel.py`
- Crossref/arXiv/GitHub公开元数据连接器和RSS/Atom白名单连接器专项用例

覆盖算法发现去重与许可阻断、数据集点时/幸存者偏差/退市证券/许可门禁、实验任务幂等、运行器来源绑定、指标schema、失败关闭、worker租约恢复、新闻重复新颖度/传闻不确定性/来源可信度/证券映射、研究审查否决优先与不可执行属性。

验收环境：Python 3.13。执行 `PYTHONPATH=backend python -W error::ResourceWarning -m unittest discover -s backend/tests`，534项测试通过，0失败；`python -m compileall -q backend` 通过；Legacy JavaScript `node --check` 通过；3个GitHub Actions YAML文件解析通过。生产wheel隔离构建、安装和最终ZIP复验结果见交付清单。该结果不代表全球连接器、LLM或外部数据源已完成验收。
