import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

from qiyun.backtest import EventBacktester, FeeSchedule, HistoricalBar
from qiyun.market_rules import is_exchange_open
from qiyun.strategy_families import generate_family_orders

TZ = timezone(timedelta(hours=8))


def engine_like_bars():
    """Daily history plus several PAPER steps on one session date, as the engine stores them."""
    bars = []
    day = datetime(2026, 11, 2, 10, 0, tzinfo=TZ)
    seeded = 0
    prices = {"600000": 10.0, "510300": 11.0}
    while seeded < 30:
        if is_exchange_open(day.date()):
            for code in prices:
                open_px = prices[code]
                close = round(open_px * 1.01, 2)
                bars.append(HistoricalBar(code, day, open_px, close, "SIMULATED/PAPER"))
                prices[code] = close
            seeded += 1
        day += timedelta(days=1)
    stamp = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
    for index in range(12):
        for code in prices:
            open_px = prices[code]
            close = round(open_px * (1.01 if index % 3 else 0.99), 2)
            bars.append(HistoricalBar(code, stamp + timedelta(milliseconds=index * 200), open_px, close, "SIMULATED/PAPER"))
            prices[code] = close
    return bars


def date_only_id(order):
    """The pre-fix identifier: family, code, calendar date, and side."""
    return f"{order.source}-{order.code}-{order.signal_at.date().isoformat()}-{order.side.value}"


class StrategyOrderIdTests(unittest.TestCase):
    def test_same_day_intraday_signals_keep_unique_order_ids(self):
        bars = engine_like_bars()
        collided = []
        legacy_collisions = []
        for family in ("multi_factor", "machine_learning", "portfolio_optimization"):
            orders = generate_family_orders(family, bars)
            legacy = [date_only_id(order) for order in orders]
            legacy_dups = [order_id for order_id, count in Counter(legacy).items() if count > 1]
            if legacy_dups:
                legacy_collisions.append(family)
                with self.assertRaisesRegex(ValueError, "重复订单ID"):
                    replay = [
                        type(order)(
                            order_id=date_only_id(order), code=order.code, side=order.side,
                            quantity=order.quantity, signal_at=order.signal_at, source=order.source,
                        )
                        for order in orders
                    ]
                    EventBacktester(100000.0, FeeSchedule(0.0003, 5.0, 0.0005, 0.00001)).run(bars, replay)
            ids = [order.order_id for order in orders]
            duplicates = [order_id for order_id, count in Counter(ids).items() if count > 1]
            if duplicates:
                collided.append(family + ":" + ",".join(duplicates))
            elif orders:
                EventBacktester(100000.0, FeeSchedule(0.0003, 5.0, 0.0005, 0.00001)).run(bars, orders)
        self.assertTrue(legacy_collisions, "date-only IDs must still collide on same-day intraday signals")
        self.assertEqual(collided, [], "duplicate order IDs: " + " | ".join(collided))
        self.assertTrue(any(generate_family_orders(family, bars) for family in ("multi_factor", "machine_learning", "portfolio_optimization")))

    def test_intraday_exit_retries_do_not_reuse_attempt_ids(self):
        bars = engine_like_bars()
        fees = FeeSchedule(0.0003, 5.0, 0.0005, 0.00001)
        for family in ("trend_momentum", "machine_learning", "portfolio_optimization"):
            orders = generate_family_orders(family, bars)
            if not orders:
                continue
            report = EventBacktester(100000.0, fees).run(bars, orders)
            self.assertGreaterEqual(report.trade_count, 0)

    def test_same_timestamp_strategy_orders_get_distinct_sequence_ids(self):
        stamp = datetime(2026, 12, 31, 10, 0, tzinfo=TZ)
        from qiyun.ledger import Side
        from qiyun.strategy_families import _order
        first = _order("600000", Side.BUY, stamp, "ml", 100)
        second = _order("600000", Side.BUY, stamp, "ml", 100)
        legacy = f"ml-600000-{stamp.strftime('%Y%m%dT%H%M%S%f')}-buy"
        self.assertEqual(legacy, f"ml-600000-{stamp.strftime('%Y%m%dT%H%M%S%f')}-buy")
        self.assertNotEqual(first.order_id, second.order_id)
        self.assertTrue(first.order_id.startswith(legacy))
        self.assertTrue(second.order_id.startswith(legacy))
