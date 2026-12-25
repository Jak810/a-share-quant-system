"""Compatibility export for the canonical effective-dated fee book.

FeeScheduleBook lives beside FeeSchedule and EventBacktester so both event-
driven and plan-driven backtests use the same validation and date resolution.
"""
from .backtest import FeeScheduleBook

__all__ = ["FeeScheduleBook"]
