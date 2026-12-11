"""End-to-end verification tests for the 19-D stationary BarEDL + causal
OnlineBayesMeta + WalkForwardIsotonicSizer risk gate across MechanismChain
and ReplayEngine.
"""
from datetime import datetime, timedelta
from pathlib import Path
import math

import numpy as np
import pytest

from engine.fill_simulation import Order
from engine.mechanism_pipeline import MechanismChain
from engine.replay_engine import ReplayEngine
from layer3_regime.binary_edl import BinaryExpansionHead
from layer3_regime.classifier import RegimeClassifier
from layer3_regime.online_bayes_meta import (
    OnlineBayesMeta,
    fit_bayes_logreg_laplace,
)
from layer3_regime.stationary_features import (
    MIN_WARMUP_BARS,
    N_FEATURES_19F,
    StationaryFeatureStream,
    extract_stationary_features_batch,
)
from layer4_calibration.engine import IncrementalCalibration
from state.replay_state import OHLCVBar, ReplayState

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"


def _make_bars(
    n: int = 320,
    start_price: float = 1900.0,
    amp: float = 4.0,
    symbol: str = "XAUUSD.m",
    seed: int = 123,
):
    rng = np.random.default_rng(seed)
    base = datetime(2024, 1, 2, 0, 0, 0)
    bars = []
    price = float(start_price)
    for i in range(n):
        ts = (base + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S")
        drift = 0.0005 * amp * math.sin(i / 17.0)
        ret = drift + float(rng.normal(0.0, amp * 0.45))
        o = price
        c = max(start_price * 0.25, o + ret)
        wick = abs(float(rng.normal(0.0, amp * 0.35))) + amp * 0.15
        h = max(o, c) + wick
        l = max(1e-6, min(o, c) - wick)
        vol = 100.0 + float(rng.integers(10, 200))
        bars.append(
            OHLCVBar(
                timestamp=ts,
                open=o,
                high=h,
                low=l,
                close=c,
                volume=vol,
                symbol=symbol,
            )
        )
        price = c
    return bars


# ----------------------------------------------------------------------
# 1. Stationary 19-D stream vs batch parity + scale invariance
# ----------------------------------------------------------------------
def test_stationary_stream_matches_batch_bit_for_bit():
    bars = _make_bars(320, start_price=2150.0, amp=3.5)
    opens = [b.open for b in bars]
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    vols = [b.volume for b in bars]
    tss = [b.timestamp for b in bars]

    X_batch, valid, _ = extract_stationary_features_batch(
        opens, highs, lows, closes, vols, tss
    )
    assert X_batch.shape == (len(bars), N_FEATURES_19F)
    assert not valid[: MIN_WARMUP_BARS - 1].any()
    assert valid[MIN_WARMUP_BARS - 1 :].all()

    stream = StationaryFeatureStream()
    max_diff = 0.0
    for i, b in enumerate(bars):
        vec = stream.push_bar(b)
        if i < MIN_WARMUP_BARS - 1:
            assert vec is None
        else:
            assert vec is not None
            assert np.all(np.isfinite(vec))
            diff = float(np.max(np.abs(vec - X_batch[i])))
            max_diff = max(max_diff, diff)
            assert np.allclose(stream.current(), vec, atol=1e-12)

    assert max_diff < 1e-12, f"stream vs batch drift: {max_diff}"


def test_stationary_features_price_scale_invariant():
    bars_1k = _make_bars(280, start_price=1000.0, amp=2.0, seed=77)
    scale = 4.0  # $1,000 -> $4,000
    X1, v1, _ = extract_stationary_features_batch(
        [b.open for b in bars_1k],
        [b.high for b in bars_1k],
        [b.low for b in bars_1k],
        [b.close for b in bars_1k],
        [b.volume for b in bars_1k],
        [b.timestamp for b in bars_1k],
    )
    X4, v4, _ = extract_stationary_features_batch(
        [b.open * scale for b in bars_1k],
        [b.high * scale for b in bars_1k],
        [b.low * scale for b in bars_1k],
        [b.close * scale for b in bars_1k],
        [b.volume for b in bars_1k],
        [b.timestamp for b in bars_1k],
    )
    assert np.array_equal(v1, v4)
    max_diff = float(np.max(np.abs(X1[v1] - X4[v4])))
    assert max_diff < 1e-9, f"scale invariance broken across $1k vs $4k: {max_diff}"


# ----------------------------------------------------------------------
# 2. Pure-NumPy BinaryExpansionHead (19F LN+SiLU) vs PyTorch parity
# ----------------------------------------------------------------------
@pytest.mark.parametrize("model_name", ["1h", "4h", "xauusd_1h"])
def test_saved_binary_heads_numpy_vs_torch_parity(model_name):
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    torch.set_num_threads(2)
    mdir = MODELS_DIR / model_name
    head = BinaryExpansionHead(str(mdir))
    assert head.input_dim == N_FEATURES_19F
    assert head.has_layernorm is True

    # Build PyTorch mirror of the saved NumPy weights
    net = nn.Sequential(
        nn.Linear(N_FEATURES_19F, head.W1.shape[1]),
        nn.LayerNorm(head.W1.shape[1]),
        nn.SiLU(),
        nn.Dropout(0.0),
        nn.Linear(head.W1.shape[1], head.W2.shape[1]),
        nn.LayerNorm(head.W2.shape[1]),
        nn.SiLU(),
        nn.Dropout(0.0),
        nn.Linear(head.W2.shape[1], 2),
    )
    with torch.no_grad():
        net[0].weight.copy_(torch.from_numpy(head.W1.T.copy()).float())
        net[0].bias.copy_(torch.from_numpy(head.b1.reshape(-1).copy()).float())
        net[1].weight.copy_(torch.from_numpy(head.ln1_w.reshape(-1).copy()).float())
        net[1].bias.copy_(torch.from_numpy(head.ln1_b.reshape(-1).copy()).float())
        net[4].weight.copy_(torch.from_numpy(head.W2.T.copy()).float())
        net[4].bias.copy_(torch.from_numpy(head.b2.reshape(-1).copy()).float())
        net[5].weight.copy_(torch.from_numpy(head.ln2_w.reshape(-1).copy()).float())
        net[5].bias.copy_(torch.from_numpy(head.ln2_b.reshape(-1).copy()).float())
        net[8].weight.copy_(torch.from_numpy(head.W3.T.copy()).float())
        net[8].bias.copy_(torch.from_numpy(head.b3.reshape(-1).copy()).float())
    net.eval()

    rng = np.random.default_rng(101)
    # Generate test inputs spanning typical and clip_z boundary regimes
    X_raw = head.mu + rng.normal(0.0, 2.5, size=(12, N_FEATURES_19F)) * head.sigma
    z = (X_raw - head.mu) / head.sigma
    if head.clip_z is not None:
        z = np.clip(z, -head.clip_z, head.clip_z)

    max_u_diff = 0.0
    max_p_diff = 0.0
    with torch.no_grad():
        alphas = F.softplus(net(torch.from_numpy(z.astype(np.float32)))) + 1.0
        S_t = alphas.sum(dim=1).numpy()
        p_t = (alphas[:, 1] / alphas.sum(dim=1)).numpy()
        u_t = (2.0 / S_t)

    for i in range(len(X_raw)):
        out = head.predict(X_raw[i])
        max_u_diff = max(max_u_diff, abs(out.u - float(u_t[i])))
        max_p_diff = max(max_p_diff, abs(out.p_expand - float(p_t[i])))

    assert max_u_diff < 1e-5, f"{model_name} u mismatch: {max_u_diff}"
    assert max_p_diff < 1e-5, f"{model_name} p_expand mismatch: {max_p_diff}"


# ----------------------------------------------------------------------
# 3. OnlineBayesMeta stability, Laplace OOD uncertainty, IRLS accuracy
# ----------------------------------------------------------------------
def test_online_bayes_meta_irls_ood_and_singularity_stability():
    rng = np.random.default_rng(99)
    meta = OnlineBayesMeta(min_samples=30, refit_every=10, reg_lambda=10.0, ucb_lambda=0.25, clip_z=6.0)
    assert meta.ready() is False
    assert meta.predict(np.zeros(6)) is None

    # Create data with two constant columns + signal columns to verify singular/zero-std stability
    X = rng.normal(0.0, 1.0, size=(80, 6))
    X[:, 2] = 5.0  # constant column
    X[:, 5] = 0.0  # zero column
    logits = 1.4 * X[:, 0] - 0.9 * X[:, 1]
    probs = 1.0 / (1.0 + np.exp(-logits))
    y = rng.binomial(1, probs)

    for i in range(29):
        meta.observe(X[i], bool(y[i]))
        assert meta.ready() is False

    meta.observe(X[29], bool(y[29]))
    assert meta.ready() is True
    assert meta.samples == 30

    # Continue observing to 80
    for i in range(30, 80):
        meta.observe(X[i], bool(y[i]))
    assert meta.samples == 80

    # Verify stored w, cov match fit_bayes_logreg_laplace directly
    mu = X.mean(axis=0)
    sigma = np.maximum(X.std(axis=0), 1e-8)
    X_n = np.clip((X - mu) / sigma, -6.0, 6.0)
    w_ref, cov_ref = fit_bayes_logreg_laplace(X_n, y.astype(np.float64), reg_lambda=10.0)
    assert np.allclose(meta._w, w_ref, atol=1e-10)
    assert np.allclose(meta._cov, cov_ref, atol=1e-10)

    # In-distribution vs OOD point: clipped extreme feature must have higher Laplace epistemic uncertainty
    in_dist = np.zeros(6)
    in_dist[2] = 5.0
    ood_point = np.array([10.0, -10.0, 5.0, 10.0, -10.0, 0.0])
    out_in = meta.predict(in_dist)
    out_ood = meta.predict(ood_point)
    assert out_in is not None and out_ood is not None
    assert 0.0 < out_in.p_loss < 1.0
    assert 0.0 < out_ood.u_epi < 1.0
    assert out_ood.u_epi > out_in.u_epi
    assert math.isclose(out_ood.risk_ucb, out_ood.p_loss + 0.25 * out_ood.u_epi, rel_tol=1e-12)

    # Non-finite input returns None cleanly without corrupting state
    assert meta.predict([float("nan")] * 6) is None
    meta.observe([float("inf")] * 6, True)
    assert meta.samples == 80


# ----------------------------------------------------------------------
# 4. MechanismChain + ReplayEngine end-to-end causality & seek determinism
# ----------------------------------------------------------------------
def test_mechanism_chain_predictive_veto_and_precedence():
    bars = _make_bars(80, start_price=1950.0, amp=3.0)
    chain = MechanismChain(symbol="XAUUSD.m", timeframe="1H", predictive_risk_veto=True)

    last_snap = None
    for b in bars:
        last_snap = chain.evaluate(b, spread=0.35)
    assert last_snap is not None
    assert last_snap["edl_mode"] == "binary"
    assert last_snap["meta_features"] is not None
    assert len(last_snap["meta_features"]) == N_FEATURES_19F + 2  # 19F + [p_expand, u]

    # Pre-check preview_current does not mutate _feature_stream or sample counts
    before_count = chain._feature_stream.count
    before_samples = chain.online_meta.samples
    prev = chain.preview_current(spread=0.35)
    assert prev is not None
    assert chain._feature_stream.count == before_count
    assert chain.online_meta.samples == before_samples

    # Feed >=320 smooth risk-ordered outcomes so the 80th percentile cut lies
    # cleanly below an extreme upper-tail query (calibrated P(loss) strictly > cut).
    rng = np.random.default_rng(7)
    for k in range(360):
        # Continuous difficulty s in [-2, +2], concentrated below +1.0
        s = float(rng.normal(0.0, 1.0))
        f = np.zeros(N_FEATURES_19F + 2, dtype=np.float64)
        f[0] = s
        f[1] = 0.5 * s
        prob_loss = 1.0 / (1.0 + math.exp(-1.8 * s))
        is_bad = bool(rng.random() < prob_loss)
        if chain.online_meta.ready():
            r_score = chain.online_meta.predict(f).risk_ucb
        else:
            r_score = prob_loss
        chain.record_trade_outcome(0.30, is_bad, entry_features=f, risk_score=r_score)

    assert chain.online_meta.ready()
    assert chain.meta_sizer.ready()
    assert chain.meta_sizer._trailing_cuts() is not None

    # Construct an extreme upper-tail feature vector (+4 sigma)
    feat_extreme = np.zeros(N_FEATURES_19F + 2, dtype=np.float64)
    feat_extreme[0] = 4.0
    feat_extreme[1] = 2.0
    high_risk_pred = chain.online_meta.predict(feat_extreme)
    assert high_risk_pred is not None
    assert chain.meta_sizer.should_refuse(high_risk_pred.risk_ucb) is True

    # Verify MechanismChain emits PREDICTIVE_RISK_EXCEEDED without masking STALE_MARKET_FEED
    saved_push = chain._feature_stream.push_bar
    chain._feature_stream.push_bar = lambda _b: feat_extreme[:N_FEATURES_19F].copy()
    try:
        # Nominal feed -> predictive risk gate vetoes
        snap_veto = chain.evaluate(bars[-1], spread=0.35)
        assert snap_veto["gate_approved"] is False
        assert snap_veto["refusal_reason"] == "PREDICTIVE_RISK_EXCEEDED"
        assert snap_veto["predictive_risk_refused"] is True

        # Stale feed -> STALE_MARKET_FEED takes precedence, never masked
        chain.set_scenario(feed_stale=True)
        snap_stale = chain.evaluate(bars[-1], spread=0.35)
        assert snap_stale["gate_approved"] is False
        assert snap_stale["refusal_reason"] == "STALE_MARKET_FEED"
    finally:
        chain.reset_scenario()
        chain._feature_stream.push_bar = saved_push


def test_replay_engine_entry_capture_pending_sensor_only_and_seek():
    # Binary head path (XAUUSD 1H)
    bars = _make_bars(160, start_price=2000.0, amp=3.0, symbol="XAUUSD.m", seed=55)
    state = ReplayState(instrument="XAUUSD.m")
    engine = ReplayEngine(
        data=bars,
        state=state,
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=True,
        timeframe="1H",
    )

    for _ in range(70):
        engine.step_forward()

    snap_entry = dict(engine._last_snapshot)
    assert snap_entry["meta_features"] is not None
    assert len(snap_entry["meta_features"]) == N_FEATURES_19F + 2

    # Market order captures entry meta_features
    fill, err = engine.place_order(Order(side="BUY", size=0.10, symbol="XAUUSD.m"))
    assert err == "" and fill is not None
    pos = engine.positions[0]
    assert pos.meta_features_at_entry == snap_entry["meta_features"]

    # Pending order captures entry meta_features and propagates on fill
    pend_reachable = bars[71].low + 0.01 if bars[71].low < bars[70].close else bars[71].close
    pend = engine.place_pending_order("BUY_LIMIT", level=pend_reachable, size=0.05)
    assert pend is not None
    assert pend.meta_features_at_entry == snap_entry["meta_features"]

    # Advance several bars so _last_snapshot changes before closing
    for _ in range(10):
        engine.step_forward()
    assert engine._last_snapshot["meta_features"] != snap_entry["meta_features"]

    close_idx = engine.state.current_bar_index
    closed = engine.close_position(pos.ticket, bar=engine.state.current_bar, bar_idx=close_idx)
    assert closed is not None
    assert closed.meta_features_at_entry == snap_entry["meta_features"]
    assert engine.mechanism_chain.online_meta.samples == 1

    # Step more bars
    for _ in range(5):
        engine.step_forward()

    # Seek BEFORE close_idx -> trade wasn't closed yet -> online_meta.samples must be 0
    dt_before = datetime.fromisoformat(bars[close_idx - 2].timestamp.replace(" ", "T"))
    engine.jump_to(dt_before)
    assert engine.mechanism_chain.online_meta.samples == 0

    # Seek AT OR AFTER close_idx -> close outcome is replayed deterministically
    dt_after = datetime.fromisoformat(bars[close_idx + 2].timestamp.replace(" ", "T"))
    engine.jump_to(dt_after)
    assert engine.mechanism_chain.online_meta.samples >= 1

    # Check ReplayEngine get_state()["mechanism"] keys exist cleanly
    st = engine.get_state()
    assert st["mechanism"] is not None
    for k in ("meta_p_loss", "meta_u_epi", "meta_risk_ucb", "predictive_risk_refused", "meta_samples", "size_scale_source"):
        assert k in st["mechanism"]


def test_sensor_only_replay_still_feeds_online_meta():
    # 1m has no EDL head -> sensor-only mode (uncertainty_at_entry is None),
    # yet 19-D stationary features still populate and train OnlineBayesMeta.
    bars = _make_bars(100, start_price=1.08, amp=0.002, symbol="EURUSD.m", seed=19)
    engine = ReplayEngine(
        data=bars,
        state=ReplayState(instrument="EURUSD.m"),
        regime_classifier=RegimeClassifier(),
        calibration_engine=IncrementalCalibration(),
        pipeline_enabled=True,
        timeframe="1m",
    )
    for _ in range(60):
        engine.step_forward()

    assert engine._last_snapshot["edl_mode"] == "none"
    assert engine._last_snapshot["epistemic_u"] is None
    assert engine._last_snapshot["meta_features"] is not None
    assert len(engine._last_snapshot["meta_features"]) == N_FEATURES_19F

    fill, err = engine.place_order(Order(side="BUY", size=0.10, symbol="EURUSD.m"))
    assert err == "" and fill is not None
    pos = engine.positions[0]
    assert pos.uncertainty_at_entry is None
    assert pos.meta_features_at_entry is not None

    engine.step_forward()
    closed = engine.close_position(
        pos.ticket,
        bar=engine.state.current_bar,
        bar_idx=engine.state.current_bar_index,
    )
    assert closed is not None
    assert engine.mechanism_chain.online_meta.samples == 1
    assert engine.mechanism_chain.sizer.samples == 0

    # Seek after close preserves the 19-D sensor-only meta observation
    dt_after = datetime.fromisoformat(bars[engine.state.current_bar_index + 5].timestamp.replace(" ", "T"))
    engine.jump_to(dt_after)
    assert engine.mechanism_chain.online_meta.samples == 1
