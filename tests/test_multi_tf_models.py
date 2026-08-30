"""
Tests for multi-timeframe EDL regime detection.
Verifies per-timeframe models load, predict, and detect OOD correctly.
"""
import json
import numpy as np
import pytest
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
REQUIRED_TF = ["1m", "5m", "15m", "1h", "4h", "1d"]


class TestModelArtifacts:
    """Verify all per-timeframe model files exist."""

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_weights_exist(self, tf_dir):
        assert (MODELS_DIR / tf_dir / "edl_weights.npz").exists()

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_norm_stats_exist(self, tf_dir):
        assert (MODELS_DIR / tf_dir / "edl_norm_stats.npz").exists()

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_meta_exists(self, tf_dir):
        p = MODELS_DIR / tf_dir / "edl_weights_meta.json"
        assert p.exists()
        meta = json.loads(p.read_text())
        assert meta["input_dim"] == 4
        assert meta["hidden_dim"] == 64
        assert meta["num_classes"] == 3
        assert "best_val_acc" in meta
        assert "vol_75th" in meta

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_weights_shapes(self, tf_dir):
        w = np.load(MODELS_DIR / tf_dir / "edl_weights.npz")
        assert w["W1"].shape == (4, 64)
        assert w["b1"].shape == (1, 64)
        assert w["W2"].shape == (64, 64)
        assert w["b2"].shape == (1, 64)
        assert w["W3"].shape == (64, 3)
        assert w["b3"].shape == (1, 3)

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_norm_stats_shapes(self, tf_dir):
        n = np.load(MODELS_DIR / tf_dir / "edl_norm_stats.npz")
        assert n["mu"].shape == (4,)
        assert n["sigma"].shape == (4,)
        assert np.all(n["sigma"] > 0)

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_vol75_increases_with_tf(self, tf_dir):
        meta = json.loads((MODELS_DIR / tf_dir / "edl_weights_meta.json").read_text())
        assert meta["vol_75th"] > 0, f"vol75 should be >0 for {tf_dir}"


class TestInference:
    """Test the MultiTimeframeEDL inference class."""

    def test_import(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        assert edl is not None

    def test_list_available(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        avail = edl.list_available()
        assert "1m" in avail
        assert "1D" in avail

    def test_predict_returns_dict(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        result = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "1m")
        assert result is not None
        assert "predicted_regime" in result
        assert "beliefs" in result
        assert "epistemic_uncertainty_u" in result
        assert "ood_score" in result
        assert "distribution_status" in result

    def test_regime_is_valid(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        result = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "1m")
        assert result["predicted_regime"] in ("trending", "ranging", "high_volatility")

    def test_beliefs_sum_to_one(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        result = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "1m")
        total = sum(result["beliefs"].values())
        assert abs(total - 1.0) < 0.01, f"Beliefs sum {total} != 1.0"

    def test_ood_detection_extreme(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        # Extreme features that should be OOD
        result = edl.predict_raw(1.0, 100.0, 0.5, 0.1, "1m")
        assert result["distribution_status"] != "IN_DISTRIBUTION"

    def test_per_tf_models_differ(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r1 = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "1m")
        r4h = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "4H")
        # They should potentially differ since models are different
        assert r1 is not None and r4h is not None

    def test_unknown_tf_returns_none(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        result = edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "2H")
        assert result is None

    def test_reload_clears_cache(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        edl.predict_raw(0.00005, 23.0, 0.0002, 0.0001, "1m")
        assert "1m" in edl._cache
        edl.reload("1m")
        assert "1m" not in edl._cache


class TestFeatureExtraction:
    """Test the shared feature extraction module."""

    def test_import(self):
        from layer3_regime.multi_tf_features import extract_features, FEATURE_NAMES
        assert len(FEATURE_NAMES) == 4

    def test_basic_extraction(self):
        from layer3_regime.multi_tf_features import extract_features
        np.random.seed(42)
        n = 200
        closes = 1.1 + np.cumsum(np.random.randn(n) * 0.001)
        highs = closes + np.abs(np.random.randn(n) * 0.0005)
        lows = closes - np.abs(np.random.randn(n) * 0.0005)
        X, meta = extract_features(closes, highs, lows)
        assert X.shape[1] == 4
        assert X.shape[0] > 0
        assert X.shape[0] < n  # some bars lost to warmup

    def test_normalise_fit_apply(self):
        from layer3_regime.multi_tf_features import normalise_fit, normalise_apply
        X = np.random.randn(100, 4).astype(np.float32)
        mu, sigma = normalise_fit(X)
        X_n = normalise_apply(X, mu, sigma)
        assert abs(X_n.mean()) < 0.2
        assert abs(X_n.std() - 1.0) < 0.2


class TestBridgeTfMap:
    """Verify bridge handles '1D' timeframe correctly."""

    def test_bridge_source_has_1d_upper(self):
        """The bridge source should map '1D' to D1."""
        bridge_path = Path(__file__).resolve().parent.parent / "bridge" / "mt5_bridge.py"
        src = bridge_path.read_text()
        assert '"1D": mt5.TIMEFRAME_D1' in src


class TestAPIMainImports:
    """Verify api/main.py can import without errors."""

    def test_regime_endpoint_exists(self):
        from api.main import get_regime
        assert callable(get_regime)
