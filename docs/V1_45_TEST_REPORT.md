# V1.45 本地测试与制品隔离报告

## 环境
- Python 3.13 当前临时开发容器；GitHub Actions Python 3.11 尚未运行。
- SQLite 临时测试数据库。

## 验证
- 全量测试：463 passed。
- `python -W error::ResourceWarning -m unittest discover -s backend/tests -q`：通过。
- `python -m compileall -q backend`：通过。
- `node --check legacy/huansu_L3EM6_volfix.js`：通过。
- `python -m pip wheel . --no-deps --no-build-isolation --wheel-dir dist`：成功。
- wheel 内容扫描：52 个条目；确认不含 `backend/tests`、`unsafe_builders`、`HMACFixture`，且包含 `qiyun/` 运行时包。

## 本轮修改
- 非受控预算预留与纸面订单构造器迁移至测试专用支持层。
- HMAC 测试券商报告验证器与测试审批验证器迁移至测试专用支持层；运行时仅保留验证协议。
- 生产 wheel 配置仅打包 `qiyun*`。CI 新增 wheel 构建和测试文件排除扫描。

## 限制
- 尚未运行 GitHub Actions，尚未构建生产容器。
- HMAC 测试夹具不再进入运行时 wheel，但真正的生产非对称身份/签名验证器、密钥托管、轮换和撤销仍未实现。
- 本报告不是实盘准入或盈利能力证明。
