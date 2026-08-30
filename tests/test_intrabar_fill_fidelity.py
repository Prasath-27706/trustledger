"""
Phase A — Forex Tester fidelity: intrabar fills over OHLC control ticks.

Covers:
  - tick_generator.control_ticks(): 1-4 deterministic control points + dedupe.
  - fill_simulation.resolve_position_exit(): level fills, conservative
    stop-first tie-break.
  - fill_simulation.resolve_pending_trigger(): buy/sell limit/stop triggers.
  - ReplayEngine intrabar vs next_open fill modes (no same-bar next-open fills).
  - Pending orders opening positions at the level; TP/SL attach on Orders.
"""
import pytest
from datetime import datetime, timedelta

from state.replay_state import OHLCVBar, ReplayState
from engine.tick_generator import ControlTick, control_ticks
from engine.fill_simulation import (
    Order,
    resolve_pending_trigger,
    resolve_position_exit,
)
from engine.replay_engine import ReplayEngine
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration


def bar(ts, o, h, l, c):
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=100.0, symbol="EURUSD.m")


def make_bars(n=60, start="2026-08-01 10:00:00", drift=0.0001):
    bars = []
    base = datetime.fromisoformat(start.replace(" ", "T"))
    price = 1.0800
    for i in range(n):
        ts = (base + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + drift + (0.0002 if i % 2 else -0.0001)
        bars.append(bar(ts, o, max(o, c) + 0.0001, min(o, c) - 0.0001, c))
        price = c
    return bars


def make_engine(bars, initial_balance=10000.0, fill_mode="intrabar"):
    state = ReplayState(instrument="EURUSD.m")
    return ReplayEngine(
        data=bars, state=state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        initial_balance=initial_balance,
        fill_mode=fill_mode,
        pipeline_enabled=False,   # isolate fill logic; gate does not gate fills
    )


# ---------------------------------------------------------------------------
# tick_generator
# ---------------------------------------------------------------------------
def test_control_ticks_normal_bar_four_points():
    # High nearer to Open than Low -> order O, H, L, C
    t = control_ticks(bar("t", 1.0800, 1.0810, 1.0770, 1.0795))
    assert [tick.label for tick in t] == ["O", "H", "L", "C"]
    assert [tick.price for tick in t] == [1.0800, 1.0810, 1.0770, 1.0795]
    assert [tick.index for tick in t] == [0, 1, 2, 3]


def test_control_ticks_dedupes_open_equals_high():
    # O == H -> only 3 ticks
    t = control_ticks(bar("t", 1.0800, 1.0800, 1.0780, 1.0790))
    assert len(t) == 3
    assert t[0].label == "O" and t[0].price == 1.0800
    assert t[-1].label == "C" and t[-1].price == 1.0790
    assert t[1].label == "L"


def test_control_ticks_dedupes_low_equals_close():
    t = control_ticks(bar("t", 1.0800, 1.0820, 1.0790, 1.0790))
    assert len(t) == 3
    # Low and Close coincide -> final tick is the Low value (Close deduped).
    assert t[-1].price == 1.0790
    assert t[-1].label == "L"


def test_control_ticks_doji_single_tick():
    # O == H == L == C -> single tick
    t = control_ticks(bar("t", 1.0800, 1.0800, 1.0800, 1.0800))
    assert len(t) == 1
    assert t[0].label == "O" and t[0].price == 1.0800


def test_control_ticks_four_distinct_values_in_classic_order():
    # Classic OHLC order regardless of proximity to open.
    t = control_ticks(bar("t", 1.0800, 1.0850, 1.0795, 1.0820))
    assert [tick.label for tick in t] == ["O", "H", "L", "C"]


# ---------------------------------------------------------------------------
# resolve_position_exit — conservative intrabar
# ---------------------------------------------------------------------------
def test_buy_tp_hit_fills_at_tp_level():
    b = bar("t", 1.0800, 1.0820, 1.0795, 1.0810)
    assert resolve_position_exit("BUY", sl_price=1.0780, tp_price=1.0815, bar=b) \
        == ("TP", 1.0815)


def test_buy_sl_hit_fills_at_sl_level():
    b = bar("t", 1.0800, 1.0805, 1.0775, 1.0790)
    assert resolve_position_exit("BUY", sl_price=1.0780, tp_price=1.0815, bar=b) \
        == ("SL", 1.0780)


def test_sell_tp_hit_fills_at_tp_level():
    b = bar("t", 1.0800, 1.0805, 1.0775, 1.0790)
    assert resolve_position_exit("SELL", sl_price=1.0810, tp_price=1.0780, bar=b) \
        == ("TP", 1.0780)


def test_sell_sl_hit_fills_at_sl_level():
    b = bar("t", 1.0800, 1.0820, 1.0795, 1.0810)
    assert resolve_position_exit("SELL", sl_price=1.0815, tp_price=1.0780, bar=b) \
        == ("SL", 1.0815)


def test_both_crossed_stop_wins_conservative():
    # BUY: bar low crosses SL AND bar high crosses TP -> SL (worst case) first
    b = bar("t", 1.0800, 1.0820, 1.0775, 1.0810)
    assert resolve_position_exit("BUY", sl_price=1.0780, tp_price=1.0815, bar=b) \
        == ("SL", 1.0780)
    # SELL symmetric
    assert resolve_position_exit("SELL", sl_price=1.0815, tp_price=1.0780, bar=b) \
        == ("SL", 1.0815)


def test_no_exit_when_levels_not_touched():
    b = bar("t", 1.0800, 1.0810, 1.0790, 1.0805)
    assert resolve_position_exit("BUY", sl_price=1.0780, tp_price=1.0820, bar=b) is None
    assert resolve_position_exit("SELL", sl_price=1.0815, tp_price=1.0780, bar=b) is None


# ---------------------------------------------------------------------------
# resolve_pending_trigger
# ---------------------------------------------------------------------------
def test_pending_trigger_all_kinds():
    b = bar("t", 1.0800, 1.0830, 1.0770, 1.0810)
    assert resolve_pending_trigger("BUY_STOP", 1.0825, b) is True
    assert resolve_pending_trigger("BUY_STOP", 1.0840, b) is False
    assert resolve_pending_trigger("BUY_LIMIT", 1.0775, b) is True
    assert resolve_pending_trigger("BUY_LIMIT", 1.0760, b) is False
    assert resolve_pending_trigger("SELL_STOP", 1.0775, b) is True
    assert resolve_pending_trigger("SELL_STOP", 1.0760, b) is False
    assert resolve_pending_trigger("SELL_LIMIT", 1.0825, b) is True
    assert resolve_pending_trigger("SELL_LIMIT", 1.0840, b) is False


# ---------------------------------------------------------------------------
# ReplayEngine: intrabar mode
# ---------------------------------------------------------------------------
def test_intrabar_tp_fills_at_level_not_bar_close():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        # bar with a TP touch far from its close
        bar("2026-08-01 10:03:00", 1.0826, 1.0850, 1.0821, 1.0835),
        bar("2026-08-01 10:04:00", 1.0836, 1.0860, 1.0831, 1.0845),
    ]
    engine = make_engine(bars, fill_mode="intrabar")
    for _ in range(3):
        engine.step_forward()  # cursor on bar 2

    # Place BUY with TP at 1.0845 (fill at bar 3 open 1.0826, exit target 1.0845)
    order = Order(side="BUY", size=0.1, tp_price=1.0845, sl_price=1.0780)
    fill, err = engine.place_order(order)
    assert err == ""
    assert fill.price == bars[3].open  # 1.0826

    engine.step_forward()  # reveal bar 3; its high 1.0850 >= 1.0845 -> TP at level
    engine.step_forward()  # reveal bar 4
    assert len(engine.closed_trades) == 1
    trade = engine.closed_trades[0]
    assert trade.exit_reason == "TP"
    assert trade.exit_price == 1.0845


