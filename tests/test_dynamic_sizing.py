"""
Dynamic sizing ladder wiring for the production chain:

  - MechanismChain snapshot carries size_scale / vol_expansion_detected.
  - preview_current() stays read-only over the sizing histories.
  - rebuild() resets the sizing histories (seek determinism).
  - ReplayEngine scales market + pending order sizes by the current bar's
    size_scale when the pipeline is on, and passes sizes through untouched
    when it is off.
"""
from datetime import datetime, timedelta

from engine.fill_simulation import Order
from engine.mechanism_pipeline import MechanismChain
from engine.replay_engine import ReplayEngine
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration
from layer4_calibration.isotonic_sizing import WalkForwardIsotonicSizer
from state.replay_state import OHLCVBar, ReplayState


def make_bars(n=60, start="2026-08-01 10:00:00", drift=0.0002):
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


def make_engine(bars, pipeline_enabled=True):
    return ReplayEngine(
        data=bars, state=ReplayState(instrument="EURUSD.m"),
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=pipeline_enabled,
    )


def stepped_engine(n=40, pipeline_enabled=True):
    bars = make_bars(n)
    eng = make_engine(bars, pipeline_enabled=pipeline_enabled)
    for _ in range(20):
        eng.step_forward()
    return eng


# ---------------------------------------------------------------------------
# MechanismChain snapshot fields
# ---------------------------------------------------------------------------
def test_snapshot_carries_size_scale_fields():
    # EURUSD.m @1m has no trained binary head -> sensor-only. The expansion rule
    # must be inactive (None), never a fabricated True/False (round 4 contract).
    chain = MechanismChain(symbol="EURUSD.m", timeframe="1m")
    snap = None
    for b in make_bars(30):
        snap = chain.evaluate(b, spread=0.0001)
    assert "size_scale" in snap
    assert "vol_expansion_detected" in snap
    assert 0.0 <= snap["size_scale"] <= 1.5
    assert snap["edl_mode"] == "none"
    assert snap["vol_expansion_detected"] is None
    assert chain._q_rel_history, "sizing history must grow on evaluate()"


def test_preview_current_is_read_only_for_sizing():
    chain = MechanismChain(symbol="EURUSD.m", timeframe="1m")
    for b in make_bars(25):
        chain.evaluate(b, spread=0.0001)
    # Sizing history is the only ladder state left after round 4 (the ATR
    # heuristic was replaced by the binary head's expansion flag).
    before = (len(chain._q_rel_history), len(chain._window),
              chain._settle_counter, len(chain._covered_history))
    for _ in range(3):
        chain.preview_current(spread=0.0001)
    after = (len(chain._q_rel_history), len(chain._window),
             chain._settle_counter, len(chain._covered_history))
    assert after == before


def test_rebuild_resets_sizing_histories():
    chain = MechanismChain(symbol="EURUSD.m", timeframe="1m")
    bars = make_bars(30)
    for b in bars:
        chain.evaluate(b, spread=0.0001)
    assert len(chain._q_rel_history) == 30
    chain.rebuild(bars[:20], spread=0.0001)
    # One q_rel per rebuilt bar (the P-CRC floor keeps quantile_q non-zero).
    assert len(chain._q_rel_history) == 20
    assert len(chain._window) == 20


# ---------------------------------------------------------------------------
# ReplayEngine applies the scale at the order paths
# ---------------------------------------------------------------------------
def test_market_order_scales_with_current_snapshot():
    eng = stepped_engine()
    assert eng.mechanism_chain is not None
    eng.state.update(gate_approved=True)
    eng._last_snapshot["size_scale"] = 0.5
    fill, err = eng.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "" and fill is not None
    assert eng.positions[-1].size == 0.05


def test_pending_order_scales_at_placement():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot["size_scale"] = 0.5
    bar = eng.state.current_bar
    pending = eng.place_pending_order(
        "BUY_LIMIT", level=bar.close - 0.0010, size=0.10, symbol="EURUSD.m",
    )
    assert pending is not None
    assert pending.size == 0.05


def test_scaled_size_never_drops_below_min_lot():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot["size_scale"] = 0.001
    fill, err = eng.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "" and fill is not None
    assert eng.positions[-1].size == 0.01


def test_zero_size_scale_refuses_market_order_instead_of_using_min_lot():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot["size_scale"] = 0.0
    fill, err = eng.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "GATE_BLOCKED" and fill is None
    assert eng.positions == []


def test_zero_size_scale_refuses_pending_order_instead_of_using_min_lot():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot["size_scale"] = 0.0
    bar = eng.state.current_bar
    pending = eng.place_pending_order(
        "BUY_LIMIT", level=bar.close - 0.0010, size=0.10, symbol="EURUSD.m",
    )
    assert pending is None
    assert eng.pending_orders == []


def test_pipeline_off_passes_size_through():
    eng = stepped_engine(pipeline_enabled=False)
    eng.state.update(gate_approved=True)
    # Even a snapshot carrying a scale must be ignored with the pipeline off.
    eng._last_snapshot = {"size_scale": 0.5}
    fill, err = eng.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "" and fill is not None
    assert eng.positions[-1].size == 0.10


def test_engine_state_exposes_size_scale():
    eng = stepped_engine()
    mech = eng.get_state()["mechanism"]
    assert mech is not None
    assert "size_scale" in mech
    assert "vol_expansion_detected" in mech


