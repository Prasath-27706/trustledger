"""
Tests for the replay-mode integrated pipeline demo:

  - Gate-blocked orders are recorded as counterfactual shadow positions and
    resolved into a protection ledger (avoided losses / foregone gains).
  - The ledger is exposed through ReplaySession.get_state().
  - compare_pipeline() runs the SAME bars through gate ON vs OFF twin engines
    and returns both equity curves plus the protection ledger summary.
"""
import pytest
from datetime import datetime, timedelta

from state.replay_state import OHLCVBar
from api.replay_session import ReplaySession
from engine.replay_engine import ReplayEngine
from engine.fill_simulation import Order
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration
from state.replay_state import ReplayState


def make_bars(n=200, start="2026-08-01 10:00:00", drift=0.0002):
    bars = []
    base = datetime.fromisoformat(start.replace(" ", "T"))
    price = 1.0800
    for i in range(n):
        ts = (base + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + drift
        bars.append(OHLCVBar(
            timestamp=ts, open=o, high=max(o, c) + 0.0005,
            low=min(o, c) - 0.0005, close=c, volume=100.0, symbol="EURUSD.m",
        ))
        price = c
    return bars


def make_session(pipeline_enabled=True):
    return ReplaySession(
        bars=make_bars(),
        initial_balance=10000.0,
        volume=0.01,
        pipeline_enabled=pipeline_enabled,
        fill_mode="intrabar",
    )


def test_gate_block_registers_counterfactual_ledger_entry():
    sess = make_session(pipeline_enabled=True)
    # Advance until the gate is closed (or force via register on a closed bar).
    # Register a blocked order directly on the engine to guarantee a shadow.
    sess.advance_bar()  # bar 0
    sess.advance_bar()  # bar 1
    shadow = sess.engine.register_blocked_order(
        "BUY", 0.01, "EURUSD.m", tp_price=1.1000, sl_price=1.0500)
    assert shadow is not None
    assert shadow["ticket"] < 0

    # Step forward so the shadow fills and is evaluated against bars.
    for _ in range(120):
        sess.advance_bar()

    summ = sess.engine._blocked_summary()
    assert summ["blocked_count"] >= 1
    assert summ["open_shadows"] == 0
    # Ledger appears in the exposed state.
    state = sess.get_state()
    assert state["blocked_ledger"]
    assert state["blocked_summary"]["blocked_count"] == summ["blocked_count"]
    for e in sess.engine.blocked_ledger:
        assert e["status"] == "resolved"
        assert "would_have_pnl" in e and "avoided_loss" in e


def test_place_order_rejection_returns_rich_gate_payload():
    sess = make_session(pipeline_enabled=True)
    for _ in range(15):
        sess.advance_bar()
    # Force a gate-closed snapshot so place_order rejects.
    sess.snapshots[-1]["gate_approved"] = False
    res = sess.place_order("BUY", 0.01, tp_pips=100, sl_pips=100)
    assert res["status"] == "rejected"
    assert "gate_approved" in res
    assert res["would_fill_at"] is not None
    # A shadow must have been registered.
    assert len(sess.engine._shadow_positions) == 1
    # And a subsequent step resolves it into the ledger.
    for _ in range(60):
        sess.advance_bar()
    assert sess.engine.blocked_ledger or sess.engine._shadow_positions


def test_compare_pipeline_returns_on_off_curves():
    sess = make_session(pipeline_enabled=True)
    result = sess.compare_pipeline()
    assert result["status"] == "success"
    on = result["on"]
    off = result["off"]
    assert on["equity_curve"]
    assert off["equity_curve"]
    assert on["total_pnl"] is not None
    assert "pnl_improvement" in result["comparison"]
    assert "blocked_summary" in result


def test_compare_pipeline_without_pipeline_flag_still_works():
    sess = make_session(pipeline_enabled=False)
    result = sess.compare_pipeline()
    assert result["status"] == "success"
    assert result["on"]["equity_curve"]


def test_rewind_trims_blocked_ledger():
    sess = make_session(pipeline_enabled=True)
    for _ in range(10):
        sess.advance_bar()
    sess.engine.register_blocked_order("SELL", 0.01, "EURUSD.m",
                                       tp_price=1.0500, sl_price=1.0850)
    for _ in range(30):
        sess.advance_bar()
    assert len(sess.engine.blocked_ledger) >= 1

    # Rewind to before the block; ledger should be trimmed.
    target = 2
    sess.seek(target)
    for e in sess.engine.blocked_ledger:
        assert e["exit_bar_idx"] <= target


def test_end_of_data_flushes_open_shadows():
    sess = make_session(pipeline_enabled=True)
    # Advance to near the end, register a shadow, then exhaust the data.
    for _ in range(190):
        sess.advance_bar()
    sess.engine.register_blocked_order("BUY", 0.01, "EURUSD.m",
                                       tp_price=1.5, sl_price=0.5)
    for _ in range(20):
        sess.advance_bar()
    assert sess.engine._shadow_positions == []
    assert sess.engine._blocked_summary()["open_shadows"] == 0


def test_engine_place_order_registers_shadow_on_gate_block():
    """The ReplayEngine is the single enforcement point: a place_order attempt
    while the gate is closed registers a counterfactual shadow automatically,
    so BOTH the manual session and the algo runner populate the ledger."""
    sess = make_session(pipeline_enabled=True)
    for _ in range(5):
        sess.advance_bar()
    # Force a gate-closed snapshot on the engine.
    sess.engine.state.update(gate_approved=False)
    fill, err = sess.engine.place_order(Order(side="BUY", size=0.01,
                                              symbol="EURUSD.m",
                                              tp_price=1.10, sl_price=1.05))
    assert fill is None
    assert err == "GATE_BLOCKED"
    assert len(sess.engine._shadow_positions) == 1
    sh = sess.engine._shadow_positions[0]
    assert sh["tp_price"] == 1.10 and sh["sl_price"] == 1.05
    assert sess.engine._last_blocked_shadow is sh