def test_intrabar_both_crossed_stop_wins():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        # bar that crosses BOTH the SL (1.0790) and TP (1.0830)
        bar("2026-08-01 10:03:00", 1.0826, 1.0835, 1.0785, 1.0820),
    ]
    engine = make_engine(bars, fill_mode="intrabar")
    for _ in range(3):
        engine.step_forward()  # cursor on bar 2

    order = Order(side="BUY", size=0.1, tp_price=1.0830, sl_price=1.0790)
    fill, err = engine.place_order(order)
    assert err == "" and fill.price == bars[3].open

    engine.step_forward()  # reveal bar 3
    assert len(engine.closed_trades) == 1
    trade = engine.closed_trades[0]
    assert trade.exit_reason == "SL"              # conservative: stop wins
    assert trade.exit_price == 1.0790


# ---------------------------------------------------------------------------
# ReplayEngine: next_open mode (strict deferral)
# ---------------------------------------------------------------------------
def test_next_open_never_fills_same_bar():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        # bar 3 touches the TP 1.0830 (high 1.0835); next_open must NOT fill here
        bar("2026-08-01 10:03:00", 1.0826, 1.0835, 1.0821, 1.0830),
        bar("2026-08-01 10:04:00", 1.0825, 1.0830, 1.0820, 1.0827),
    ]
    engine = make_engine(bars, fill_mode="next_open")
    for _ in range(3):
        engine.step_forward()  # cursor on bar 2

    order = Order(side="BUY", size=0.1, tp_price=1.0830, sl_price=1.0780)
    fill, err = engine.place_order(order)
    assert err == "" and fill.price == bars[3].open

    engine.step_forward()  # reveal bar 3 -> TP touched, exit DEFERRED (no close yet)
    assert len(engine.closed_trades) == 0
    assert len(engine.positions) == 1

    engine.step_forward()  # reveal bar 4 -> deferred exit fills at bar 4 OPEN
    assert len(engine.closed_trades) == 1
    trade = engine.closed_trades[0]
    assert trade.exit_reason == "TP"
    assert trade.exit_price == bars[4].open
    assert trade.exit_time == bars[4].timestamp


