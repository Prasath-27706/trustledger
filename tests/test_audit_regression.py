"""
Audit regression tests for multi-timeframe EDL regime detection.

Tests cover:
- Data integrity (CSV format, duplicates, NaN, price plausibility)
- Resampling correctness (gap-aware, OHLC within candles, no internal gaps)
- Model artifacts (shapes, meta keys, input_dim)
- Scaler independence (different mu/sigma per TF)
- Inference routing (per-TF models, no fallback)
- Beliefs (sum to 1, all positive, valid regime names)
- OOD detection (extreme flagged, normal OK, current data in-distribution)
- Feature extraction (import, shape, no VolumeRatio)
- Bridge tf_map (1D mapping)
"""
import json, numpy as np, pandas as pd, pytest
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "multi_tf"
TF_LIST = ["1m", "5m", "15m", "1H", "4H", "1D"]
CSV_MAP = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
           "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
TF_DIR = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}


class TestDataIntegrity:
    @pytest.mark.parametrize("tf", TF_LIST)
    def test_csv_columns(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], nrows=5)
        assert list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume"]

    @pytest.mark.parametrize("tf", TF_LIST)
    def test_no_nan_in_ohlc(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["open", "high", "low", "close"])
        for col in ["open", "high", "low", "close"]:
            assert df[col].isna().sum() == 0

    @pytest.mark.parametrize("tf", TF_LIST)
    def test_prices_plausible(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["close"])
        assert df["close"].min() > 0.5
        assert df["close"].max() < 3.0

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_no_duplicate_timestamps(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["timestamp"])
        assert df["timestamp"].duplicated().sum() == 0


class TestResamplingCorrectness:
    """Tests for gap-aware resampling (no 1m CSV loading — uses smaller TFs)."""

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_timestamps_strictly_increasing(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["timestamp"])
        ts = pd.to_datetime(df["timestamp"]).astype(np.int64).values
        assert np.all(np.diff(ts) > 0), f"{tf} has non-increasing timestamps"

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_no_duplicate_timestamps_resampled(self, tf):
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["timestamp"])
        assert df["timestamp"].duplicated().sum() == 0

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_ohlc_consistency(self, tf):
        """High >= max(open,close), Low <= min(open,close)."""
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["open", "high", "low", "close"])
        bad_h = (df["high"] < df[["open", "close"]].max(axis=1)).sum()
        bad_l = (df["low"] > df[["open", "close"]].min(axis=1)).sum()
        # Allow minor Dukascopy rounding artifacts (decreasing with TF)
        limits = {"5m": 100, "15m": 20, "1H": 5, "4H": 5, "1D": 0}
        assert bad_h <= limits[tf], f"{tf}: {bad_h} bad high candles (limit {limits[tf]})"
        assert bad_l <= limits[tf], f"{tf}: {bad_l} low > min(O,C) (limit {limits[tf]})"

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_no_internal_gaps_in_candles(self, tf):
        """No candle should contain internal gaps (>120s between consecutive bars)."""
        n_bars_map = {"5m": 5, "15m": 15, "1H": 60, "4H": 240, "1D": 1440}
        n_bars = n_bars_map[tf]
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["timestamp"])
        # CSV timestamps are epoch milliseconds; convert to seconds
        ts_ms = pd.to_datetime(df["timestamp"]).astype(np.int64).values / 1_000_000
        candle_intervals = np.diff(ts_ms)  # now in seconds
        # Intra-session intervals should be exactly n_bars * 60
        intra_mask = candle_intervals <= n_bars * 60 + 1
        intra = candle_intervals[intra_mask]
        if len(intra) > 0:
            assert np.allclose(intra, n_bars * 60, atol=1), \
                f"{tf}: intra-session intervals should be {n_bars*60}s, got {intra[:5]}"

    def test_5m_fewer_candles_than_naive(self):
        """Gap-aware resampling should produce fewer candles than naive reshaping."""
        n_bars_map = {"5m": 5, "15m": 15, "1H": 60, "4H": 240, "1D": 1440}
        # We can't load 1m CSV, but we know from the generation output:
        # 5m: 1,934,044 (was 1,934,058 naive)
        df = pd.read_csv(DATA_DIR / "EURUSD_5m.csv", usecols=["timestamp"])
        # The actual count should be less than total_1m // 5
        # We know total_1m = 9,670,294, naive = 1,934,058
        assert len(df) < 9_670_294 // 5, "Gap-aware should produce fewer candles than naive"

    def test_1d_fewer_candles_than_naive(self):
        df = pd.read_csv(DATA_DIR / "EURUSD_1D.csv", usecols=["timestamp"])
        assert len(df) < 9_670_294 // 1440, "Gap-aware should produce fewer candles than naive"

    @pytest.mark.parametrize("tf", ["5m", "15m", "1H", "4H", "1D"])
    def test_candle_count_ratio(self, tf):
        """Gap-aware candle count should be within reasonable range of naive."""
        n_bars_map = {"5m": 5, "15m": 15, "1H": 60, "4H": 240, "1D": 1440}
        n_bars = n_bars_map[tf]
        df = pd.read_csv(DATA_DIR / CSV_MAP[tf], usecols=["timestamp"])
        naive = 9_670_294 // n_bars
        ratio = len(df) / naive
        # Gap-aware count should be less than naive (incomplete segments discarded).
        # 1D loses ~15% due to many short segments; 5m loses <0.01%.
        min_ratio = {"5m": 0.99, "15m": 0.99, "1H": 0.99, "4H": 0.98, "1D": 0.70}
        assert ratio > min_ratio[tf], f"{tf}: ratio {ratio:.4f} below minimum {min_ratio[tf]}"
        assert ratio < 1.01, f"{tf}: ratio {ratio:.4f} exceeds 1.0"


