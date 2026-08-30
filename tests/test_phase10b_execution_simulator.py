"""Phase 10B — ExecutionSimulator tests.

Covers: fill_market, fill_limit, fill_stop, resolve_sl_tp, spread/slippage,
commission, swap, margin, lot validation. Causality enforcement.
"""
from __future__ import annotations

import pytest
from datetime import datetime
from unittest.mock import MagicMock

from state.replay_state import OHLCVBar
from backtest.execution_simulator import (
    ExecutionConfig,
    ExecutionSimulator,
    Order,
    Fill,
    Position,
    ClosedTrade,
    PendingOrder,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def bar(ts="2024-01-01 10:00", o=1.1000, h=1.1050, l=1.0950, c=1.1020,
        v=100.0, sym="EURUSD") -> OHLCVBar:
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=v, symbol=sym)


def next_bar(ts="2024-01-01 11:00", o=1.1030, h=1.1080, l=1.1000, c=1.1060,
             v=100.0, sym="EURUSD") -> OHLCVBar:
    return bar(ts=ts, o=o, h=h, l=l, c=c, v=v, sym=sym)


def default_config(**kwargs) -> ExecutionConfig:
    defaults = dict(symbol="EURUSD", point=0.0001, spread_points=20,
                    commission_per_lot=7.0, commission_apply_on="both",
                    swap_long_points=0.0, swap_short_points=0.0,
                    lot_size=100000.0, leverage=100.0)
    defaults.update(kwargs)
    return ExecutionConfig(**defaults)


def zero_spread_config() -> ExecutionConfig:
    return default_config(spread_points=0, commission_per_lot=0)


# ---------------------------------------------------------------------------
# ExecutionConfig tests
# ---------------------------------------------------------------------------
class TestExecutionConfig:
    def test_spread_price(self):
        cfg = default_config(spread_points=20, point=0.0001)
        assert cfg.spread_price == pytest.approx(0.002)

    def test_commission_open_both(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="both")
        assert cfg.commission_open(0.1) == pytest.approx(0.7)

    def test_commission_open_only_on_open(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="open")
        assert cfg.commission_open(0.1) == pytest.approx(0.7)

    def test_commission_close_only_on_close(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="close")
        assert cfg.commission_close(0.1) == pytest.approx(0.7)

    def test_commission_close_on_both(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="both")
        assert cfg.commission_close(0.1) == pytest.approx(0.7)


# ---------------------------------------------------------------------------
# fill_market tests
# ---------------------------------------------------------------------------
class TestFillMarket:
    def test_buy_fills_at_next_bar_open(self):
        sim = ExecutionSimulator(zero_spread_config())
        b = bar()
        nb = next_bar(o=1.1030)
        order = Order(side="BUY", size=0.1, symbol="EURUSD")
        fill = sim.fill_market(order, b, nb)
        assert fill.price == 1.1030
        assert fill.side == "BUY"
        assert fill.size == 0.1

    def test_sell_fills_at_next_bar_open(self):
        sim = ExecutionSimulator(zero_spread_config())
        b = bar()
        nb = next_bar(o=1.1030)
        order = Order(side="SELL", size=0.1, symbol="EURUSD")
        fill = sim.fill_market(order, b, nb)
        assert fill.price == 1.1030
        assert fill.side == "SELL"

    def test_buy_includes_spread(self):
        cfg = default_config(spread_points=20, point=0.0001)
        sim = ExecutionSimulator(cfg)
        b = bar()
        nb = next_bar(o=1.1000)
        order = Order(side="BUY", size=0.1, symbol="EURUSD")
        fill = sim.fill_market(order, b, nb)
        # spread = 20 * 0.0001 = 0.002
        assert fill.price == pytest.approx(1.102)

    def test_sell_no_spread_on_entry(self):
        cfg = default_config(spread_points=20, point=0.0001)
        sim = ExecutionSimulator(cfg)
        b = bar()
        nb = next_bar(o=1.1000)
        order = Order(side="SELL", size=0.1, symbol="EURUSD")
        fill = sim.fill_market(order, b, nb)
        # seller receives bid, no spread adjustment
        assert fill.price == pytest.approx(1.1000)

    def test_commission_applied_on_buy(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="both")
        sim = ExecutionSimulator(cfg)
        b = bar()
        nb = next_bar()
        order = Order(side="BUY", size=0.1, symbol="EURUSD")
        fill = sim.fill_market(order, b, nb)
        assert fill.commission == pytest.approx(0.7)  # 7.0 * 0.1

    def test_fill_preserves_order_id(self):
        sim = ExecutionSimulator(zero_spread_config())
        order = Order(side="BUY", size=0.1, order_id="test123")
        fill = sim.fill_market(order, bar(), next_bar())
        assert fill.order_id == "test123"

    def test_fill_uses_next_bar_timestamp(self):
        sim = ExecutionSimulator(zero_spread_config())
        b = bar(ts="2024-01-01 10:00")
        nb = next_bar(ts="2024-01-01 11:00")
        fill = sim.fill_market(Order(side="BUY", size=0.1), b, nb)
        assert fill.timestamp == "2024-01-01 11:00"


