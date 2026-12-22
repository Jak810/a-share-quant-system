"""Unified, auditable decision pipeline. It produces research/paper decisions only."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from math import isfinite
from numbers import Real
from typing import Mapping, Sequence

from .models import Account, AuthorizationStage, Quote, RiskConfig
from .risk import RiskEngine
from .strategy import StrategyInputError, StrategyPlan, build_plan
from .central_risk_service import CentralRiskResult, CentralRiskService
from .risk_policy import RiskPolicySnapshot


def _finite_number(value: object) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class MarketState:
    label: str
    benchmark_close: float
    sma20: float
    sma60: float
    return20: float
    volatility20: float
    risk_multiplier: float
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        values = (
            self.benchmark_close, self.sma20, self.sma60, self.return20,
            self.volatility20, self.risk_multiplier,
        )
        if not all(_finite_number(value) for value in values):
            raise ValueError("市场状态包含非有限数值")
        numeric_values = tuple(float(value) for value in values)
        if (not isinstance(self.label, str) or not self.label
                or not isinstance(self.reasons, (tuple, list))
                or any(not isinstance(reason, str) for reason in self.reasons)):
            raise ValueError("市场状态标签或说明无效")
        benchmark_close, sma20, sma60, return20, volatility20, risk_multiplier = numeric_values
        if (benchmark_close <= 0 or sma20 <= 0 or sma60 <= 0
                or return20 < -1 or volatility20 < 0 or not 0 <= risk_multiplier <= 1):
            raise ValueError("市场状态指标超出有效范围")
        for field_name, value in zip(
                ("benchmark_close", "sma20", "sma60", "return20", "volatility20", "risk_multiplier"),
                numeric_values):
            object.__setattr__(self, field_name, value)
        object.__setattr__(self, "reasons", tuple(self.reasons))


def classify_market(bars: Sequence[dict]) -> MarketState:
    """Simple transparent benchmark regime proxy; not a substitute for breadth/flow."""
    if (not isinstance(bars, Sequence) or isinstance(bars, (str, bytes))
            or len(bars) < 61):
        raise ValueError("市场状态识别至少需要61根按时间升序排列的基准日K")
    closes = []
    for row in bars:
        if not isinstance(row, Mapping) or "close" not in row:
            raise ValueError("基准K线缺少有效收盘价")
        raw = row["close"]
        if not _finite_number(raw):
            raise ValueError("基准收盘价必须为有限正数")
        closes.append(float(raw))
    if any(not isfinite(x) or x <= 0 for x in closes):
        raise ValueError("基准收盘价必须为有限正数")
    try:
        last = closes[-1]
        sma20 = sum(closes[-20:]) / 20
        sma60 = sum(closes[-60:]) / 60
        ret20 = last / closes[-21] - 1
        daily_returns = [closes[i] / closes[i-1] - 1 for i in range(len(closes)-20, len(closes))]
        mean = sum(daily_returns) / len(daily_returns)
        vol = (sum((x-mean)**2 for x in daily_returns) / len(daily_returns)) ** 0.5
    except (OverflowError, ZeroDivisionError) as exc:
        raise ValueError("市场状态指标计算结果无效") from exc
    if not all(isfinite(value) for value in (sma20, sma60, ret20, mean, vol)):
        raise ValueError("市场状态指标计算结果无效")
    if last < sma20 and sma20 < sma60 and ret20 < 0:
        label, mult = "risk_off", 0.0
        reasons = ("基准指数低于20日均线", "20日均线低于60日均线", "近20日收益为负")
    elif last > sma20 and sma20 > sma60 and ret20 > 0:
        label, mult = "risk_on", 1.0
        reasons = ("基准指数位于20日及60日均线上方", "近20日收益为正")
    else:
        label, mult = "neutral", 0.5
        reasons = ("趋势条件不一致，采用半风险预算观察")
    if vol > 0.035:
        mult *= 0.5
        reasons += ("近20日波动率偏高，风险预算再减半",)
    return MarketState(label, round(last, 4), round(sma20, 4), round(sma60, 4),
                       round(ret20, 6), round(vol, 6), mult, reasons)


@dataclass(frozen=True)
class UnifiedDecision:
    code: str
    status: str
    market_state: MarketState | None
    plan: StrategyPlan | None
    risk_allowed: bool
    shares: int
    reason: str
    risk_budget: float = 0.0
    estimated_cost: float = 0.0
    order_created: bool = False
    risk_policy_id: str | None = None
    risk_policy_version: str | None = None
    risk_policy_sha256: str | None = None


class DecisionPipeline:
    """One path: data checks -> market regime -> strategy plan -> account risk gate."""
    def __init__(self, risk_config: RiskConfig | None = None, *,
                 risk_policy: RiskPolicySnapshot | None = None,
                 central_risk_service: CentralRiskService | None = None,
                 paper_admission_service=None):
        if risk_config is not None and risk_policy is not None:
            raise ValueError("不得同时指定risk_config与risk_policy")
        self.risk_policy = risk_policy
        self.central_risk_service = central_risk_service
        self.paper_admission_service = paper_admission_service
        if paper_admission_service is not None:
            from .paper_order_admission import PaperOrderAdmissionService
            if not isinstance(paper_admission_service, PaperOrderAdmissionService):
                raise ValueError("paper_admission_service必须是受控PAPER准入服务")
            service_policy = paper_admission_service.coordinator.risk_service.policy
            if (risk_policy is None or service_policy.policy_id != risk_policy.policy_id
                    or service_policy.version != risk_policy.version
                    or service_policy.content_sha256 != risk_policy.content_sha256):
                raise ValueError("决策流水线与PAPER准入服务必须使用完全相同的中央风险政策")
        self.risk = RiskEngine(risk_config, policy=risk_policy)

    def admit_paper_order(self, decision: UnifiedDecision, *, account_id: str,
                          asset_type: str, strategy_id: str,
                          reservation_idempotency_key: str, client_order_id: str,
                          snapshot):
        """Explicitly admit a reviewed PAPER candidate; never submits to a broker."""
        from .risk_controlled_orders import PortfolioSnapshot
        if self.paper_admission_service is None:
            raise PermissionError("未配置PAPER准入服务，禁止创建纸面订单")
        if (not isinstance(decision, UnifiedDecision) or decision.status != "PAPER_CANDIDATE"
                or decision.risk_allowed is not True or decision.order_created
                or decision.shares <= 0 or decision.plan is None):
            raise PermissionError("决策不是有效且未执行的PAPER候选")
        if not isinstance(snapshot, PortfolioSnapshot) or snapshot.account_id != account_id:
            raise PermissionError("必须提供与账户绑定的可信组合快照")
        if asset_type not in {"STOCK", "ETF"}:
            raise ValueError("资产类型必须为STOCK或ETF")
        candidate = next((item for item in decision.plan.entries
                          if item.kind == "limit" and item.actionable), None)
        if candidate is None or decision.plan.stop <= 0 or candidate.price <= decision.plan.stop:
            raise PermissionError("候选缺少有效限价买点或止损")
        return self.paper_admission_service.admit(
            account_id=account_id, asset_type=asset_type, strategy_id=strategy_id,
            reservation_idempotency_key=reservation_idempotency_key,
            client_order_id=client_order_id, instrument=decision.code, side="BUY",
            quantity=decision.shares, price=str(candidate.price),
            stop_price=str(decision.plan.stop), snapshot=snapshot)

    def evaluate(self, code: str, bars: Sequence[dict], benchmark_bars: Sequence[dict],
                 quote: Quote, account: Account, stage: AuthorizationStage,
                 now: datetime, max_quote_age_seconds: int = 90,
                 central_risk_result: CentralRiskResult | None = None,
                 account_id: str | None = None) -> UnifiedDecision:
        def deny(msg: str, state=None, plan=None):
            return UnifiedDecision(code, "REJECTED", state, plan, False, 0, msg,
                                   risk_policy_id=self.risk_policy.policy_id if self.risk_policy else None,
                                   risk_policy_version=self.risk_policy.version if self.risk_policy else None,
                                   risk_policy_sha256=self.risk_policy.content_sha256 if self.risk_policy else None)
        if stage == AuthorizationStage.GUARDED_AUTO:
            return deny("当前版本未实现自动执行授权，禁止进入自动交易阶段")
        if stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE} and self.risk_policy is None:
            return deny("交易候选流程缺少中央风险政策快照，拒绝使用分散默认参数")
        if stage == AuthorizationStage.MANUAL_LIVE and not self.risk_policy.fully_approved:
            return deny("MANUAL_LIVE缺少已批准且生效的中央风险政策快照")
        if not isinstance(stage, AuthorizationStage):
            return deny("授权阶段无效")
        if not isinstance(quote, Quote) or not isinstance(account, Account):
            return deny("行情或账户对象类型无效")
        if (not isinstance(now, datetime) or not isinstance(quote.timestamp, datetime)
                or isinstance(max_quote_age_seconds, bool)
                or not isinstance(max_quote_age_seconds, int)
                or max_quote_age_seconds <= 0):
            return deny("行情有效期或时间戳参数无效")
        try:
            valid_price = (isinstance(quote.price, (Real, Decimal))
                           and not isinstance(quote.price, bool)
                           and isfinite(float(quote.price)) and quote.price > 0)
        except (TypeError, ValueError, OverflowError):
            valid_price = False
        if quote.code != code or not valid_price:
            return deny("证券代码或现价不匹配")
        if quote.delayed is not False:
            return deny("行情延迟状态未知或为延迟行情，拒绝形成交易候选")
        # Compare aware timestamps in UTC; reject naive timestamps rather than guessing timezone.
        if quote.timestamp.tzinfo is None or now.tzinfo is None:
            return deny("行情时间戳缺少时区信息，拒绝判断新鲜度")
        age = (now.astimezone(timezone.utc) - quote.timestamp.astimezone(timezone.utc)).total_seconds()
        if age < -5 or age > max_quote_age_seconds:
            return deny(f"行情时间异常或过期（{age:.0f}秒），拒绝交易候选")
        try:
            state = classify_market(benchmark_bars)
        except (ValueError, KeyError, TypeError) as exc:
            return deny(f"市场状态数据无效：{exc}")
        if state.risk_multiplier <= 0:
            return deny("市场处于风险规避状态，暂停新增买入", state)
        try:
            plan = build_plan(code, bars, quote.price)
        except (StrategyInputError, KeyError, TypeError, ValueError) as exc:
            return deny(f"策略计划生成失败：{exc}", state)
        if plan.warnings:
            return deny("；".join(plan.warnings), state, plan)
        # The first limit candidate is a research reference only. No immediate-price execution.
        candidate = next((x for x in plan.entries if x.kind == "limit" and x.actionable), None)
        if candidate is None:
            return deny("没有满足条件的有效限价候选", state, plan)
        if stage == AuthorizationStage.ANALYSIS:
            return UnifiedDecision(code, "ANALYSIS_ONLY", state, plan, False, 0,
                                   "分析阶段：已形成研究计划，不生成订单或买入股数", order_created=False)
        # Apply regime scaling to per-trade risk budget without changing the user's base 2% config.
        scaled_cfg = RiskConfig(
            risk_per_trade=self.risk.cfg.risk_per_trade * state.risk_multiplier,
            max_single_name=self.risk.cfg.max_single_name,
            max_total_exposure=self.risk.cfg.max_total_exposure,
            max_stop_distance=self.risk.cfg.max_stop_distance,
            max_daily_loss=self.risk.cfg.max_daily_loss,
            max_drawdown=self.risk.cfg.max_drawdown,
            lot_size=self.risk.cfg.lot_size,
        )
        # Keep the central policy identity while applying only a tightening regime multiplier.
        scaled_policy = None
        if self.risk_policy is not None:
            from dataclasses import replace as _replace
            scaled_policy = _replace(self.risk_policy, config=scaled_cfg)
        decision = RiskEngine(scaled_cfg if scaled_policy is None else None,
                              policy=scaled_policy).evaluate_buy(
            account, code, candidate.price, plan.stop,
            data_complete=True, quote_fresh=True,
            authorization="paper" if stage == AuthorizationStage.PAPER else
                          "manual_live" if stage == AuthorizationStage.MANUAL_LIVE else "guarded_auto")
        if not decision.allowed:
            return deny(decision.reason, state, plan)
        if stage == AuthorizationStage.PAPER and self.paper_admission_service is not None:
            # This only forms a candidate. The separate admission call below must
            # re-verify the signed portfolio snapshot, projected look-through risk,
            # central budget and PAPER authorization atomically before an order exists.
            pass
        elif stage in {AuthorizationStage.PAPER, AuthorizationStage.MANUAL_LIVE}:
            if self.central_risk_service is None or central_risk_result is None or not account_id:
                return deny("交易候选缺少中央风险服务的有效预算预留及穿透风险快照，旧入口已封闭", state, plan)
            if not self.central_risk_service.verify_result(
                    central_risk_result, account_id=account_id, policy=self.risk_policy):
                return deny("中央风险预算预留、账户或政策身份核验失败", state, plan)
        # Even MANUAL_LIVE is not an order permission here; user must review and submit separately.
        status = "PAPER_CANDIDATE" if stage == AuthorizationStage.PAPER else "REQUIRES_HUMAN_REVIEW"
        return UnifiedDecision(code, status, state, plan, True, decision.shares,
                               decision.reason + f"；市场风险系数 {state.risk_multiplier:.2f}",
                               decision.risk_budget,
                               decision.estimated_cost, order_created=False,
                               risk_policy_id=self.risk_policy.policy_id if self.risk_policy else None,
                               risk_policy_version=self.risk_policy.version if self.risk_policy else None,
                               risk_policy_sha256=self.risk_policy.content_sha256 if self.risk_policy else None)
