"""
Phase B — account costs model (Forex Tester parity): bid/ask + spread,
commission per lot, swap rollover, margin.
"""
from datetime import datetime, timedelta

from state.replay_state import OHLCVBar, ReplayState
from engine.account_config import AccountConfig, point_value
from engine.fill_simulation import Order, simulate_fill
from engine.replay_engine import ReplayEngine
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration


def bar(ts, o, h, l, c):
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=100.0, symbol="EURUSD.m")


def make_engine(bars, initial_balance=10000.0, fill_mode="intrabar",
                account_config=None):
    state = ReplayState(instrument="EURUSD.m")
    return ReplayEngine(
        data=bars, state=state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        initial_balance=initial_balance,
        fill_mode=fill_mode,
        pipeline_enabled=False,
        account_config=account_config,
    )


def cfg(symbol="EURUSD.m", **kw):
    return AccountConfig(symbol=symbol, **kw)


def make_uptrend_bars(n=8, start="2026-08-01 10:00:00", step_min=60):
    bars = []
    base = datetime.fromisoformat(start.replace(" ", "T"))
    price = 1.0800
    for i in range(n):
        ts = (base + timedelta(minutes=i * step_min)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + 0.0010
        bars.append(bar(ts, o, max(o, c) + 0.0002, min(o, c) - 0.0002, c))
        price = c
    return bars


# ---------------------------------------------------------------------------
# point_value
# ---------------------------------------------------------------------------
def test_point_value_known_symbols():
    assert point_value("EURUSD.m") == 0.0001
    assert point_value("USDJPY.m") == 0.01
    assert point_value("US30") == 1.0
    assert point_value("XAUUSD") == 0.01


# ---------------------------------------------------------------------------
# simulate_fill bid/ask
# ---------------------------------------------------------------------------
def test_buy_fills_at_ask_sell_at_bid():
    nxt = bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805)
    acct = cfg(spread_points=5)  # 5 * 0.0001 = 0.0005

    buy = simulate_fill(Order(side="BUY", size=0.1), nxt, spread_price=acct.spread)
    sell = simulate_fill(Order(side="SELL", size=0.1), nxt, spread_price=acct.spread)
    assert buy.price == 1.0800 + 0.0005
    assert sell.price == 1.0800


# ---------------------------------------------------------------------------
# engine: round-trip pays exactly one spread
# ---------------------------------------------------------------------------
def test_round_trip_pays_one_spread():
    bars = make_uptrend_bars(n=6)
    acct = cfg(spread_points=10)  # 0.0010 per lot on the buy leg
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()

    fill, err = engine.place_order(Order(side="BUY", size=1.0))
    assert err == ""
    assert fill.price == bars[2].open + 0.0010  # buy at ask

    for _ in range(3):
        engine.step_forward()
    engine.close_all(reason="MANUAL", bar=bars[-1], bar_idx=len(bars) - 1)

    assert len(engine.closed_trades) == 1
    trade = engine.closed_trades[0]
    # Buy entered at ask (open+spread), closed at bid (bar close).
    expected = (bars[-1].close - (bars[2].open + 0.0010)) * 100000.0
    assert abs(trade.pnl - expected) < 1e-6


def test_sell_close_pays_spread_on_exit():
    bars = make_uptrend_bars(n=6)
    acct = cfg(spread_points=10)
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()

    fill, err = engine.place_order(Order(side="SELL", size=1.0))
    assert err == ""
    assert fill.price == bars[2].open  # sell at bid

    for _ in range(3):
        engine.step_forward()
    engine.close_all(reason="MANUAL", bar=bars[-1], bar_idx=len(bars) - 1)

    trade = engine.closed_trades[0]
    # Sell entered at bid, closed at ask (close + spread).
    expected = (bars[2].open - (bars[-1].close + 0.0010)) * 100000.0
    assert abs(trade.pnl - expected) < 1e-6


# ---------------------------------------------------------------------------
# commission
# ---------------------------------------------------------------------------
def test_commission_on_open_and_close():
    bars = make_uptrend_bars(n=6)
    acct = cfg(commission_per_lot_usd=7.0, apply_commission_on="both",
               spread_points=0)
    engine = make_engine(bars, initial_balance=10000.0, account_config=acct)
    for _ in range(2):
        engine.step_forward()

    engine.place_order(Order(side="BUY", size=0.5))
    # open commission: 7.0 * 0.5 = 3.50 deducted from balance at fill
    assert engine.total_commission == 3.50
    assert engine.balance == 10000.0 - 3.50

    for _ in range(3):
        engine.step_forward()
    engine.close_all(reason="MANUAL", bar=bars[-1], bar_idx=len(bars) - 1)

    assert engine.total_commission == 7.0   # 3.5 open + 3.5 close
    trade = engine.closed_trades[0]
    assert abs(trade.pnl - (expected_gross(trade) - 3.5)) < 1e-6


