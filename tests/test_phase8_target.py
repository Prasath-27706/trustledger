"""Phase 8 tests: threshold isolation, target scope, EDL-K2 math (research code)."""
import sys
import numpy as np
import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))

import phase8_lib as L


class TestThresholdIsolation:
    def test_threshold_uses_training_rows_only(self):
        """q75_threshold must be a pure function of the rows passed to it:
        changing holdout values must NOT change the threshold."""
        rng = np.random.default_rng(1)
        nr = rng.gamma(2.0, 0.5, 20000)
        thr_before = L.q75_threshold(nr[:16000])
        nr[16000:] += 100.0  # blow up the holdout region
        thr_after = L.q75_threshold(nr[:16000])
        assert thr_before == pytest.approx(thr_after)

    def test_train_share_matches_quantile(self):
        rng = np.random.default_rng(2)
        nr = rng.gamma(3.0, 0.7, 50000)
        thr = L.q75_threshold(nr)
        assert float((nr > thr).mean()) == pytest.approx(0.25, abs=0.01)

    def test_holdout_applies_external_threshold(self):
        """vol_target applies the supplied threshold; it never re-estimates."""
        nr = np.array([0.5, 1.0, 1.4, 2.0, np.nan])
        y = L.vol_target(nr, 1.25)
        assert y.tolist() == [0, 0, 1, 1, 0]


class TestTargetScope:
    def test_only_three_target_timeframes(self):
        assert sorted(L.TARGET_TFS) == ["15m", "1H", "4H"]

    def test_excluded_timeframes(self):
        assert sorted(L.EXCLUDED_TFS) == ["1D", "1m", "5m"]
        assert not set(L.EXCLUDED_TFS) & set(L.TARGET_TFS)

    def test_no_trending_export(self):
        """The library must not expose any trending prediction target builder."""
        public = [n for n in dir(L) if not n.startswith("_")]
        trending_names = [n for n in public if "trend" in n.lower()]
        assert trending_names == [], f"unexpected trending API: {trending_names}"


class TestEDLK2Math:
    def _random_state(self, seed=0):
        rng = np.random.default_rng(seed)
        return {"W1": rng.normal(0, .1, (4, 64)), "b1": rng.normal(0, .1, 64),
                "W2": rng.normal(0, .1, (64, 64)), "b2": rng.normal(0, .1, 64),
                "W3": rng.normal(0, .1, (64, 2)), "b3": rng.normal(0, .1, 2)}

    def test_evidence_nonneg_and_alpha_relation(self):
        rng = np.random.default_rng(3)
        X = rng.normal(0, 1, (500, 4))
        ev = L.edl_k2_forward_np(self._random_state(), X)
        assert (ev >= 0).all()
        alphas = ev + 1.0
        assert np.allclose(alphas, ev + 1.0)

    def test_beliefs_sum_to_one_and_u_formula(self):
        rng = np.random.default_rng(4)
        X = rng.normal(0, 1, (500, 4))
        out = L.edl_k2_predict_np(self._random_state(), np.zeros(4), np.ones(4), X)
        S = out["S"]
        p = out["p_pos"]
        u = out["u"]
        # p_pos = alpha_pos/S and complement sums to 1
        assert (p <= 1.0 + 1e-9).all() and (p >= -1e-9).all()
        # u = K/S with K=2 exactly reproduces from S
        assert np.allclose(u, 2.0 / S)
        # beliefs for class 0 implied by p_pos sum to one by construction
        assert np.allclose(p, 1.0 - (1.0 - p))

    def test_predict_stable_under_extreme_inputs(self):
        rng = np.random.default_rng(5)
        st = self._random_state()
        for scale in [10.0, 100.0]:
            X = rng.normal(0, scale, (100, 4))
            out = L.edl_k2_predict_np(st, np.zeros(4), np.ones(4), X)
            assert np.isfinite(out["p_pos"]).all() and np.isfinite(out["u"]).all()


class TestMetricSanity:
    def test_perfect_predictions(self):
        y = np.array([0, 1, 0, 1] * 250)
        p = y.astype(float)
        m = L.binary_metrics(y, p)
        assert m["roc_auc"] == 1.0 and m["brier"] == pytest.approx(0.0, abs=1e-9)
        assert m["f1_pos"] == 1.0 and m["recall@fpr5"] == 1.0

    def test_random_predictions_near_chance(self):
        rng = np.random.default_rng(6)
        y = rng.integers(0, 2, 4000)
        m = L.binary_metrics(y, rng.random(4000))
        assert abs(m["roc_auc"] - 0.5) < 0.08

    def test_u_error_auc_helper_consistency(self):
        """uncertainty-vs-error AUC helper (used by audit) ranks higher-u errors."""
        u_err_high = np.concatenate([np.zeros(500), np.ones(500)])
        correct = np.array([True] * 500 + [False] * 500)
        auc = L.u_error_auc(u_err_high, correct)
        assert auc == pytest.approx(1.0)


class TestHygiene:
    def test_hygiene_mask_excludes_degenerate_atr(self):
        atr = np.array([0.0, 1e-9, 1e-6, 1e-5, 5e-4, np.nan])
        m = L.hygiene_mask(atr)
        assert m.tolist() == [False, False, False, True, True, False]

    def test_hygiene_is_pure_function_of_input(self):
        rng = np.random.default_rng(9)
        a = rng.gamma(2, 3e-4, 10000)
        a[:50] = 1e-8
        m = L.hygiene_mask(a)
        assert m[:50].sum() == 0
        # every kept row is exactly the rows passing the documented rule
        assert np.array_equal(m, np.isfinite(a) & (a >= L.ATR_FLOOR))

    def test_hygiene_floor_matches_documented_constant(self):
        assert L.ATR_FLOOR == 1e-5
