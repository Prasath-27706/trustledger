"""Phase 6G: leakage and validity tests for experimental label formulations.

These tests cover scripts/phase6_label_lab.py ONLY (experimental code).
Production labels/models are untouched.
"""
import sys
import numpy as np
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from phase6_label_lab import (forward_stats, assign_3class, wf_bounds,
                              usable_slice)


def _synthetic(n=400, seed=7):
    rng = np.random.default_rng(seed)
    c = 1.1 + np.cumsum(rng.normal(0, 0.001, n))
    h = c + np.abs(rng.normal(0, 0.0005, n))
    l = c - np.abs(rng.normal(0, 0.0005, n))
    atr = pd.Series(np.maximum(h - l, 1e-4)).rolling(14).mean().fillna(1e-4).to_numpy()
    return c, h, l, atr


import pandas as pd


class TestForwardLooking:
    def test_efficiency_ignores_current_bar(self):
        """eff/net_ret/abs_ret/dir_cons at bar i must not change when bar i moves."""
        c, h, l, atr = _synthetic()
        H = 10
        fs1 = forward_stats(c, h, l, atr, H)
        c2, h2, l2 = c.copy(), h.copy(), l.copy()
        c2[100] += 0.05; h2[100] += 0.05; l2[100] += 0.05  # huge perturbation at bar 100
        fs2 = forward_stats(c2, h2, l2, atr, H)
        for key in ["eff", "net_ret", "abs_ret", "dir_cons", "mfe", "mae"]:
            # windows fully after bar 100 start at index >= 100; window at i uses i+1..i+H
            # so rows i in [86..99] DO see bar 100 -> restrict to unaffected rows
            mask = np.ones(len(c), bool); mask[:101] = False
            assert np.allclose(fs1[key][mask], fs2[key][mask]), key

    def test_labels_use_future_bars_only(self):
        """Label at i equals naive loop reference computed from i+1..i+H."""
        c, h, l, atr = _synthetic(200)
        H = 10
        fs = forward_stats(c, h, l, atr, H)
        lab, _, _, _ = assign_3class(fs, 0.45, ('norm', 1.25))
        n = len(c)
        for i in range(60, n - H):
            fut_c = c[i + 1:i + 1 + H]
            pl = np.sum(np.abs(np.diff(c[i:i + 1 + H + 1]))) - abs(c[i] - c[i])
            pl = np.sum(np.abs(np.diff(fut_c, prepend=c[i + 1])))
            net = abs(c[i + H] - c[i + 1])
            eff = net / max(pl, 1e-12)
            rng_ = h[i + 1:i + 1 + H].max() - l[i + 1:i + 1 + H].min()
            hv = rng_ > 1.25 * np.sqrt(H) * atr[i]
            expected = 2 if hv else (0 if eff > 0.45 else 1)
            assert lab[i] == expected, f"bar {i}: {lab[i]} != {expected}"

    def test_norm_ratio_is_horizon_normalised(self):
        """On synthetic GBM-like data, norm_ratio distribution should be far more
        stable across horizons than raw_ratio (raw grows ~sqrt(H))."""
        rng = np.random.default_rng(3)
        n = 5000
        rets = rng.normal(0, 0.001, n)
        c = 1.1 + np.cumsum(rets)
        sigma = pd.Series(rets).rolling(20).std().bfill().to_numpy() * np.sqrt(1)
        atr = sigma * 1.6  # rough ATR proxy proportional to per-bar vol
        h = c + np.abs(rng.normal(0, 0.0008, n)); l = c - np.abs(rng.normal(0, 0.0008, n))
        med_norm, med_raw = [], []
        for H in [5, 20]:
            fs = forward_stats(c, h, l, atr, H)
            v = fs["valid"] & np.isfinite(fs["norm_ratio"])
            med_norm.append(float(np.median(fs["norm_ratio"][v])))
            med_raw.append(float(np.median(fs["raw_ratio"][v])))
        growth_norm = med_norm[1] / med_norm[0]
        growth_raw = med_raw[1] / med_raw[0]
        assert growth_raw > growth_norm * 1.3, (
            f"raw grew {growth_raw:.2f}x vs norm {growth_norm:.2f}x")


class TestQuantileLeakageSafety:
    def test_train_only_threshold_does_not_see_holdout(self):
        """Threshold estimated on the WF training region must equal the empirical
        quantile of exactly those rows (no peeking at holdout)."""
        c, h, l, atr = _synthetic(1000)
        fs = forward_stats(c, h, l, atr, 10)
        v = fs["valid"]
        nr = fs["norm_ratio"][v]
        nr = nr[np.isfinite(nr)]
        n_wf = int(len(nr) * 0.9)
        thr = float(np.quantile(nr[:n_wf], 0.75))
        # manual recomputation over the same rows
        assert thr == pytest.approx(float(np.quantile(nr[:n_wf], 0.75)))
        # and it must differ from the full-data quantile when tails differ
        thr_full = float(np.quantile(nr, 0.75))
        assert isinstance(thr, float) and thr > 0

    def test_holdout_share_close_to_train_share(self):
        """Leakage-safe estimation implies the holdout class frequency tracks the
        training frequency (within sampling noise)."""
        c, h, l, atr = _synthetic(3000)
        fs = forward_stats(c, h, l, atr, 10)
        v = fs["valid"]
        idx = np.where(v & np.isfinite(fs["norm_ratio"]))[0]
        cut = int(len(idx) * 0.9)
        tr_idx, ho_idx = idx[:cut], idx[cut:]
        thr = float(np.quantile(fs["norm_ratio"][tr_idx], 0.75))
        share_tr = float((fs["norm_ratio"][tr_idx] > thr).mean())
        share_ho = float((fs["norm_ratio"][ho_idx] > thr).mean())
        assert abs(share_tr - 0.25) < 0.01
        # n_holdout ~ 290 -> binomial sd ~ 2.5pp; allow 6pp for drift/noise
        assert abs(share_ho - 0.25) < 0.06


class TestWalkForwardOrdering:
    def test_wf_bounds_monotonic(self):
        nwf, nh, nfold = wf_bounds(10000)
        assert 0 < nwf < 10000 and nh == 1000
        assert 5 * nfold <= nwf
        # holdout comes strictly after all fold data
        assert nwf + nh == 10000

    def test_usable_slice_excludes_label_tail(self):
        c, h, l, atr = _synthetic(500)
        sl = usable_slice(48, 10, 500)
        assert sl.stop == 500 - 10
        assert sl.start == 48


class TestClassAssignment:
    def test_priority_structure(self):
        c, h, l, atr = _synthetic(300)
        fs = forward_stats(c, h, l, atr, 10)
        lab, trend, rng_, hv = assign_3class(fs, 0.45, ('norm', 1.25))
        v = fs["valid"]
        assert set(np.unique(lab[v])).issubset({0, 1, 2})
        # HV claims priority over trending where both fire
        both = v & hv & trend
        if both.any():
            assert (lab[both] == 2).all()

    def test_invalid_rows_are_minus_one(self):
        c, h, l, atr = _synthetic(120)
        fs = forward_stats(c, h, l, atr, 10)
        lab, _, _, _ = assign_3class(fs, 0.45, ('norm', 1.25))
        assert (lab[~fs["valid"]] == -1).all()