# ---------------------------------------------------------------------------
# fill_limit tests
# ---------------------------------------------------------------------------
class TestFillLimit:
    def test_buy_limit_fills_when_price_reaches_level(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="BUY_LIMIT", level=1.0950, size=0.1)
        b = bar(l=1.0940)  # low <= level
        fill = sim.fill_limit(pending, b)
        assert fill is not None
        assert fill.price == 1.0950

    def test_buy_limit_no_fill_when_price_above(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="BUY_LIMIT", level=1.0940, size=0.1)
        b = bar(l=1.0950)  # low > level
        fill = sim.fill_limit(pending, b)
        assert fill is None

    def test_sell_limit_fills_when_price_reaches_level(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="SELL_LIMIT", level=1.1050, size=0.1)
        b = bar(h=1.1060)  # high >= level
        fill = sim.fill_limit(pending, b)
        assert fill is not None
        assert fill.price == 1.1050

    def test_sell_limit_no_fill_when_price_below(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="SELL_LIMIT", level=1.1060, size=0.1)
        b = bar(h=1.1050)  # high < level
        fill = sim.fill_limit(pending, b)
        assert fill is None


# ---------------------------------------------------------------------------
# fill_stop tests
# ---------------------------------------------------------------------------
class TestFillStop:
    def test_buy_stop_fills_when_price_breaks_level(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="BUY_STOP", level=1.1050, size=0.1)
        b = bar(h=1.1060)
        fill = sim.fill_stop(pending, b)
        assert fill is not None
        assert fill.price == 1.1050

    def test_buy_stop_no_fill_when_price_below(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="BUY_STOP", level=1.1060, size=0.1)
        b = bar(h=1.1050)
        fill = sim.fill_stop(pending, b)
        assert fill is None

    def test_sell_stop_fills_when_price_breaks_level(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="SELL_STOP", level=1.0950, size=0.1)
        b = bar(l=1.0940)
        fill = sim.fill_stop(pending, b)
        assert fill is not None
        assert fill.price == 1.0950

    def test_sell_stop_no_fill_when_price_above(self):
        sim = ExecutionSimulator(zero_spread_config())
        pending = PendingOrder(kind="SELL_STOP", level=1.0940, size=0.1)
        b = bar(l=1.0950)
        fill = sim.fill_stop(pending, b)
        assert fill is None


