"""Tests for layer4_calibration.isotonic_sizing."""
import numpy as np

from layer4_calibration.isotonic_sizing import (
    WalkForwardIsotonicSizer,
    fit_isotonic,
    predict_isotonic,
)


def test_pava_pools_a_single_violation():
    knots, fitted = fit_isotonic([1.0, 2.0, 3.0], [1.0, 0.0, 1.0])
    assert fitted == [0.5, 1.0]
    assert knots == [1.5, 3.0]
    # monotone by construction
    assert all(b >= a for a, b in zip(fitted, fitted[1:]))


def test_predict_uses_containing_block():
    knots, fitted = fit_isotonic([1.0, 2.0, 3.0], [0.0, 0.0, 1.0])
    assert predict_isotonic(knots, fitted, -5.0) == fitted[0]
    assert predict_isotonic(knots, fitted, 99.0) == fitted[-1]
    assert predict_isotonic([], [], 1.0) == 0.0


def test_cold_start_stays_nominal():
    s = WalkForwardIsotonicSizer(min_samples=50)
    assert s.probability(0.4) is None
    for i in range(49):
        s.observe(0.3, i % 2 == 0)
    assert not s.ready()
    assert s.size_scale(0.4) == 1.0


def test_recovers_increasing_signal_and_sizes_by_tercile():
    rng = np.random.default_rng(0)
    s = WalkForwardIsotonicSizer(min_samples=200, refit_every=10)
    for i in range(4000):
        u = float(rng.uniform(0.0, 1.0))
        # loss probability rises with u: strong, unambiguous signal
        s.observe(u, rng.random() < u)
    assert s.ready()
    p_lo = s.probability(0.05)
    p_hi = s.probability(0.95)
    assert p_hi > p_lo
    assert s.size_scale(0.95) == 0.5
    assert s.size_scale(0.05) == 1.5


def test_no_signal_sizing_stays_near_nominal():
    rng = np.random.default_rng(1)
    s = WalkForwardIsotonicSizer(min_samples=200, refit_every=10)
    for _ in range(3000):
        s.observe(float(rng.uniform()), rng.random() < 0.5)
    counts = {0.5: 0, 1.0: 0, 1.5: 0}
    for _ in range(300):
        counts[s.size_scale(float(rng.uniform()))] += 1
    # a flat map must not manufacture leverage: the middle rung dominates
    assert counts[1.0] >= 0.5 * 300


def test_refusal_rate_tracks_requested_quantile():
    rng = np.random.default_rng(2)
    s = WalkForwardIsotonicSizer(min_samples=200, refit_every=10, refuse_quantile=0.8)
    for i in range(3000):
        u = float(rng.uniform())
        s.observe(u, rng.random() < u)
    refused = sum(1 for _ in range(1000) if s.should_refuse(float(rng.uniform())))
    assert 0.1 <= refused / 1000 <= 0.35


def test_observe_requires_aligned_input():
    try:
        fit_isotonic([1.0, 2.0], [1.0])
    except ValueError:
        return
    raise AssertionError("unaligned input must raise")
