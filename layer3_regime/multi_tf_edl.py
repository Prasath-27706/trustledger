"""
Per-timeframe EDL inference with OOD detection.

Each timeframe has its own model weights, normalisation stats, and metadata.
"""
import os
import json
import numpy as np
from typing import Dict, Optional
from pathlib import Path
from layer3_regime.bayesian_streaming import DirichletBayesianTracker

_MODELS_ROOT = Path(__file__).resolve().parent.parent / "models"
_TF_DIR = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}
_FEATURE_NAMES = ["ATR/close", "ADX", "RealVol", "LogReturn"]
_REGIME_NAMES = ["trending", "ranging", "high_volatility"]
_INPUT_DIM = 4
_K = 3


def _softplus(z):
    return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))


class MultiTimeframeEDL:
    """Per-timeframe EDL model manager with Online Streaming Bayesian Continual Learning."""

    def __init__(self, decay_lambda: float = 0.98, gain_gamma: float = 0.5):
        self._cache: Dict[str, dict] = {}
        self._decay_lambda = decay_lambda
        self._gain_gamma = gain_gamma
        self._trackers: Dict[str, DirichletBayesianTracker] = {}

    def get_tracker(self, timeframe: str, symbol: Optional[str] = None,
                    num_classes: int = _K, class_names: Optional[list] = None) -> DirichletBayesianTracker:
        """Get or initialize the streaming Bayesian tracker for a symbol+timeframe pair."""
        tf = timeframe.lower()
        key = f"{symbol.upper().strip()}:{tf}:K{num_classes}" if symbol else f"{tf}:K{num_classes}"
        if key not in self._trackers:
            self._trackers[key] = DirichletBayesianTracker(
                num_classes=num_classes,
                decay_lambda=self._decay_lambda,
                gain_gamma=self._gain_gamma,
                class_names=class_names or _REGIME_NAMES,
            )
        return self._trackers[key]

    def _load_tf(self, timeframe: str) -> Optional[dict]:
        if timeframe in self._cache:
            return self._cache[timeframe]
        tf_dir = _TF_DIR.get(timeframe)
        if not tf_dir:
            return None
        model_dir = _MODELS_ROOT / tf_dir
        weights_path = model_dir / "edl_weights.npz"
        norm_path = model_dir / "edl_norm_stats.npz"
        meta_path = model_dir / "edl_weights_meta.json"
        if not (weights_path.exists() and norm_path.exists() and meta_path.exists()):
            return None
        w = np.load(weights_path)
        n = np.load(norm_path)
        with open(meta_path) as f:
            meta = json.load(f)
        k = int(meta.get("num_classes", _K))
        if w["W3"].shape[1] != k:
            raise ValueError(
                f"{model_dir}: metadata num_classes={k} but W3 has {w['W3'].shape[1]} outputs"
            )
        names = meta.get("label_names") or _REGIME_NAMES
        entry = {
            "W1": w["W1"], "b1": w["b1"],
            "W2": w["W2"], "b2": w["b2"],
            "W3": w["W3"], "b3": w["b3"],
            "mu": n["mu"], "sigma": n["sigma"],
            "meta": meta, "K": k, "names": names,
        }
        self._cache[timeframe] = entry
        return entry

    def predict(self, features_4d: np.ndarray, timeframe: str, use_streaming: bool = True, symbol: Optional[str] = None) -> Optional[dict]:
        """
        Run EDL inference for a specific timeframe and symbol.

        features_4d: (4,) array of [ATR/close, ADX, RealVol, LogReturn]
                     ALREADY NORMALISED with the timeframe's own scaler.
        use_streaming: Whether to fuse with the online streaming Bayesian prior.
        symbol: Market symbol for isolated continual memory streams.

        Returns dict with regime, beliefs, uncertainty, OOD info, or None.
        """
        entry = self._load_tf(timeframe)
        if entry is None:
            return None
        K = entry["K"]
        names = entry["names"]
        x = np.array(features_4d, dtype=np.float64).reshape(1, -1)
        x = ((x - entry["mu"]) / entry["sigma"]).astype(np.float32)
        W1, b1 = entry["W1"], entry["b1"]
        W2, b2 = entry["W2"], entry["b2"]
        W3, b3 = entry["W3"], entry["b3"]
        z1 = x @ W1 + b1
        a1 = np.maximum(0, z1)
        z2 = a1 @ W2 + b2
        a2 = np.maximum(0, z2)
        logits = a2 @ W3 + b3
        evidence = _softplus(logits)

        if use_streaming:
            tracker = self.get_tracker(timeframe, symbol=symbol, num_classes=K, class_names=names)
            alpha_eff, S, u, _ = tracker.fuse(evidence[0])
            raw_beliefs = [float(alpha_eff[i] / S) for i in range(K)]
            raw_alphas = [float(alpha_eff[i]) for i in range(K)]
            max_idx = int(np.argmax(alpha_eff))
            predicted_regime = names[max_idx]
            kl_drift = tracker.compute_kl_drift()
            streaming_active = True
        else:
            alphas = evidence + 1.0
            S = float(np.sum(alphas))
            u = K / S
            raw_beliefs = [float(alphas[0, i] / S) for i in range(K)]
            raw_alphas = [float(alphas[0, i]) for i in range(K)]
            max_idx = int(np.argmax(alphas))
            predicted_regime = names[max_idx]
            kl_drift = 0.0
            streaming_active = False

        if K == 2:
            # Binary volatility-expansion head mapped onto the legacy 3-regime
            # output contract expected by the Guardian and API callers.
            p_exp = raw_beliefs[1]
            beliefs = {"trending": 0.0, "ranging": raw_beliefs[0], "high_volatility": p_exp}
            evidence_dict = {"trending": 0.0, "ranging": raw_alphas[0], "high_volatility": raw_alphas[1]}
            predicted_regime = "high_volatility" if p_exp >= 0.5 else "ranging"
        else:
            beliefs = {r: raw_beliefs[i] for i, r in enumerate(names)}
            evidence_dict = {r: raw_alphas[i] for i, r in enumerate(names)}

        raw_z = (x[0] - 0)  # already normalised, so x IS the z-score
        ood_score = float(np.mean(np.abs(raw_z)))
        if ood_score > 3.0:
            dist_status = "SEVERELY_OOD"
        elif ood_score > 2.0:
            dist_status = "OUT_OF_DISTRIBUTION"
        elif ood_score > 1.5:
            dist_status = "MARGINAL"
        else:
            dist_status = "IN_DISTRIBUTION"
        return {
            "predicted_regime": predicted_regime,
            "beliefs": beliefs,
            "evidence_alphas": evidence_dict,
            "total_evidence_S": S,
            "epistemic_uncertainty_u": round(u, 6),
            "ood_score": round(ood_score, 4),
            "distribution_status": dist_status,
            "model_timeframe": timeframe,
            "bayesian_kl_drift": round(kl_drift, 6),
            "streaming_active": streaming_active,
        }

    def predict_raw(self, atr_close: float, adx: float, rv: float, lr: float,
                    timeframe: str, use_streaming: bool = True, symbol: Optional[str] = None) -> Optional[dict]:
        """Convenience: predict from raw (un-normalised) feature values."""
        raw = np.array([atr_close, adx, rv, lr], dtype=np.float64)
        return self.predict(raw, timeframe, use_streaming=use_streaming, symbol=symbol)

    def list_available(self):
        """Return list of timeframes with trained models."""
        available = []
        for tf, d in _TF_DIR.items():
            model_dir = _MODELS_ROOT / d
            if (model_dir / "edl_weights.npz").exists():
                available.append(tf)
        return available

    def reload(self, timeframe: str = None):
        """Clear cache so next predict() reloads from disk."""
        if timeframe:
            self._cache.pop(timeframe, None)
        else:
            self._cache.clear()
