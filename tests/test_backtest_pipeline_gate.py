"""
Regression tests for research_suite.backtest_engine.TrustLedgerPipeline.

Covers the two confirmed bugs + sizing wiring:
  - P0: guardian call used a nonexistent `evaluate()` -> m_t was pinned to 0.0
    and the gate condition was inverted; now `inspect_decision()` decides.
  - P1: P-CRC was never fed (record_execution never called) so the conformal
    band was the constant close +/- 1.0; now settled per bar at bar-epoch time.
  - Dynamic sizing: PipelineSnapshot.size_scale exists, is bounded, and the
    algo/manual engines apply it (pipeline-on only).
"""
import math
import time

import pytest

from research_suite.backtest_engine import (
    AlgoBacktestEngine,
    Bar,
    ManualBacktestEngine,
    PipelineSnapshot,
    TrustLedgerPipeline,
)

GUARDIAN_REASONS = {
    "approved",
    "STALE_MARKET_FEED",
    "CONFORMAL_RADIUS_EXCEEDED",
    "HIGH_EPISTEMIC_UNCERTAINTY",
    "LOW_VOLATILITY_EXPANSION",
    "META_COGNITIVE_SCORE_TOO_LOW",
}


def make_bars(n=60, base=1.0800, symbol="EURUSD.m"):
    bars = []
    px = base
    for i in range(n):
        ts = f"2024-03-{1 + i // 24:02d} {(i % 24):02d}:00:00"
        o = px
        c = px + 0.0004 * math.sin(i / 3.0)
        bars.append(Bar(
            timestamp=ts, open=o, high=max(o, c) + 0.0006,
            low=min(o, c) - 0.0006, close=c, volume=100.0, symbol=symbol,
        ))
        px = c
    return bars


def run_pipeline(n=40):
    pipe = TrustLedgerPipeline()
    snaps = [pipe.process_bar(b) for b in make_bars(n)]
    return pipe, snaps


# ---------------------------------------------------------------------------
# P0 — guardian actually consulted, gate delegates to its verdict
# ---------------------------------------------------------------------------
def test_guardian_is_actually_consulted():
    _, snaps = run_pipeline(40)
    assert any(s.m_t != 0.0 for s in snaps), "m_t pinned to 0.0 => guardian never ran"
    assert all(s.gate_reason in GUARDIAN_REASONS for s in snaps)
    assert not any(s.gate_reason == "guardian_error" for s in snaps)


def test_high_m_t_bars_are_approved():
    # The old inverted rule refused bars with m_t > 0.6 (the safest bars).
    _, snaps = run_pipeline(40)
    high = [s for s in snaps if s.m_t >= 0.65]
    assert high, "expected at least one bar with m_t >= 0.65"
    assert all(s.gate_approved for s in high)
    assert all(s.gate_reason == "approved" for s in high)


def test_refusal_reasons_come_from_guardian_vocabulary():
    # Old code produced f"u=... m_t=..." strings; those must be gone.
    _, snaps = run_pipeline(40)
    for s in snaps:
        assert not s.gate_reason.startswith("u=")


# ---------------------------------------------------------------------------
# P1 — P-CRC fed per bar, real band, bar-epoch timebase
# ---------------------------------------------------------------------------
def test_pcrc_history_grows_and_band_is_real():
    pipe, snaps = run_pipeline(30)
    assert len(pipe._pcrc._history) == 29  # first bar seeds, every later bar settles
    last = snaps[-1]
    width = last.conformal_upper - last.conformal_lower
    assert width > 0.0
    assert width < 0.5, f"band still the constant +/-1.0? width={width}"


def test_conformal_timebase_is_bar_epoch_not_wall_clock():
    pipe = TrustLedgerPipeline()
    bars = make_bars(15)
    for b in bars:
        pipe.process_bar(b)
    rec_ts = pipe._pcrc._history[0].timestamp
    expected = TrustLedgerPipeline._bar_epoch(bars[1].timestamp)
    assert rec_ts == pytest.approx(expected, abs=1e-6)
    # Bars are dated 2024 — nothing should sit near the wall clock.
    assert abs(rec_ts - time.time()) > 86400


# ---------------------------------------------------------------------------
# Dynamic sizing (legacy pipeline)
# ---------------------------------------------------------------------------
def test_size_scale_is_bounded_and_warmup_is_neutral():
    _, snaps = run_pipeline(60)
    assert snaps[0].size_scale == 1.0
    assert all(0.0 < s.size_scale <= 1.5 for s in snaps)


def test_algo_engine_applies_size_scale_and_entry_metadata():
    bar = make_bars(1)[0]
    eng = AlgoBacktestEngine(use_pipeline=True)
    eng._last_snap = PipelineSnapshot(
        bar_index=0, timestamp=bar.timestamp, symbol=bar.symbol, price=bar.close,
        size_scale=0.5, m_t=0.9, regime="trending", epistemic_u=0.1,
    )
    eng._open_trade("BUY", 0.10, bar, 0)
    t = eng._open_trades[-1]
    assert t.volume == 0.05
    assert t.m_t_at_entry == 0.9
    assert t.regime_at_entry == "trending"
    assert t.uncertainty_at_entry == 0.1


def test_algo_engine_pipeline_off_is_untouched():
    bar = make_bars(1)[0]
    eng = AlgoBacktestEngine(use_pipeline=False)
    eng._open_trade("BUY", 0.10, bar, 0)
    t = eng._open_trades[-1]
    assert t.volume == 0.10
    assert t.m_t_at_entry == 0.0


def test_manual_engine_applies_size_scale():
    eng = ManualBacktestEngine(pipeline_enabled=True)
    eng.load_bars(make_bars(5))
    eng.advance_bar()
    eng.snapshots[-1].update(gate_approved=True, gate_reason="approved", size_scale=0.5)
    res = eng.place_order("BUY", volume=0.10)
    assert res["status"] == "success"
    assert res["volume"] == 0.05
    assert res["size_scale"] == 0.5


def test_manual_engine_gate_still_rejects():
    eng = ManualBacktestEngine(pipeline_enabled=True)
    eng.load_bars(make_bars(5))
    eng.advance_bar()
    eng.snapshots[-1].update(gate_approved=False, gate_reason="STALE_MARKET_FEED")
    res = eng.place_order("BUY", volume=0.10)
    assert res["status"] == "rejected"
    assert "STALE_MARKET_FEED" in res["message"]


def test_manual_engine_pipeline_off_is_untouched():
    eng = ManualBacktestEngine(pipeline_enabled=False)
    eng.load_bars(make_bars(5))
    eng.advance_bar()
    res = eng.place_order("BUY", volume=0.10)
    assert res["status"] == "success"
    assert res["volume"] == 0.10
    assert res["size_scale"] == 1.0
