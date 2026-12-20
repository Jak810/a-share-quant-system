# 集成研究决策流程（v0.25.0）

`backend/qiyun/integration.py` 将已有机会扫描报告、市场风险状态、组合风险、资金分配、Walk-forward结果和交易前安全闸门编排为单次可审计流程。

## 调用顺序

1. 接收调用方已生成的机会扫描报告，并要求覆盖率通过、状态为 `RESEARCH_ONLY`。
2. 检查市场风险预算；预算为零时阻断新增风险。
3. 对账户现有持仓执行组合敞口、行业和相关性诊断。
4. 仅对明确提供经复核入场价/止损价的候选执行资金分配；未知参考价不会猜测。
5. 要求数据质量、策略研究和独立样本外审批由上游明确给出；Walk-forward研究标签本身不等于独立审批。
6. 为七类证据生成规范化SHA-256摘要，交给 `pretrade_gate.py` 检查证据时效和交易意图。
7. 最终只返回 `READY_FOR_HUMAN_REVIEW` 或 `BLOCKED`，并始终保持 `order_created=false`、`broker_authorized=false`。

## 重要输入约束

- `market_data_as_of` 必须是行情实际观测时间（带时区），不能用流程运行时间替代；默认交易前证据有效期仍由安全闸门控制。
- `data_quality_passed`、`strategy_research_passed`、`independent_validation_approved` 是上游明确声明，不由编排器自行证明。生产使用前必须接入可核验的质量报告、研究报告和独立审批记录。
- Walk-forward折必须全部达到研究门槛，且仍需 `independent_validation_approved=True`；不能把 `research_pass_pending_independent_review` 误读成已完成独立审批。
- 机会排名是研究排序，不是收益预测。入场价和止损价由外部研究/人工复核提供，不由该编排器生成。
- 该流程不抓取行情、不训练策略、不模拟真实撮合、不创建订单、不连接中信建投或其他券商。

## 使用边界

该模块是研究流程集成和 fail-closed 验收层，不是生产交易服务。`READY_FOR_HUMAN_REVIEW` 只代表本次输入证据通过当前程序检查，不能替代证据真实性审计、人工审批、券商交易规则核验或真实市场验证。