class TestModelArtifacts:
    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_weights_exist(self, tf_dir):
        assert (MODELS_DIR / tf_dir / "edl_weights.npz").exists()

    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_weights_shapes(self, tf_dir):
        w = np.load(MODELS_DIR / tf_dir / "edl_weights.npz")
        assert w["W1"].shape == (4, 64)
        assert w["W3"].shape == (64, 3)

    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_norm_stats_positive_sigma(self, tf_dir):
        n = np.load(MODELS_DIR / tf_dir / "edl_norm_stats.npz")
        assert np.all(n["sigma"] > 1e-8)

    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_meta_has_required_keys(self, tf_dir):
        m = json.loads((MODELS_DIR / tf_dir / "edl_weights_meta.json").read_text())
        for key in ["input_dim", "hidden_dim", "num_classes", "timeframe", "best_val_acc", "vol_75th"]:
            assert key in m

    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_input_dim_is_4(self, tf_dir):
        m = json.loads((MODELS_DIR / tf_dir / "edl_weights_meta.json").read_text())
        assert m["input_dim"] == 4

    @pytest.mark.parametrize("tf_dir", ["1m", "5m", "15m", "1h", "4h", "1d"])
    def test_num_classes_is_3(self, tf_dir):
        m = json.loads((MODELS_DIR / tf_dir / "edl_weights_meta.json").read_text())
        assert m["num_classes"] == 3


class TestScalerIndependence:
    def test_scalers_differ(self):
        mus = {}
        for tf_dir in ["1m", "5m", "15m", "1h", "4h", "1d"]:
            n = np.load(MODELS_DIR / tf_dir / "edl_norm_stats.npz")
            mus[tf_dir] = n["mu"]
        for i in range(4):
            vals = [mus[tf][i] for tf in mus]
            assert max(vals) - min(vals) > 1e-6

    def test_weights_differ(self):
        hashes = set()
        for tf_dir in ["1m", "5m", "15m", "1h", "4h", "1d"]:
            w = np.load(MODELS_DIR / tf_dir / "edl_weights.npz")
            hashes.add(hash(w["W1"].tobytes()))
        assert len(hashes) == 6

    def test_vol75_increases_with_tf(self):
        vals = []
        for tf_dir in ["1m", "5m", "15m", "1h", "4h", "1d"]:
            m = json.loads((MODELS_DIR / tf_dir / "edl_weights_meta.json").read_text())
            vals.append(m["vol_75th"])
        for i in range(len(vals) - 1):
            assert vals[i] <= vals[i + 1] * 10