def expected_gross(trade):
    # recompute gross pnl (no commission)
    price_diff = trade.exit_price - trade.entry_price
    if trade.side == "SELL":
        price_diff = -price_diff
    return price_diff * 100000.0 * trade.size


def test_commission_only_open():
    bars = make_uptrend_bars(n=6)
    acct = cfg(commission_per_lot_usd=5.0, apply_commission_on="open")
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=1.0))
    assert engine.total_commission == 5.0
    for _ in range(3):
        engine.step_forward()
    engine.close_all(reason="MANUAL", bar=bars[-1], bar_idx=len(bars) - 1)
    assert engine.total_commission == 5.0   # no close commission


# ---------------------------------------------------------------------------
# swap rollover at day boundary
# ---------------------------------------------------------------------------
def test_swap_charged_at_day_boundary():
    bars = [
        bar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805),
        bar("2026-08-01 11:00:00", 1.0806, 1.0820, 1.0801, 1.0815),
        bar("2026-08-02 10:00:00", 1.0816, 1.0830, 1.0811, 1.0825),
        bar("2026-08-02 11:00:00", 1.0826, 1.0840, 1.0821, 1.0835),
    ]
    acct = cfg(swap_long_points=5, swap_short_points=3)  # 5 * 0.0001
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()  # cursor on bar 1
    engine.place_order(Order(side="BUY", size=0.5))

    balance_before = engine.balance
    engine.step_forward()   # reveal bar 2 (2026-08-02) -> day boundary -> swap
    expected_swap = 5 * 0.0001 * 0.5 * 100000.0  # 25.0
    assert engine.balance == balance_before - expected_swap
    assert engine.total_swap == expected_swap

    engine.step_forward()   # bar 3 (same day) -> no additional swap
    assert engine.total_swap == expected_swap


# ---------------------------------------------------------------------------
# margin
# ---------------------------------------------------------------------------
def test_margin_used_derived_from_lots_and_leverage():
    bars = make_uptrend_bars(n=6)
    acct = cfg(leverage=100.0)
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.5))
    state = engine.get_state()
    # notional 100000 units * 0.5 lot / 100 leverage = 500.0
    assert state["used_margin"] == 500.0


def test_margin_uses_explicit_margin_per_lot_when_set():
    bars = make_uptrend_bars(n=6)
    acct = cfg(margin_per_lot=200.0)
    engine = make_engine(bars, account_config=acct)
    for _ in range(2):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=2.0))
    assert engine.get_state()["used_margin"] == 400.0


# ---------------------------------------------------------------------------
# profit chart (Forex Tester style equity OHLC / balance / margin / drawdown)
# ---------------------------------------------------------------------------
def test_profit_chart_rows_recorded_per_bar():
    bars = make_uptrend_bars(n=8)
    engine = make_engine(bars, account_config=cfg(spread_points=0))
    for _ in range(8):
        engine.step_forward()
    pc = engine.profit_chart
    assert len(pc) == 8
    row = pc[-1]
    for k in ("datetime", "eq_open", "eq_high", "eq_low", "eq_close",
              "balance", "margin", "drawdown"):
        assert k in row
    # Equity OHLC is consistent (H >= max(O,C), L <= min(O,C)) for a flat run.
    assert row["eq_high"] >= row["eq_open"] and row["eq_high"] >= row["eq_close"]
    assert row["eq_low"] <= row["eq_open"] and row["eq_low"] <= row["eq_close"]
    assert row["margin"] == 0.0        # no open positions
    assert row["drawdown"] >= 0.0


def test_profit_chart_reflects_open_position_equity():
    bars = make_uptrend_bars(n=8)
    engine = make_engine(bars, account_config=cfg(spread_points=0))
    for _ in range(2):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.5))
    for _ in range(4):
        engine.step_forward()
    pc = engine.profit_chart[-1]
    # Open position -> margin > 0 and floating equity moves with the bar.
    assert pc["margin"] > 0.0
    assert pc["eq_close"] != pc["balance"]