# ---------------------------------------------------------------------------
# Pending orders
# ---------------------------------------------------------------------------
def test_pending_buy_stop_opens_position_at_level():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        bar("2026-08-01 10:03:00", 1.0826, 1.0840, 1.0821, 1.0835),
    ]
    engine = make_engine(bars, fill_mode="intrabar")
    for _ in range(3):
        engine.step_forward()

    pending = engine.place_pending_order("BUY_STOP", level=1.0835, size=0.1)
    assert pending is not None
    assert pending.side == "BUY"

    engine.step_forward()  # reveal bar 3; high 1.0840 >= 1.0835 -> triggered
    assert len(engine.pending_orders) == 0
    assert len(engine.positions) == 1
    pos = engine.positions[0]
    assert pos.entry_price == 1.0835
    assert pos.entry_time == bars[3].timestamp


def test_pending_buy_limit_does_not_trigger_when_not_touched():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        bar("2026-08-01 10:03:00", 1.0826, 1.0840, 1.0821, 1.0835),
    ]
    engine = make_engine(bars, fill_mode="intrabar")
    for _ in range(3):
        engine.step_forward()

    pending = engine.place_pending_order("BUY_LIMIT", level=1.0780, size=0.1)
    assert pending is not None
    engine.step_forward()  # bar 3 low 1.0821 > 1.0780 -> no trigger
    assert len(engine.positions) == 0
    assert len(engine.pending_orders) == 1


def test_pending_then_sl_tp_apply_intrabar():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825),
        bar("2026-08-01 10:03:00", 1.0826, 1.0850, 1.0821, 1.0840),
        bar("2026-08-01 10:04:00", 1.0841, 1.0860, 1.0836, 1.0850),
    ]
    engine = make_engine(bars, fill_mode="intrabar")
    for _ in range(3):
        engine.step_forward()

    engine.place_pending_order("BUY_STOP", level=1.0835, size=0.1, tp_price=1.0850)
    engine.step_forward()  # bar 3 triggers pending at 1.0835
    assert len(engine.positions) == 1
    engine.step_forward()  # bar 4 high 1.0860 >= 1.0850 -> TP at level
    assert len(engine.closed_trades) == 1
    trade = engine.closed_trades[0]
    assert trade.exit_reason == "TP"
    assert trade.exit_price == 1.0850
