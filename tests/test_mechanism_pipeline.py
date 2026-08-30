"""
Tests for the MechanismChain (Phase A — full patent-chain integration into the
shared replay engine):

  - Determinism: two identical per-bar runs produce identical snapshots.
  - rebuild(prefix) is bit-identical to a sequential evaluate() run (seek-safe).
  - Scenario injection maps each knob to its Guardian/R-EECR refusal path:
      feed_stale        -> STALE_MARKET_FEED
      spread_mult       -> META_COGNITIVE_SCORE_TOO_LOW
      evidence_conflict -> R_EECR_REFUSAL_MASS
      latency_ms        -> S_feed degradation
  - P-CRC settle loop grows the provenance graph and computes running coverage.
  - ReplayEngine integration: mechanism snapshot in get_state(), scenario flips
    gate_approved, blocked orders become counterfactual shadows, jump rebuilds.
"""
import pytest
from datetime import datetime, timedelta

from engine.mechanism_pipeline import MechanismChain
from engine.replay_engine import ReplayEngine
from engine.fill_simulation import Order
from layer3_regime.classifier import Regime
from state.replay_state import OHLCVBar, ReplayState
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration


def make_bars(n=200, start="2026-08-01 10:00:00", drift=0.0002, step_min=1):
    bars = []
    base = datetime.fromisoformat(start.replace(" ", "T"))
    price = 1.0800
    for i in range(n):
        ts = (base + timedelta(minutes=i * step_min)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + drift
        bars.append(OHLCVBar(
            timestamp=ts, open=o, high=max(o, c) + 0.0005,
            low=min(o, c) - 0.0005, close=c, volume=100.0, symbol="EURUSD.m",
        ))
        price = c
    return bars


def make_chain():
    return MechanismChain(symbol="EURUSD.m", timeframe="1m")


def step_chain(chain, bars, spread=0.0001, start=0, end=None):
    end = len(bars) if end is None else end
    snap = None
    for b in bars[start:end]:
        snap = chain.evaluate(b, spread=spread)
    return snap


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------
def test_chain_is_deterministic():
    bars = make_bars(80)
    a = make_chain()
    b = make_chain()
    sa = step_chain(a, bars)
    sb = step_chain(b, bars)
    assert sa == sb
    assert sa["gate_approved"] is not None


def test_rebuild_matches_sequential_run():
    bars = make_bars(120)
    prefix = bars[:70]
    sequential = make_chain()
    step_chain(sequential, prefix)
    rebuilt = make_chain()
    rebuilt.rebuild(prefix, spread=0.0001)
    assert sequential.last_snapshot == rebuilt.last_snapshot


def test_rebuild_is_idempotent_and_bounded():
    bars = make_bars(200)
    chain = make_chain()
    chain.rebuild(bars[:50])
    snap_a = chain.last_snapshot
    chain.rebuild(bars[:50])
    assert chain.last_snapshot == snap_a


def test_rebuild_matches_sequential_beyond_retention_window():
    # With the SETTLE_WINDOW retention the P-CRC rolls its history, so the
    # determinism invariant must also hold once the window has rolled over.
    from engine.mechanism_pipeline import SETTLE_WINDOW
    bars = make_bars(3 * SETTLE_WINDOW + 20)
    sequential = make_chain()
    step_chain(sequential, bars)
    rebuilt = make_chain()
    rebuilt.rebuild(bars, spread=0.0001)
    assert sequential.last_snapshot == rebuilt.last_snapshot
    assert rebuilt.last_snapshot["provenance_nodes"] == len(bars) - 1
    assert rebuilt.last_snapshot["provenance_retained"] <= SETTLE_WINDOW


def test_tail_rebuild_matches_full_rebuild():
    # jump_to rebuilds only the tail of the prefix (the chain is causal and the
    # P-CRC retains only its last SETTLE_WINDOW records), so a tail rebuild with
    # the right cumulative_base must equal a full-prefix rebuild snapshot.
    from engine.mechanism_pipeline import SETTLE_WINDOW
    bars = make_bars(5 * SETTLE_WINDOW)
    full = make_chain()
    full_snap = full.rebuild(bars, spread=0.0001)
    tail = make_chain()
    tail_bars = bars[-SETTLE_WINDOW - 1:]
    tail_snap = tail.rebuild(
        tail_bars,
        spread=0.0001,
        cumulative_base=max(0, len(bars) - len(tail_bars)),
    )
    assert tail_snap["provenance_nodes"] == full_snap["provenance_nodes"]
    for key in ("prediction", "quantile_q", "ess", "m_t", "regime",
                "interval_lower", "interval_upper", "coverage"):
        assert tail_snap[key] == full_snap[key], key


# ---------------------------------------------------------------------------
# Scenario injection -> refusal paths
# ---------------------------------------------------------------------------
def test_evidence_conflict_spikes_k_and_refusal_mass():
    chain = make_chain()
    bars = make_bars(60)
    snap = step_chain(chain, bars)
    assert snap["conflict_k"] < 0.1  # sources agree on trending data

    chain.set_scenario(evidence_conflict=True)
    snap = chain.evaluate(bars[-1], spread=0.0001)
    assert snap["conflict_k"] > 0.5
    assert snap["refusal_mass"] > 0.5
    assert snap["gate_approved"] is False
    assert snap["refusal_reason"] == "R_EECR_REFUSAL_MASS"


def test_feed_stale_refuses_with_reason():
    chain = make_chain()
    bars = make_bars(60)
    step_chain(chain, bars)
    chain.set_scenario(feed_stale=True)
    snap = chain.evaluate(bars[-1], spread=0.0001)
    assert snap["s_feed"] == 0.0
    assert snap["gate_approved"] is False
    assert snap["refusal_reason"] == "STALE_MARKET_FEED"


def test_spread_blowout_refuses_meta_cognitive():
    chain = make_chain()
    bars = make_bars(60)
    step_chain(chain, bars)
    chain.set_scenario(spread_mult=5.0)
    snap = chain.evaluate(bars[-1], spread=0.0001)
    assert snap["s_feed"] <= 0.1
    assert snap["gate_approved"] is False
    assert snap["refusal_reason"] == "META_COGNITIVE_SCORE_TOO_LOW"


def test_latency_spike_degrades_s_feed():
    chain = make_chain()
    bars = make_bars(60)
    step_chain(chain, bars)
    s_feed_nominal = chain.evaluate(bars[-1], spread=0.0001)["s_feed"]
    chain.set_scenario(latency_ms=1500.0)
    s_feed_degraded = chain.evaluate(bars[-1], spread=0.0001)["s_feed"]
    assert s_feed_degraded < s_feed_nominal
    assert chain.scenario.latency_ms == 1500.0


def test_reset_scenario_restores_nominal():
    chain = make_chain()
    bars = make_bars(60)
    step_chain(chain, bars)
    chain.set_scenario(evidence_conflict=True)
    assert chain.evaluate(bars[-1], spread=0.0001)["gate_approved"] is False
    chain.reset_scenario()
    snap = chain.evaluate(bars[-1], spread=0.0001)
    assert snap["gate_approved"] is True
    assert snap["conflict_k"] < 0.1


def test_scenario_preview_is_read_only_and_shows_effect():
    chain = make_chain()
    bars = make_bars(70)
    before = step_chain(chain, bars[:60])
    chain.set_scenario(evidence_conflict=True)
    prev = chain.preview_current(spread=0.0001)
    assert prev["gate_approved"] is False
    assert prev["refusal_reason"] == "R_EECR_REFUSAL_MASS"
    assert prev["conflict_k"] > 0.5
    # Read-only: real state untouched until the next bar actually steps.
    assert chain.last_snapshot == before
    assert chain.preview_current(spread=0.0001)["bar_index"] == before["bar_index"]
    snap = chain.evaluate(bars[60], spread=0.0001)
    assert snap["gate_approved"] is False
    chain.reset_scenario()
    assert chain.preview_current(spread=0.0001)["gate_approved"] is True


# ---------------------------------------------------------------------------
# P-CRC settle loop
# ---------------------------------------------------------------------------
def test_provenance_graph_grows_and_coverage_computed():
    chain = make_chain()
    bars = make_bars(60)
    nodes = []
    for i, b in enumerate(bars):
        snap = chain.evaluate(b, spread=0.0001)
        nodes.append(snap["provenance_nodes"])
    # Every bar after the first settles a prediction -> node added each bar.
    assert nodes[-1] >= len(bars) - 1
    assert all(nodes[i] <= nodes[i + 1] for i in range(len(nodes) - 1))
    assert chain.last_snapshot["coverage"] is not None
    assert 0.0 <= chain.last_snapshot["coverage"] <= 1.0
    summ = chain.summary()
    assert summ["settled"] == len(bars) - 1
    assert summ["provenance_nodes"] == nodes[-1]


# ---------------------------------------------------------------------------
# ReplayEngine integration
# ---------------------------------------------------------------------------
def make_engine(bars, pipeline_enabled=True):
    state = ReplayState(instrument="EURUSD.m")
    return ReplayEngine(
        data=bars, state=state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=pipeline_enabled,
    )


def test_engine_step_populates_mechanism_snapshot():
    eng = make_engine(make_bars(80))
    for _ in range(40):
        eng.step_forward()
    state = eng.get_state()
    assert state["mechanism"] is not None
    m = state["mechanism"]
    for key in ("conflict_k", "refusal_mass", "quantile_q", "s_feed", "coverage"):
        assert key in m
    assert state["m_t"] is not None
    assert m["provenance_nodes"] > 0
    assert eng.mechanism_chain is not None


def test_engine_scenario_flips_gate_and_blocks_order():
    eng = make_engine(make_bars(120))
    for _ in range(40):
        eng.step_forward()
    eng.set_scenario({"evidence_conflict": True})
    eng.step_forward()
    state = eng.get_state()
    assert state["mechanism"]["refusal_reason"] == "R_EECR_REFUSAL_MASS"
    assert state["gate_approved"] is False
    fill, err = eng.place_order(Order(side="BUY", size=0.01, symbol="EURUSD.m",
                                      tp_price=1.10, sl_price=1.05))
    assert fill is None
    assert err == "GATE_BLOCKED"
    assert len(eng._shadow_positions) == 1
    sh = eng._shadow_positions[0]
    assert sh["blocked_snapshot"]["gate_approved"] is False


def test_engine_jump_rebuilds_mechanism_chain():
    eng = make_engine(make_bars(150))
    for _ in range(20):
        eng.step_forward()
    from datetime import datetime as _dt
    target = _dt.fromisoformat("2026-08-01T10:00:00")
    eng.jump_to(target + timedelta(minutes=90))
    state = eng.get_state()
    assert state["mechanism"] is not None
    assert state["mechanism"]["provenance_nodes"] > 0
    assert state["current_timestamp"] is not None


def test_engine_without_pipeline_has_no_chain():
    eng = make_engine(make_bars(40), pipeline_enabled=False)
    for _ in range(10):
        eng.step_forward()
    assert eng.mechanism_chain is None
    state = eng.get_state()
    assert state["mechanism"] is None
    # Legacy heuristic gate still works.
    assert state["gate_approved"] is not None