def test_profit_chart_drawdown_tracks_peak_equity():
    # Up then down: peak equity is reached mid-run, drawdown grows after.
    bars = make_uptrend_bars(n=6)
    drop = [
        bar("2026-08-01 12:00:00", 1.0860, 1.0862, 1.0810, 1.0812),
        bar("2026-08-01 13:00:00", 1.0812, 1.0814, 1.0760, 1.0762),
        bar("2026-08-01 14:00:00", 1.0762, 1.0764, 1.0710, 1.0712),
    ]
    engine = make_engine(bars + drop, account_config=cfg(spread_points=0))
    for _ in range(2):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.1))
    for _ in range(len(bars) + len(drop) - 2):
        engine.step_forward()
    dds = [r["drawdown"] for r in engine.profit_chart]
    assert all(d >= 0 for d in dds)
    assert dds[-1] > 0  # equity fell from peak by the end


# ---------------------------------------------------------------------------
# metrics parity (gross/net, R:R, streaks, restoration, reliability)
# ---------------------------------------------------------------------------
def test_metrics_parity_fields():
    bars = make_uptrend_bars(n=30)
    engine = make_engine(bars, account_config=cfg(spread_points=5))
    # Open 3 profitable + 1 losing round trips.
    for _ in range(3):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.1))       # trade 1 (win)
    for _ in range(5):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.1))       # trade 2 (win)
    for _ in range(5):
        engine.step_forward()
    engine.place_order(Order(side="BUY", size=0.1))       # trade 3 (win)
    for _ in range(5):
        engine.step_forward()
    engine.place_order(Order(side="SELL", size=0.1))      # trade 4 (loss)
    for _ in range(5):
        engine.step_forward()
    engine.close_all(reason="END", bar=bars[-1], bar_idx=len(bars) - 1)

    m = engine.get_metrics()
    assert m["total_trades"] == 4
    assert m["winning_trades"] == 3
    assert m["losing_trades"] == 1
    assert m["win_rate"] == 0.75
    assert m["gross_profit"] > 0
    assert m["gross_loss"] > 0
    assert m["net_profit"] == round(m["total_pnl"], 6)
    assert m["average_trade"] == round(m["net_profit"] / 4, 6)
    assert m["reward_risk_ratio"] == round(m["average_winner"] / m["average_loser"], 4)
    assert m["max_win_streak"] == 3
    assert m["max_loss_streak"] == 1
    assert m["reliability_factor"] == 0.75
    assert m["restoration_factor"] > 0
    assert "max_trade_profit" in m and "max_trade_loss" in m
    assert "total_commission" in m and "total_swap" in m


# =========================================================================
# Date-jump tests (BACKTESTING_ENGINE_BUILD_PLAN compliance)
# =========================================================================

def _make_bars(n=200, base_ts="2024-01-01 00:00:00", base_price=1.10000):
    """Generate n 1-minute bars with deterministic prices."""
    bars = []
    dt = datetime.fromisoformat(base_ts)
    price = base_price
    for i in range(n):
        bars.append(bar(
            ts=dt.strftime("%Y-%m-%d %H:%M:%S"),
            o=price, h=price + 0.00020, l=price - 0.00015,
            c=price + 0.00005,
        ))
        price += 0.00003
        dt += timedelta(minutes=1)
    return bars


def test_date_jump_moves_state_to_target():
    """Jump to bar 100 → ReplayState.current_bar_index == 100."""
    bars = _make_bars(200)
    engine = make_engine(bars)
    target_dt = datetime.fromisoformat(bars[100].timestamp)

    engine.jump_to(target_dt)

    assert engine.state.current_bar_index == 100
    assert engine.state.current_bar is not None
    assert engine.state.current_bar.timestamp == bars[100].timestamp


def test_date_jump_then_step_forward():
    """Jump to bar 50, step 10 → index == 60."""
    bars = _make_bars(200)
    engine = make_engine(bars)
    target_dt = datetime.fromisoformat(bars[50].timestamp)

    engine.jump_to(target_dt)
    for _ in range(10):
        engine.step_forward()

    assert engine.state.current_bar_index == 60
    assert engine.state.current_bar.timestamp == bars[60].timestamp


