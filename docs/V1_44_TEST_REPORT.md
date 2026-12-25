# V1.44 本地测试报告

## 环境
- Python 3.13 当前临时开发容器；不是 GitHub Actions 结果。

## 结果
- 全量单元测试：462 passed。
- ResourceWarning 严格错误模式：通过。
- Python compileall：通过。
- Legacy JavaScript node --check：通过。

## 本轮修改
- 将非受控预算预留和纸面订单创建方法从运行时类移出，迁移至 `backend/tests/support/unsafe_builders.py`。
- 测试改为显式导入测试支持层，并新增运行时 API 不暴露相关方法的回归测试。

## 限制
- 本版本测试支持层尚未完成 HMAC 夹具迁移；该项在 V1.45 完成。
- 本报告不代表生产准入。
