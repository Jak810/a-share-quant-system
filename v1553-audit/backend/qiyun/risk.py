from decimal import Decimal
from math import isfinite
from numbers import Real

from .models import Account, AuthorizationStage, Decision, MAX_ORDER_SHARES, RiskConfig
from .risk_policy import RiskPolicySnapshot


def _finite(value) -> bool:
    if not isinstance(value, (Real, Decimal)) or isinstance(value, bool):
        return False
    try:
        return isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


class RiskEngine:
    def __init__(self, config: RiskConfig | None = None, *,
                 policy: RiskPolicySnapshot | None = None):
        if config is not None and policy is not None:
            raise ValueError("不得同时传入独立config和中央risk policy，避免参数分叉")
        if policy is not None and not isinstance(policy, RiskPolicySnapshot):
            raise ValueError("中央风险政策快照类型无效")
        if config is not None and not isinstance(config, RiskConfig):
            raise ValueError("风控配置类型无效")
        self.policy = policy
        self.cfg = policy.config if policy is not None else (config or RiskConfig())

    def evaluate_buy(self, account: Account, code: str, price: float, stop: float,
                     data_complete: bool = True, quote_fresh: bool = True,
                     authorization: str = "paper", estimated_fee_rate: float = 0.0003,
                     slippage_rate: float = 0.001) -> Decision:
        def deny(msg: str) -> Decision: return Decision(False, 0, msg)
        if not isinstance(authorization, str) or authorization not in {"paper", "manual_live"}:
            return deny("当前授权阶段仅允许分析，不允许生成可执行买入量")
        if authorization == "manual_live":
            if self.policy is None or not self.policy.fully_approved:
                return deny("MANUAL_LIVE必须注入完整批准且已生效的中央风险政策；当前仅允许研究/模拟")
        if not isinstance(code, str) or not code.strip():
            return deny("证券代码无效，拒绝交易")
        if not isinstance(account, Account):
            return deny("账户对象类型无效，拒绝交易")
        if not isinstance(data_complete, bool) or not data_complete:
            return deny("行情/账户数据不完整或状态类型无效，硬风控拒绝交易")
        if not isinstance(quote_fresh, bool) or not quote_fresh:
            return deny("行情过期、延迟状态未知或状态类型无效，拒绝交易")
        account_values = (account.total_asset, account.cash, account.day_pnl, account.peak_asset)
        if any(value is not None and not _finite(value) for value in account_values):
            return deny("账户数据包含非有限数值，拒绝交易")
        if any(not _finite(p.shares) or not _finite(p.cost)
               or (p.market_price is not None and not _finite(p.market_price))
               for p in account.positions):
            return deny("持仓数据包含非有限数值，拒绝交易")
        if (account.total_asset is None or account.total_asset <= 0
                or account.cash is None or account.cash < 0):
            return deny("总资产或现金未知/异常，拒绝交易")
        if not _finite(price) or not _finite(stop):
            return deny("买价/止损价必须为有限数值")
        if (not _finite(estimated_fee_rate) or estimated_fee_rate < 0
                or not _finite(slippage_rate) or slippage_rate < 0):
            return deny("手续费或滑点参数无效")
        price, stop = float(price), float(stop)
        estimated_fee_rate, slippage_rate = float(estimated_fee_rate), float(slippage_rate)
        if price <= 0 or stop <= 0 or stop >= price: return deny("买价/止损价无效")
        if any(p.code == code and p.shares > 0 for p in account.positions):
            return deny("该股票已有持仓，禁止重复加仓")
        if any(p.market_price is not None and p.cost > 0 and p.market_price < p.cost for p in account.positions):
            return deny("现有持仓存在浮亏，按既定规则暂停新增仓位")
        dist = (price - stop) / price
        if not _finite(dist):
            return deny("止损距离计算结果无效")
        if dist > self.cfg.max_stop_distance: return deny(f"止损距离 {dist:.1%} 超过上限 {self.cfg.max_stop_distance:.1%}")
        if account.day_pnl is None: return deny("当日盈亏未知，无法执行日亏损熔断检查")
        daily_loss_limit = account.total_asset * self.cfg.max_daily_loss
        if not _finite(daily_loss_limit):
            return deny("日亏损熔断阈值计算结果无效")
        if account.day_pnl <= -daily_loss_limit:
            return deny("触发单日亏损熔断")
        if account.peak_asset is None or account.peak_asset <= 0: return deny("账户历史峰值资产未知，无法检查最大回撤")
        drawdown = (account.peak_asset - account.total_asset) / account.peak_asset
        if not _finite(drawdown):
            return deny("账户回撤计算结果无效")
        if drawdown >= self.cfg.max_drawdown: return deny("触发账户最大回撤熔断")
        mv = 0.0
        for p in account.positions:
            # 不用成本价冒充现价；否则总敞口可能被错误估计。
            if (p.market_price is None
                    or not _finite(p.market_price)
                    or not _finite(p.cost)
                    or not _finite(p.shares)
                    or p.market_price <= 0):
                return deny(f"持仓 {p.code} 缺少有效现价，无法核算组合敞口")
            if p.shares <= 0 or p.cost <= 0:
                return deny(f"持仓 {p.code} 股数或成本异常")
            try:
                mv += p.market_price * p.shares
            except (OverflowError, TypeError, ValueError):
                return deny("持仓市值计算结果无效，拒绝交易")
            if not isfinite(mv):
                return deny("持仓市值计算结果无效，拒绝交易")
        account_value = account.cash + mv
        if not _finite(account_value):
            return deny("现金与持仓市值合计无效，拒绝交易")
        if account.cash > account.total_asset:
            return deny("现金大于总资产，账户数据口径冲突")
        if account_value - account.total_asset > account.total_asset * 0.05:
            return deny("现金与持仓市值之和明显超过总资产，疑似重复计入或口径不一致")
        if mv / account.total_asset >= self.cfg.max_total_exposure: return deny("当前总敞口已达上限")
        remaining_exposure = max(0, account.total_asset * self.cfg.max_total_exposure - mv)
        single_room = account.total_asset * self.cfg.max_single_name
        budget = account.total_asset * self.cfg.risk_per_trade
        if not all(_finite(value) for value in (remaining_exposure, single_room, budget)):
            return deny("风险预算或仓位上限计算结果无效")
        per_share_risk = price - stop
        # 预留手续费与滑点，不将其当作止损风险的替代。
        all_in_per_share = price * (1 + estimated_fee_rate + slippage_rate)
        if not isfinite(all_in_per_share) or all_in_per_share <= 0:
            return deny("含费用买入价计算结果无效")
        share_limits = (budget / per_share_risk, single_room / price,
                        remaining_exposure / price, account.cash / all_in_per_share)
        if not all(_finite(value) for value in share_limits):
            return deny("可买股数计算结果无效")
        by_risk, by_stock, by_exposure, by_cash = (
            min(MAX_ORDER_SHARES, int(value)) for value in share_limits
        )
        shares = min(by_risk, by_stock, by_exposure, by_cash)
        shares = shares // self.cfg.lot_size * self.cfg.lot_size
        if shares < self.cfg.lot_size: return deny("风险预算、敞口或现金不足一手")
        cost = shares * all_in_per_share
        if not isfinite(cost) or not isfinite(budget):
            return deny("风险预算或预估成本计算结果无效")
        return Decision(True, shares, "通过基础硬风控；仅供模拟/人工复核，不构成下单指令", budget, round(cost, 2))