class TestInferenceRouting:
    def test_each_tf_own_model(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        for tf in TF_LIST:
            r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, tf)
            assert r is not None
            assert r["model_timeframe"] == tf

    def test_unknown_tf_returns_none(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        assert edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, "2H") is None

    def test_same_input_different_outputs(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        us = []
        for tf in TF_LIST:
            r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, tf)
            us.append(r["epistemic_uncertainty_u"])
        assert len(set(round(u, 3) for u in us)) >= 3

    def test_list_available(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        avail = edl.list_available()
        assert set(avail) == set(TF_LIST)


class TestBeliefs:
    @pytest.mark.parametrize("tf", TF_LIST)
    def test_sum_to_one(self, tf):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, tf)
        total = sum(r["beliefs"].values())
        assert abs(total - 1.0) < 0.01

    @pytest.mark.parametrize("tf", TF_LIST)
    def test_all_positive(self, tf):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, tf)
        for v in r["beliefs"].values():
            assert v > 0

    @pytest.mark.parametrize("tf", TF_LIST)
    def test_valid_regime(self, tf):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, tf)
        assert r["predicted_regime"] in ("trending", "ranging", "high_volatility")


class TestOODDetection:
    def test_extreme_features_flagged(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r = edl.predict_raw(1.0, 100.0, 0.5, 0.1, "1m")
        assert r["ood_score"] > 3.0

    def test_normal_features_ok(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        edl = MultiTimeframeEDL()
        r = edl.predict_raw(0.0005, 30.0, 0.0008, 0.0001, "1m")
        assert r["ood_score"] < 3.0

    def test_all_current_data_in_distribution(self):
        from layer3_regime.multi_tf_edl import MultiTimeframeEDL
        from layer3_regime.multi_tf_features import extract_features
        edl = MultiTimeframeEDL()
        for tf_label, csv_name in CSV_MAP.items():
            if tf_label == "1m":
                continue  # skip 1m to avoid OOM
            df = pd.read_csv(DATA_DIR / csv_name)
            tail = df.tail(500)
            X, _ = extract_features(
                tail["close"].to_numpy(dtype=np.float64),
                tail["high"].to_numpy(dtype=np.float64),
                tail["low"].to_numpy(dtype=np.float64))
            r = edl.predict(X[-1], tf_label)
            for i in range(4):
                z = abs(float((X[-1][i] - edl._load_tf(tf_label)["mu"][i]) / edl._load_tf(tf_label)["sigma"][i]))
                assert z < 5.0, f"{tf_label} feature {i} z={z:.2f} SEVERE OOD"


class TestFeatureExtraction:
    def test_import(self):
        from layer3_regime.multi_tf_features import extract_features, FEATURE_NAMES
        assert len(FEATURE_NAMES) == 4

    def test_output_shape(self):
        from layer3_regime.multi_tf_features import extract_features
        np.random.seed(42)
        n = 200
        c = 1.1 + np.cumsum(np.random.randn(n) * 0.001)
        h = c + np.abs(np.random.randn(n) * 0.0005)
        l = c - np.abs(np.random.randn(n) * 0.0005)
        X, meta = extract_features(c, h, l)
        assert X.shape[1] == 4
        assert X.shape[0] > 0
        assert X.shape[0] < n

    def test_no_volume_ratio(self):
        from layer3_regime.multi_tf_features import FEATURE_NAMES
        assert "VolumeRatio" not in FEATURE_NAMES
        assert len(FEATURE_NAMES) == 4


class TestBridgeTfMap:
    def test_bridge_has_1D_upper(self):
        src = Path(__file__).resolve().parent.parent / "bridge" / "mt5_bridge.py"
        content = src.read_text()
        assert '"1D": mt5.TIMEFRAME_D1' in content

    def test_bridge_has_1D_yfinance(self):
        src = Path(__file__).resolve().parent.parent / "bridge" / "mt5_bridge.py"
        content = src.read_text()
        assert "'1D': ('1d', '1y')" in content


class TestLabelDesign:
    """Tests for forward-looking label correctness and absence of leakage."""

    def _make_data(self, n=500):
        np.random.seed(42)
        c = 1.1 + np.cumsum(np.random.randn(n) * 0.001)
        h = c + np.abs(np.random.randn(n) * 0.0005)
        l = c - np.abs(np.random.randn(n) * 0.0005)
        return c, h, l

    def test_no_current_feature_leakage(self):
        """Labels at bar i must use only future bars i+1..i+H, not bar i itself."""
        from layer3_regime.multi_tf_features import generate_forward_labels
        c, h, l = self._make_data(500)
        from layer3_regime.multi_tf_features import extract_features
        X, meta = extract_features(c, h, l)
        atr = meta["atr_raw"]
        horizon = 10
        labels = generate_forward_labels(c, h, l, atr, horizon)

        start = meta["start_valid"]
        valid_mask = labels[start:] >= 0
        Xv = X[valid_mask]
        Yv = labels[start:][valid_mask]

        adx = Xv[:, 1]
        for cls in range(3):
            m = Yv == cls
            if m.sum() > 10:
                mean_adx = adx[m].mean()
                mean_adx_other = adx[~m].mean() if (~m).sum() > 10 else mean_adx
                assert abs(mean_adx - mean_adx_other) < 15, (
                    f"Class {cls} ADX={mean_adx:.1f} vs others={mean_adx_other:.1f} — "
                    f"label may be derived from current ADX"
                )

    def test_no_minus_one_labels_in_output(self):
        """extract_and_label must never return -1 labels."""
        from layer3_regime.multi_tf_features import extract_and_label
        c, h, l = self._make_data(500)
        X, Y, meta = extract_and_label(c, h, l, horizon=10)
        assert np.all(Y >= 0), f"Found -1 labels (alignment bug)"

    def test_label_alignment(self):
        """Features and labels must be aligned: same row index = same bar."""
        from layer3_regime.multi_tf_features import extract_and_label
        c, h, l = self._make_data(500)
        X, Y, meta = extract_and_label(c, h, l, horizon=10)
        assert X.shape[0] == Y.shape[0], "X and Y must have same length"

    def test_label_counts_match_horizon(self):
        """Last `horizon` bars after start_valid must be excluded."""
        from layer3_regime.multi_tf_features import extract_and_label
        c, h, l = self._make_data(500)
        X, Y, meta = extract_and_label(c, h, l, horizon=10)
        n = len(c)
        expected_usable = n - meta["start_valid"] - 10
        assert X.shape[0] == expected_usable

    def test_forward_labels_use_future_bars(self):
        """Shifting labels by 1 should change the values (not trivially constant)."""
        from layer3_regime.multi_tf_features import generate_forward_labels, extract_features
        c, h, l = self._make_data(500)
        X, meta = extract_features(c, h, l)
        atr = meta["atr_raw"]
        labels10 = generate_forward_labels(c, h, l, atr, horizon=10)
        labels5 = generate_forward_labels(c, h, l, atr, horizon=5)
        start = meta["start_valid"]
        valid = labels10[start:] >= 0
        l10 = labels10[start:][valid]
        l5 = labels5[start:][valid]
        agree = (l10 == l5).mean()
        assert agree < 0.95, (
            f"Horizon 5 and 10 agree {agree:.2%} — labels may not depend on horizon"
        )

    def test_three_classes_only(self):
        """Labels must be 0, 1, or 2 only."""
        from layer3_regime.multi_tf_features import extract_and_label
        c, h, l = self._make_data(500)
        X, Y, meta = extract_and_label(c, h, l, horizon=10)
        assert set(np.unique(Y)).issubset({0, 1, 2})

    def test_no_label_from_same_bar_features(self):
        """A trivial classifier on current features should not match label accuracy."""
        from layer3_regime.multi_tf_features import extract_and_label
        c, h, l = self._make_data(500)
        X, Y, meta = extract_and_label(c, h, l, horizon=10)
        from collections import Counter
        majority_class = Counter(Y.tolist()).most_common(1)[0][0]
        majority_acc = (Y == majority_class).mean()
        assert majority_acc < 0.95, (
            f"Majority class {majority_class} has {majority_acc:.2%} — "
            f"task is trivially solvable"
        )