# ---------------------------------------------------------------------------
# resolve_sl_tp tests
# ---------------------------------------------------------------------------
class TestResolveSlTp:
    def test_sl_hit_long(self):
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="BUY", size=0.1,
                       entry_price=1.1000, entry_time="t", sl_price=1.0950)
        b = bar(l=1.0940)
        result = sim.resolve_sl_tp(pos, b)
        assert result == ("SL", 1.0950)

    def test_tp_hit_long(self):
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="BUY", size=0.1,
                       entry_price=1.1000, entry_time="t", tp_price=1.1050)
        b = bar(h=1.1060)
        result = sim.resolve_sl_tp(pos, b)
        assert result == ("TP", 1.1050)

    def test_sl_first_when_both_crossed_long(self):
        """Conservative: SL fills first when both hit."""
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="BUY", size=0.1,
                       entry_price=1.1000, entry_time="t",
                       sl_price=1.0950, tp_price=1.1050)
        b = bar(h=1.1060, l=1.0940)
        result = sim.resolve_sl_tp(pos, b)
        assert result[0] == "SL"

    def test_no_sl_tp_hit(self):
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="BUY", size=0.1,
                       entry_price=1.1000, entry_time="t",
                       sl_price=1.0900, tp_price=1.1100)
        b = bar()
        result = sim.resolve_sl_tp(pos, b)
        assert result is None

    def test_sl_hit_short(self):
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="SELL", size=0.1,
                       entry_price=1.1000, entry_time="t", sl_price=1.1050)
        b = bar(h=1.1060)
        result = sim.resolve_sl_tp(pos, b)
        assert result == ("SL", 1.1050)

    def test_tp_hit_short(self):
        sim = ExecutionSimulator(zero_spread_config())
        pos = Position(ticket=1, symbol="EURUSD", side="SELL", size=0.1,
                       entry_price=1.1000, entry_time="t", tp_price=1.0950)
        b = bar(l=1.0940)
        result = sim.resolve_sl_tp(pos, b)
        assert result == ("TP", 1.0950)


# ---------------------------------------------------------------------------
# Price helper tests
# ---------------------------------------------------------------------------
class TestPriceHelpers:
    def test_apply_spread_buy(self):
        cfg = default_config(spread_points=20, point=0.0001)
        sim = ExecutionSimulator(cfg)
        assert sim.apply_spread(1.1000, "BUY") == pytest.approx(1.1010)

    def test_apply_spread_sell(self):
        cfg = default_config(spread_points=20, point=0.0001)
        sim = ExecutionSimulator(cfg)
        assert sim.apply_spread(1.1000, "SELL") == pytest.approx(1.0990)

    def test_apply_slippage_no_model(self):
        sim = ExecutionSimulator(zero_spread_config())
        assert sim.apply_slippage(1.1000, "BUY", 0.1) == 1.1000

    def test_apply_slippage_with_model(self):
        def slippage(price, side, size):
            return price + 0.0001
        cfg = zero_spread_config()
        cfg.slippage_model = slippage
        sim = ExecutionSimulator(cfg)
        assert sim.apply_slippage(1.1000, "BUY", 0.1) == pytest.approx(1.1001)

    def test_calc_commission_open(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="both")
        sim = ExecutionSimulator(cfg)
        assert sim.calc_commission(0.1, "open") == pytest.approx(0.7)

    def test_calc_commission_close(self):
        cfg = default_config(commission_per_lot=7.0, commission_apply_on="both")
        sim = ExecutionSimulator(cfg)
        assert sim.calc_commission(0.1, "close") == pytest.approx(0.7)

    def test_calc_swap_no_days(self):
        sim = ExecutionSimulator(zero_spread_config())
        assert sim.calc_swap(10, "BUY") == 0.0

    def test_calc_swap_with_days(self):
        cfg = default_config(swap_long_points=10, swap_short_points=5)
        sim = ExecutionSimulator(cfg)
        # 48 bars / 24 = 2 days
        assert sim.calc_swap(48, "BUY") == pytest.approx(2 * 10 * 0.0001)

    def test_calc_margin(self):
        cfg = default_config(lot_size=100000, leverage=100)
        sim = ExecutionSimulator(cfg)
        assert sim.calc_margin(0.1) == pytest.approx(100.0)

    def test_validate_lot_size_clamps(self):
        cfg = default_config(min_lot=0.01, max_lot=10.0)
        sim = ExecutionSimulator(cfg)
        assert sim.validate_lot_size(0.001) == 0.01
        assert sim.validate_lot_size(100.0) == 10.0

    def test_validate_lot_size_rounds(self):
        cfg = default_config(min_lot=0.01, max_lot=100.0, lot_step=0.01)
        sim = ExecutionSimulator(cfg)
        assert sim.validate_lot_size(0.123) == pytest.approx(0.12)
