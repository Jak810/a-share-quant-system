from .models import Account, Decision, RiskConfig

class RiskEngine:
    def __init__(self, config: RiskConfig | None = None): self.cfg = config or RiskConfig()

    def evaluate_buy(self, account: Account, code: str, price: float, stop: float,
                     data_complete: bool = True, quote_fresh: bool = True,
                     authorization: str = "paper", estimated_fee_rate: float = 0.0003,
                     slippage_rate: float = 0.001) -> Decision:
        def deny(msg: str) -> Decision: return Decision(False, 0, msg)
        if authorization not in {"paper", "manual_live", "guarded_auto"}:
            return deny("当前授权阶段仅允许分析，不允许生成可执行买入量")
        if not data_complete: return deny("行情/账户数据不完整，硬风控拒绝交易")
        if not quote_fresh: return deny("行情过期或延迟状态未知，拒绝交易")
        if account.total_asset is None or account.total_asset <= 0 or account.cash is None or account.cash < 0:
            return deny("总资产或现金未知/异常，拒绝交易")
        if price <= 0 or stop <= 0 or stop >= price: return deny("买价/止损价无效")
        if any(p.code == code and p.shares > 0 for p in account.positions):
            return deny("该股票已有持仓，禁止重复加仓")
        if any(p.market_price is not None and p.cost > 0 and p.market_price < p.cost for p in account.positions):
            return deny("现有持仓存在浮亏，按既定规则暂停新增仓位")
        dist = (price - stop) / price
        if dist > self.cfg.max_stop_distance: return deny(f"止损距离 {dist:.1%} 超过上限 {self.cfg.max_stop_distance:.1%}")
        if account.day_pnl is None: return deny("当日盈亏未知，无法执行日亏损熔断检查")
        if account.day_pnl <= -account.total_asset * self.cfg.max_daily_loss:
            return deny("触发单日亏损熔断")
        if account.peak_asset is None or account.peak_asset <= 0: return deny("账户历史峰值资产未知，无法检查最大回撤")
        drawdown = (account.peak_asset - account.total_asset) / account.peak_asset
        if drawdown >= self.cfg.max_drawdown: return deny("触发账户最大回撤熔断")
        mv = 0.0
        for p in account.positions:
            # 不用成本价冒充现价；否则总敞口可能被错误估计。
            if p.market_price is None or p.market_price <= 0:
                return deny(f"持仓 {p.code} 缺少有效现价，无法核算组合敞口")
            if p.shares <= 0 or p.cost <= 0:
                return deny(f"持仓 {p.code} 股数或成本异常")
            mv += p.market_price * p.shares
        if account.cash > account.total_asset:
            return deny("现金大于总资产，账户数据口径冲突")
        if account.cash + mv > account.total_asset * 1.05:
            return deny("现金与持仓市值之和明显超过总资产，疑似重复计入或口径不一致")
        if mv / account.total_asset >= self.cfg.max_total_exposure: return deny("当前总敞口已达上限")
        remaining_exposure = max(0, account.total_asset * self.cfg.max_total_exposure - mv)
        single_room = account.total_asset * self.cfg.max_single_name
        used_single = 0
        budget = account.total_asset * self.cfg.risk_per_trade
        per_share_risk = price - stop
        by_risk = int(budget / per_share_risk)
        by_stock = int(single_room / price)
        by_exposure = int(remaining_exposure / price)
        # 预留手续费与滑点，不将其当作止损风险的替代。
        all_in_per_share = price * (1 + estimated_fee_rate + slippage_rate)
        by_cash = int(account.cash / all_in_per_share)
        shares = min(by_risk, by_stock, by_exposure, by_cash)
        shares = shares // self.cfg.lot_size * self.cfg.lot_size
        if shares < self.cfg.lot_size: return deny("风险预算、敞口或现金不足一手")
        cost = shares * all_in_per_share
        return Decision(True, shares, "通过基础硬风控；仅供模拟/人工复核，不构成下单指令", budget, round(cost, 2))