# ---------------------------------------------------------------------------
# Audit B3 — a pending order must not fill during a gate refusal
# ---------------------------------------------------------------------------
def test_pending_does_not_fill_during_refusal():
    eng = stepped_engine(n=40)
    eng.state.update(gate_approved=True)  # placement-time gate open
    bar = eng.state.current_bar
    pending = eng.place_pending_order(
        "BUY_LIMIT", level=bar.close - 0.0002, size=0.10, symbol="EURUSD.m",
    )
    assert pending is not None
    eng.set_scenario({"feed_stale": True})   # chain refuses the next bar
    eng.step_forward()                  # this bar's low touches the level
    assert eng.state.gate_approved is False
    assert eng.positions == [], "pending filled during a gate refusal"
    assert eng.pending_orders == []
    # Refused pending leaves a counterfactual shadow (blocked_ledger only
    # receives entries once a shadow resolves its TP/SL later).
    assert len(eng._shadow_positions) >= 1, "refused pending must leave a shadow record"


# ---------------------------------------------------------------------------
# Audit B4 — price-unit quantiles must not trip the ~2% relative radius bound
# ---------------------------------------------------------------------------
def make_gold_bars(n=40):
    bars = []
    base = datetime.fromisoformat("2026-08-01T10:00:00")
    price = 2400.0
    for i in range(n):
        ts = (base + timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
        o = price
        c = price + 0.5
        bars.append(OHLCVBar(
            timestamp=ts, open=o, high=max(o, c) + 0.3,
            low=min(o, c) - 0.3, close=c, volume=100.0, symbol="XAUUSD.m",
        ))
        price = c
    return bars


# ---------------------------------------------------------------------------
# Entry-time metadata: the snapshot a size/label came from is the DECISION bar,
# never whichever bar happens to be current when the position closes.
def test_close_uses_entry_snapshot_not_exit_bar():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot = {"regime": "trending", "epistemic_u": 0.21,
                          "m_t": 0.91, "size_scale": 1.0}
    fill, err = eng.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "" and fill is not None
    # The exit bar's snapshot differs on every field.
    eng._last_snapshot = {"regime": "high_volatility", "epistemic_u": 0.77,
                          "m_t": 0.12, "size_scale": 1.0}
    trade = eng.close_position(
        eng.positions[-1].ticket, bar=eng.state.current_bar,
        bar_idx=eng.state.current_bar_index)
    assert trade.regime_at_entry == "trending"
    assert trade.uncertainty_at_entry == 0.21
    assert trade.m_t_at_entry == 0.91


def test_pending_fill_keeps_placement_snapshot():
    eng = stepped_engine()
    eng.state.update(gate_approved=True)
    eng._last_snapshot = {"regime": "ranging", "epistemic_u": 0.30,
                          "m_t": 0.80, "size_scale": 1.0}
    bar = eng.state.current_bar
    pending = eng.place_pending_order(
        "BUY_LIMIT", level=bar.close - 0.0002, size=0.10, symbol="EURUSD.m")
    assert pending is not None
    assert pending.uncertainty_at_entry == 0.30
    # Fill several bars later, after the snapshot moved on.
    eng._last_snapshot = {"regime": "high_volatility", "epistemic_u": 0.70,
                          "m_t": 0.20}
    pos = eng._fill_pending(pending, bar, eng.state.current_bar_index,
                            level=pending.level)
    assert pos.regime_at_entry == "ranging"
    assert pos.uncertainty_at_entry == 0.30
    assert pos.m_t_at_entry == 0.80


# ---------------------------------------------------------------------------
# The deployed sizing map is the walk-forward isotonic ladder, fed by realised
# trade outcomes (decision-bar u), and re-seeded on rebuild.
def test_chain_sizing_is_isotonic_ladder_fed_by_trade_outcomes():
    chain = MechanismChain(symbol="EURUSD.m", timeframe="1m")
    bars = make_bars(30)
    for b in bars:
        chain.evaluate(b, spread=0.0001)
    assert isinstance(chain.sizer, WalkForwardIsotonicSizer)
    # No calibrated u on this instrument -> nominal size, no invented leverage.
    assert chain.last_snapshot["size_scale"] == 1.0
    assert chain.last_snapshot["size_scale_source"] == "nominal_no_u"

    for i in range(420):
        chain.record_trade_outcome(0.20 + (i % 20) * 0.01, loss=(i % 2 == 0))
    assert chain.sizer.ready()
    assert chain.sizer.samples == 420

    chain.rebuild(bars[:20], spread=0.0001, trade_outcomes=[(0.30, True)] * 7)
    assert chain.sizer.samples == 7


def test_isotonic_scale_is_reported_and_bounded_when_u_exists():
    chain = MechanismChain(symbol="XAUUSD.m", timeframe="1H")
    snap = None
    for b in make_gold_bars(30):
        snap = chain.evaluate(b, spread=0.05)
    if snap["edl_mode"] != "binary":
        return  # no trained head in this checkout; sensor-only covered above
    assert snap["size_scale_source"] in ("isotonic", "isotonic_cold_start")
    assert snap["size_scale"] == snap["isotonic_scale"]
    assert 0.5 <= snap["size_scale"] <= 1.5


def test_gold_priced_bars_do_not_trip_radius_refusal():
    # Raw price-unit q (~$0.5+) against max_conformal_radius=0.02 would refuse
    # every bar with CONFORMAL_RADIUS_EXCEEDED on gold. Relative q/price passes.
    chain = MechanismChain(symbol="XAUUSD.m", timeframe="1m")
    snap = None
    for b in make_gold_bars(30):
        snap = chain.evaluate(b, spread=0.05)
    assert snap["refusal_reason"] != "CONFORMAL_RADIUS_EXCEEDED"
    assert snap["s_drift"] > 0.5, f"s_drift={snap['s_drift']} suggests radius exceeded 0.02"
