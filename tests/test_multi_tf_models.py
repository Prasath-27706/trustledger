"""
Tests for multi-timeframe EDL regime detection.
Verifies per-timeframe models load, predict, and detect OOD correctly.
"""
import json
import numpy as np
import pytest
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
REQUIRED_TF = ["1h", "4h", "xauusd_1h"]
REQUIRED_INPUT_DIM = 19
REQUIRED_HIDDEN_DIM = 64
REQUIRED_NUM_CLASSES = 2


class TestModelArtifacts:
    """Verify currently deployed K=2 heads, not removed per-timeframe K=3 artifacts."""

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
        assert meta["input_dim"] == REQUIRED_INPUT_DIM
        assert meta["num_classes"] == REQUIRED_NUM_CLASSES
        assert meta["label_names"] == ["NO_EXPANSION", "VOL_EXPANSION"]
        assert "holdout_roc_auc" in meta

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_weights_shapes(self, tf_dir):
        w = np.load(MODELS_DIR / tf_dir / "edl_weights.npz")
        assert w["W1"].shape == (REQUIRED_INPUT_DIM, REQUIRED_HIDDEN_DIM)
        assert w["b1"].shape == (1, REQUIRED_HIDDEN_DIM)
        assert w["W2"].shape == (REQUIRED_HIDDEN_DIM, REQUIRED_HIDDEN_DIM)
        assert w["b2"].shape == (1, REQUIRED_HIDDEN_DIM)
        assert w["W3"].shape == (REQUIRED_HIDDEN_DIM, REQUIRED_NUM_CLASSES)
        assert w["b3"].shape == (1, REQUIRED_NUM_CLASSES)

    @pytest.mark.parametrize("tf_dir", REQUIRED_TF)
    def test_norm_stats_shapes(self, tf_dir):
        n = np.load(MODELS_DIR / tf_dir / "edl_norm_stats.npz")
        assert n["mu"].shape == (REQUIRED_INPUT_DIM,)
        assert n["sigma"].shape == (REQUIRED_INPUT_DIM,)
        assert np.all(n["sigma"] > 0)


def _synthetic_bars(n=100):
    bars = []
    price = 1.1
    for i in range(n):
        close = price + 0.0001 * i + 0.001 * np.sin(i / 5)
        bars.append({
            "timestamp": f"2024-01-01 {i % 24:02d}:00:00",
            "open": close - 0.0001,
            "high": close + 0.0002,
            "low": close - 0.0002,
            "close": close,
            "volume": 100.0 + i,
        })
    return bars


class TestInference:
    """Test currently deployed binary volatility-expansion inference."""

    def test_import(self):
        from layer3_regime.binary_edl import BinaryExpansionHead
        head = BinaryExpansionHead.resolve("EURUSD", "1H")
        assert head is not None

    def test_predict_returns_valid_binary_output(self):
        from layer3_regime.binary_edl import BinaryExpansionHead, extract_features_for_head
        head = BinaryExpansionHead.resolve("EURUSD", "1H")
        assert head is not None
        features = extract_features_for_head(head, _synthetic_bars())
        assert features is not None
        assert features.shape == (head.input_dim,)
        result = head.predict(features)
        assert 0.0 <= result.u <= 1.0
        assert 0.0 <= result.p_expand <= 1.0
        assert result.expansion == (result.p_expand >= head.threshold)

    def test_sensor_only_for_untrained_asset(self):
        from layer3_regime.binary_edl import BinaryExpansionHead
        assert BinaryExpansionHead.resolve("UNTRAINED", "1m") is None

    def test_unknown_tf_returns_none(self):
        from layer3_regime.binary_edl import BinaryExpansionHead
        assert BinaryExpansionHead.resolve("EURUSD", "2H") is None

    def test_resolve_cache_reload(self):
        from layer3_regime.binary_edl import BinaryExpansionHead
        BinaryExpansionHead.clear_cache()
        head = BinaryExpansionHead.resolve("EURUSD", "1H")
        assert head is not None
        BinaryExpansionHead.clear_cache()
        reloaded = BinaryExpansionHead.resolve("EURUSD", "1H")
        assert reloaded is not None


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
        assert '"1D": getattr(mt5, "TIMEFRAME_D1", 16408),' in src


class TestAPIMainImports:
    """Verify api/main.py can import without errors."""

    def test_regime_endpoint_exists(self):
        from api.main import get_regime
        assert callable(get_regime)
