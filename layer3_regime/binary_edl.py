"""
Binary volatility-expansion EDL head adapter (K=2).

Supports both:
  - Stationary 19-D LayerNorm + SiLU heads trained via
    `layer3_regime.stationary_features.extract_stationary_features_batch`
    (models/{1h,4h,xauusd_1h})
  - Legacy 4-D ReLU heads trained via `layer3_regime.multi_tf_features`

Runtime contract (identical to phase8_lib.edl_k2_predict_np):
    alpha = softplus(z) + 1 ; S = sum(alpha) ; u = K / S (K=2)
    p_expand = alpha[VOL_EXPANSION] / S

`resolve(symbol, timeframe)` returns None when no head is trained for that
instrument — callers must fall back to sensor-only mode (no u veto, no
expansion refusal) rather than silently substituting another model.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

from layer3_regime.stationary_features import (
    MIN_WARMUP_BARS,
    N_FEATURES_19F,
    StationaryFeatureStream,
)

_MODELS_ROOT = os.path.join(os.path.dirname(__file__), "..", "models")

# (symbol-stem prefix, canonical timeframe) -> model dir
_HEAD_MAP = {
    ("EURUSD", "1H"): "1h",
    ("EURUSD", "4H"): "4h",
    ("XAUUSD", "1H"): "xauusd_1h",
}

_resolve_cache: Dict[Tuple[str, str], Optional["BinaryExpansionHead"]] = {}


def _softplus(z: np.ndarray) -> np.ndarray:
    return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))


def _layernorm(x: np.ndarray, w: np.ndarray, b: np.ndarray, eps: float = 1e-5) -> np.ndarray:
    mean = x.mean(axis=-1, keepdims=True)
    var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
    return ((x - mean) / np.sqrt(var + eps)) * w + b


def _silu(x: np.ndarray) -> np.ndarray:
    return x / (1.0 + np.exp(-np.clip(x, -60.0, 60.0)))


def normalize_symbol(symbol) -> str:
    """'EURUSD.m' / 'EURUSD-PRO' / 'eurusd' -> 'EURUSD'."""
    s = str(symbol or "").strip().upper()
    for sep in (".", "-", "_", " "):
        if sep in s:
            s = s.split(sep)[0]
    return s


def normalize_timeframe(tf) -> str:
    t = str(tf or "").strip().upper()
    return t


@dataclass
class BinaryExpansionOutcome:
    u: float                 # epistemic uncertainty, K=2
    p_expand: float          # P(volatility expansion)
    expansion: bool          # p_expand >= operating_threshold


class BinaryExpansionHead:
    def __init__(self, model_dir: str) -> None:
        self.model_dir = model_dir
        w = np.load(os.path.join(model_dir, "edl_weights.npz"))
        n = np.load(os.path.join(model_dir, "edl_norm_stats.npz"))
        if int(w["W3"].shape[1]) != 2:
            raise ValueError(f"{model_dir}: expected K=2 head, W3 has {w['W3'].shape[1]} outputs")
        self.W1 = np.asarray(w["W1"], dtype=np.float64)
        self.b1 = np.asarray(w["b1"], dtype=np.float64)
        self.W2 = np.asarray(w["W2"], dtype=np.float64)
        self.b2 = np.asarray(w["b2"], dtype=np.float64)
        self.W3 = np.asarray(w["W3"], dtype=np.float64)
        self.b3 = np.asarray(w["b3"], dtype=np.float64)
        self.has_layernorm = ("ln1_w" in w and "ln2_w" in w)
        if self.has_layernorm:
            self.ln1_w = np.asarray(w["ln1_w"], dtype=np.float64)
            self.ln1_b = np.asarray(w["ln1_b"], dtype=np.float64)
            self.ln2_w = np.asarray(w["ln2_w"], dtype=np.float64)
            self.ln2_b = np.asarray(w["ln2_b"], dtype=np.float64)
        else:
            self.ln1_w = self.ln1_b = self.ln2_w = self.ln2_b = None

        self.mu = np.asarray(n["mu"], dtype=np.float64)
        self.sigma = np.asarray(n["sigma"], dtype=np.float64)
        self.input_dim = int(self.mu.shape[0])

        meta_path = os.path.join(model_dir, "edl_weights_meta.json")
        self.meta = {}
        if os.path.exists(meta_path):
            with open(meta_path, "r", encoding="utf-8") as f:
                self.meta = json.load(f)
        self.threshold = float(self.meta.get("operating_threshold", 0.50))
        clip_val = self.meta.get("clip_z", 6.0 if self.has_layernorm else None)
        self.clip_z: Optional[float] = float(clip_val) if clip_val is not None else None

    def predict(self, features_4d) -> BinaryExpansionOutcome:
        x = np.asarray(features_4d, dtype=np.float64).reshape(1, -1)
        if x.shape[1] != self.input_dim:
            raise ValueError(
                f"binary head expects {self.input_dim} features, got {x.shape[1]}"
            )
        z = (x - self.mu) / self.sigma
        if self.clip_z is not None:
            z = np.clip(z, -self.clip_z, self.clip_z)
        xn = z.astype(np.float32).astype(np.float64)
        if self.has_layernorm:
            z1 = _layernorm(xn @ self.W1 + self.b1, self.ln1_w, self.ln1_b)
            h1 = _silu(z1)
            z2 = _layernorm(h1 @ self.W2 + self.b2, self.ln2_w, self.ln2_b)
            h2 = _silu(z2)
        else:
            h1 = np.maximum(0.0, xn @ self.W1 + self.b1)
            h2 = np.maximum(0.0, h1 @ self.W2 + self.b2)
        ev = _softplus(h2 @ self.W3 + self.b3)
        alphas = ev + 1.0
        S = float(alphas.sum())
        u = 2.0 / S if S > 0 else 1.0
        p = float(alphas[0, 1] / S) if S > 0 else 0.0
        return BinaryExpansionOutcome(u=u, p_expand=p, expansion=p >= self.threshold)

    @staticmethod
    def resolve(symbol, timeframe) -> Optional["BinaryExpansionHead"]:
        key = (normalize_symbol(symbol), normalize_timeframe(timeframe))
        if key not in _resolve_cache:
            _resolve_cache[key] = _resolve_uncached(*key)
        return _resolve_cache[key]

    @staticmethod
    def clear_cache() -> None:
        _resolve_cache.clear()


def _resolve_uncached(symbol_stem: str, tf: str) -> Optional[BinaryExpansionHead]:
    dirname = _HEAD_MAP.get((symbol_stem, tf))
    if dirname is None:
        return None
    model_dir = os.path.abspath(os.path.join(_MODELS_ROOT, dirname))
    if not os.path.exists(os.path.join(model_dir, "edl_weights.npz")):
        return None
    try:
        return BinaryExpansionHead(model_dir)
    except Exception:
        return None


def features_4d(closes, highs, lows) -> Optional[np.ndarray]:
    """Legacy 4-D features; returns the LAST VALID row or None."""
    from layer3_regime.multi_tf_features import extract_features

    closes = np.asarray(closes, dtype=np.float64)
    highs = np.asarray(highs, dtype=np.float64)
    lows = np.asarray(lows, dtype=np.float64)
    if len(closes) < 54:
        return None
    X, _ = extract_features(closes, highs, lows)
    X = np.asarray(X)
    if X.size == 0:
        return None
    if np.all(np.isfinite(X[-1])):
        return X[-1].astype(np.float64)
    idx = np.where(np.all(np.isfinite(X), axis=1))[0]
    if idx.size == 0:
        return None
    return X[idx[-1]].astype(np.float64)


def features_19d(bars: Sequence) -> Optional[np.ndarray]:
    """Compute the latest 19-D stationary vector from a sequence of bars/dicts."""
    if len(bars) < MIN_WARMUP_BARS:
        return None
    tail = bars[-300:] if len(bars) > 300 else bars
    stream = StationaryFeatureStream(min_warmup=MIN_WARMUP_BARS)
    out = None
    for b in tail:
        out = stream.push_bar(b)
    if out is None or not np.all(np.isfinite(out)):
        return None
    return out.astype(np.float64)


def extract_features_for_head(head: BinaryExpansionHead, bars: Sequence) -> Optional[np.ndarray]:
    """Return the feature vector matching `head.input_dim` (19F stationary or 4D legacy)."""
    if head.input_dim == N_FEATURES_19F:
        return features_19d(bars)
    if len(bars) == 0:
        return None
    if isinstance(bars[0], dict):
        c = [b["close"] for b in bars]
        h = [b["high"] for b in bars]
        l = [b["low"] for b in bars]
    else:
        c = [b.close for b in bars]
        h = [b.high for b in bars]
        l = [b.low for b in bars]
    return features_4d(c, h, l)
