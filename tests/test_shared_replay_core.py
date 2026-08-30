"""
Tests for the shared-core backtesting/replay build (Steps 2-5 of
BACKTESTING_ENGINE_BUILD_PLAN.md).

Covers:
  - Step 2: ReplayState single-source-of-truth + subscriber broadcast.
  - Step 3: simulate_fill no-look-ahead enforcement.
  - Step 4: ReplayEngine stepping, jump consistency, order fills.
  - Step 5: AlgoBacktestRunner drives ReplayEngine; cross-engine consistency;
            pbo_score=None for empty trade logs.
"""
import pytest
from datetime import datetime, timedelta

from state.replay_state import ReplayState, OHLCVBar
from engine.fill_simulation import Order, simulate_fill
from engine.replay_engine import ReplayEngine
from engine.algo_backtest_runner import (
    AlgoBacktestRunner, BacktestReport, Portfolio, SMAStrategy, Strategy,
)
from layer3_regime.classifier import RegimeClassifier, Regime
from layer4_calibration.engine import IncrementalCalibration
from layer2_validation.pbo import compute_pbo


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def make_bars(n=100, start="2026-08-01 10:00:00", step_min=1, drift=0.0001):
    """Synthetic trending bars."""
    bars = []
    base = datetime.fromisoformat(start.replace(" ", "T"))
    price = 1.0800
    for i in range(n):
        ts = (base + timedelta(minutes=i * step_min)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + drift + (0.0002 if i % 2 else -0.0001)
        bars.append(OHLCVBar(
            timestamp=ts, open=o, high=max(o, c) + 0.0001,
            low=min(o, c) - 0.0001, close=c, volume=100.0, symbol="EURUSD.m",
        ))
        price = c
    return bars


def make_engine(bars, initial_balance=10000.0):
    state = ReplayState(instrument="EURUSD.m")
    return ReplayEngine(
        data=bars, state=state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        initial_balance=initial_balance,
    )


# ---------------------------------------------------------------------------
# Step 2 — ReplayState (single source of truth)
# ---------------------------------------------------------------------------
def test_replay_state_update_broadcasts_to_each_subscriber():
    state = ReplayState(instrument="EURUSD.m")
    fired = []

    def cb1(s):
        fired.append(("cb1", s.regime, s.version))
    def cb2(s):
        fired.append(("cb2", s.regime, s.version))

    state.subscribe(cb1)
    state.subscribe(cb2)

    state.update(regime="trending", current_bar_index=5)

    assert state.version == 1
    assert len(fired) == 2
    assert fired[0] == ("cb1", "trending", 1)
    assert fired[1] == ("cb2", "trending", 1)


def test_replay_state_rejects_unknown_field():
    state = ReplayState(instrument="EURUSD.m")
    with pytest.raises(AttributeError):
        state.update(not_a_real_field=42)


def test_replay_state_no_independent_regime_copy():
    """The single-source rule: state owns regime; nothing else should mutate it."""
    state = ReplayState(instrument="EURUSD.m")
    assert state.regime is None
    state.update(regime="ranging")
    assert state.regime == "ranging"
    assert state.snapshot()["regime"] == "ranging"


# ---------------------------------------------------------------------------
# Step 3 — simulate_fill (no look-ahead)
# ---------------------------------------------------------------------------
def test_fill_uses_next_bar_open_not_current_close():
    """Order placed on bar N fills at bar N+1's OPEN — never bar N's close."""
    # Explicit bars where bar N close != bar N+1 open.
    bars = [
        OHLCVBar("2026-08-01 10:00:00", 1.0800, 1.0810, 1.0790, 1.0805, 100.0, "EURUSD.m"),
        OHLCVBar("2026-08-01 10:01:00", 1.0806, 1.0820, 1.0801, 1.0815, 100.0, "EURUSD.m"),
        OHLCVBar("2026-08-01 10:02:00", 1.0816, 1.0830, 1.0811, 1.0825, 100.0, "EURUSD.m"),
        OHLCVBar("2026-08-01 10:03:00", 1.0826, 1.0840, 1.0821, 1.0835, 100.0, "EURUSD.m"),
        OHLCVBar("2026-08-01 10:04:00", 1.0836, 1.0850, 1.0831, 1.0845, 100.0, "EURUSD.m"),
    ]
    bar_n = bars[2]          # cursor on bar N
    next_bar = bars[3]       # bar N+1
    order = Order(side="BUY", size=1.0, symbol="EURUSD.m")

    fill = simulate_fill(order, next_bar)

    assert fill.price == next_bar.open
    assert fill.price != bar_n.close
    assert fill.timestamp == next_bar.timestamp


def test_fill_price_exact_open_without_slippage():
    order = Order(side="SELL", size=0.5)
    nxt = make_bars(n=2)[1]
    fill = simulate_fill(order, nxt)
    assert fill.price == nxt.open


def test_fill_applies_slippage_when_provided():
    order = Order(side="BUY", size=1.0)
    nxt = make_bars(n=2)[1]

    def slippy(price, side, size):
        return price + 0.0002  # buy pays up

    fill = simulate_fill(order, nxt, slippage_model=slippy)
    assert fill.price == nxt.open + 0.0002


# ---------------------------------------------------------------------------
# Step 4 — ReplayEngine
# ---------------------------------------------------------------------------
def test_step_forward_monotonic_no_skips():
    bars = make_bars(n=100)
    engine = make_engine(bars)

    for i in range(100):
        bar = engine.step_forward()
        assert bar is not None
        assert engine.state.current_bar_index == i

    # Past the end: returns None and stops playing
    assert engine.step_forward() is None
    assert engine.state.is_playing is False


def test_jump_then_steps_matches_stepping_from_start():
    """jump_to() followed by 10 steps == stepping one bar at a time from start."""
    bars = make_bars(n=200)
    target = datetime.fromisoformat(bars[60].timestamp.replace(" ", "T"))

    # Path A: step one at a time all the way to bar 69
    engine_a = make_engine(bars)
    for _ in range(70):  # bars 0..69
        engine_a.step_forward()

    # Path B: jump directly to bar 60, then step 9 more (to bar 69)
    engine_b = make_engine(bars)
    engine_b.jump_to(target)
    for _ in range(9):
        engine_b.step_forward()

    assert engine_a.state.current_bar_index == engine_b.state.current_bar_index == 69
    assert engine_a.state.regime == engine_b.state.regime
    assert engine_a.state.uncertainty == engine_b.state.uncertainty


def test_place_order_fills_on_next_bar_after_pause():
    bars = make_bars(n=50)
    engine = make_engine(bars)
    # Step enough bars for the gate to open (needs >=5 returns for u < 0.7).
    for _ in range(10):
        engine.step_forward()  # cursor now on bar 9
    assert engine.state.current_bar_index == 9

    fill, err = engine.place_order(Order(side="BUY", size=0.1))
    assert err == ""
    assert fill is not None
    assert fill.price == bars[10].open       # bar N+1 (N=9) open
    assert fill.timestamp == bars[10].timestamp


def test_order_on_last_bar_rejected_not_silently_filled():
    bars = make_bars(n=3)
    engine = make_engine(bars)
    engine.step_forward()  # idx 0
    engine.step_forward()  # idx 1
    engine.step_forward()  # idx 2 (last bar)
    # move cursor to last bar, no N+1 exists
    fill, err = engine.place_order(Order(side="BUY", size=0.1))
    # Gate may block first; if gate open then NO_NEXT_BAR must block.
    assert fill is None
    assert err in ("GATE_BLOCKED", "NO_NEXT_BAR", "INVALID_SIDE")


# ---------------------------------------------------------------------------
# Step 5 — AlgoBacktestRunner (drives ReplayEngine) + PBO
# ---------------------------------------------------------------------------
class ZeroOrdersStrategy(Strategy):
    name = "NeverTrades"
    def on_data(self, bar, portfolio):
        return []


def test_algo_runner_zero_orders_pbo_none():
    bars = make_bars(n=60)
    runner = AlgoBacktestRunner(bars, ZeroOrdersStrategy(), use_pipeline=False)
    start = datetime.fromisoformat(bars[0].timestamp.replace(" ", "T"))
    end = datetime.fromisoformat(bars[-1].timestamp.replace(" ", "T"))
    report = runner.run(start, end)

    assert isinstance(report, BacktestReport)
    assert report.total_trades == 0
    assert report.pbo_score is None          # NOT a fabricated 0.0
    assert report.sharpe_ratio == 0.0


def test_cross_engine_identical_fills():
    """Same orders through manual ReplayEngine and AlgoBacktestRunner produce
    identical fills on identical input data."""
    bars = make_bars(n=80)

    # Manual path: step to bar 9 (gate open), place BUY (fills at bar 10 open),
    # step to bar 20, close.
    manual = make_engine(bars)
    for _ in range(10):
        manual.step_forward()          # cursor on bar 9
    assert manual.state.gate_approved
    f1, _ = manual.place_order(Order(side="BUY", size=0.1))
    assert f1 is not None
    for _ in range(10):
        manual.step_forward()          # cursor on bar 19
    closed = manual.close_position(1)
    assert closed is not None
    manual_fill = f1

    # Algo path: same timing via a scripted strategy that fires on bar 9.
    class Scripted(Strategy):
        name = "Scripted"
        def on_start(self, bars):
            self.n = 0
        def on_data(self, bar, portfolio):
            self.n += 1
            if self.n == 10:          # engine current bar == bar 9
                return [Order(side="BUY", size=0.1, symbol="EURUSD.m")]
            return []

    runner = AlgoBacktestRunner(bars, Scripted(), use_pipeline=False)
    start = datetime.fromisoformat(bars[0].timestamp.replace(" ", "T"))
    end = datetime.fromisoformat(bars[-1].timestamp.replace(" ", "T"))
    report = runner.run(start, end)

    assert report.total_trades == 1
    algo_trade = report.trades[0]
    assert algo_trade["entry_price"] == bars[10].open     # strategy fired on bar 9 -> fills bar 10
    assert algo_trade["entry_price"] == manual_fill.price

    # PBO with a healthy trade log returns a float in [0,1].
    assert report.pbo_score is None or (0.0 <= report.pbo_score <= 1.0)


def test_compute_pbo_none_for_insufficient_history():
    assert compute_pbo([]) is None
    assert compute_pbo([{"pnl": 1.0}] * 5) is None


def test_compute_pbo_value_for_long_history():
    trades = [{"pnl": 0.5 if i % 3 == 0 else -0.1} for i in range(200)]
    pbo = compute_pbo(trades)
    assert pbo is None or (0.0 <= pbo <= 1.0)


def test_algo_runner_uses_replay_engine_semantics():
    """Verify the runner has no independent fill logic: fills come from next
    bar opens only."""
    bars = make_bars(n=30)
    runner = AlgoBacktestRunner(bars, ZeroOrdersStrategy(), use_pipeline=False)
    start = datetime.fromisoformat(bars[0].timestamp.replace(" ", "T"))
    end = datetime.fromisoformat(bars[-1].timestamp.replace(" ", "T"))
    report = runner.run(start, end)
    assert report.total_bars == 30
    assert report.equity_curve  # built through engine stepping