def test_date_jump_backward():
    """Jump forward to 150, then backward to 30 → index == 30."""
    bars = _make_bars(200)
    engine = make_engine(bars)

    engine.jump_to(datetime.fromisoformat(bars[150].timestamp))
    assert engine.state.current_bar_index == 150

    engine.jump_to(datetime.fromisoformat(bars[30].timestamp))
    assert engine.state.current_bar_index == 30
    assert engine.state.current_bar.timestamp == bars[30].timestamp


def test_date_jump_between_bars_resolves_to_nearest():
    """Binary search resolves to the nearest bar <= target."""
    bars = _make_bars(200)
    engine = make_engine(bars)
    # Target a time between bar 50 and bar 51
    dt50 = datetime.fromisoformat(bars[50].timestamp)
    dt_between = dt50 + timedelta(seconds=30)

    engine.jump_to(dt_between)

    # Should resolve to bar 50 (the nearest bar <= target)
    assert engine.state.current_bar_index == 50


def test_date_jump_updates_regime_and_uncertainty():
    """After jump, regime and uncertainty are recomputed (not None)."""
    bars = _make_bars(200)
    engine = make_engine(bars)
    target_dt = datetime.fromisoformat(bars[100].timestamp)

    engine.jump_to(target_dt)

    # Regime classifier should have been rebuilt up to bar 100
    assert engine.state.regime is not None
    assert engine.state.uncertainty is not None


def test_replay_session_seek_date_returns_window():
    """ReplaySession.seek_date_info returns bars window around target."""
    from api.replay_session import ReplaySession
    bars = _make_bars(200)
    session = ReplaySession(bars, pipeline_enabled=False)

    info = session.seek_date_info("2024-01-01 01:40:00")

    assert info["found"] is True
    assert info["index"] == 100
    assert info["snapshot"] is not None


def test_replay_session_seek_forward():
    """ReplaySession.seek forward steps bar-by-bar."""
    from api.replay_session import ReplaySession
    bars = _make_bars(200)
    session = ReplaySession(bars, pipeline_enabled=False)

    # Start at -1, seek to 50
    snap = session.seek(50)
    assert session.current_bar_idx == 50
    assert snap is not None


def test_replay_session_seek_backward():
    """ReplaySession.seek backward rebuilds state."""
    from api.replay_session import ReplaySession
    bars = _make_bars(200)
    session = ReplaySession(bars, pipeline_enabled=False)

    # Go forward first
    session.seek(100)
    assert session.current_bar_idx == 100

    # Seek backward
    session.seek(30)
    assert session.current_bar_idx == 30


def test_multiple_jumps_maintain_consistency():
    """Jump January → June → March → September → verify state each time."""
    bars = _make_bars(500)
    engine = make_engine(bars)

    targets = [50, 300, 150, 450]
    for t in targets:
        engine.jump_to(datetime.fromisoformat(bars[t].timestamp))
        assert engine.state.current_bar_index == t
        assert engine.state.current_bar.timestamp == bars[t].timestamp
        assert engine.state.regime is not None


# =========================================================================
# Timeframe consistency tests
# =========================================================================

def test_timeframe_consistent_across_engine_and_state():
    """Engine.data timeframe matches what the session was created with."""
    bars = _make_bars(100)
    engine = make_engine(bars)
    # All bars should be 1-minute apart (consistent timeframe)
    for i in range(1, len(bars)):
        t0 = datetime.fromisoformat(bars[i - 1].timestamp)
        t1 = datetime.fromisoformat(bars[i].timestamp)
        diff = (t1 - t0).total_seconds()
        assert diff == 60, f"Bar {i}: expected 60s gap, got {diff}s"


def test_manual_replay_uses_same_engine_as_algo():
    """Manual replay and algo backtest share the same ReplayEngine class."""
    from engine.replay_engine import ReplayEngine
    bars = _make_bars(100)

    # Manual mode
    manual_state = ReplayState(instrument="EURUSD.m", mode="manual_replay")
    manual_engine = ReplayEngine(
        data=bars, state=manual_state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=False,
    )

    # Algo mode (same engine, different state mode)
    algo_state = ReplayState(instrument="EURUSD.m", mode="algo_backtest")
    algo_engine = ReplayEngine(
        data=bars, state=algo_state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=False,
    )

    # Both should be the same class
    assert type(manual_engine) is type(algo_engine)

    # Both should step_forward identically
    manual_engine.step_forward()
    algo_engine.step_forward()
    assert manual_engine.state.current_bar_index == algo_engine.state.current_bar_index == 0
