"""
Layer 3 — Legacy 3-class Evidential Deep Learning (EDL) regime head
Maps 5 market features -> Dirichlet evidence -> regime beliefs + epistemic uncertainty.

This module is kept for research reproducibility only. The deployed risk path uses
the binary K=2 volatility-expansion heads in layer3_regime/multi_tf_edl.py.

Loads archived weights from models/_archive_3class/edl_weights.npz when available.
Falls back to random Xavier init when no trained weights exist.

Features: ATR, ADX, Realised Volatility, Log Returns, Volume Ratio
Classes:  TRENDING(0), RANGING(1), HIGH_VOLATILITY(2)
"""
import os
import math
import numpy as np
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from layer3_regime.classifier import Regime, RegimeFeatures
from layer3_regime.bayesian_streaming import DirichletBayesianTracker

# Default weights path (relative to project root)
_DEFAULT_WEIGHTS = os.path.join(
    os.path.dirname(__file__), "..", "models", "_archive_3class", "edl_weights.npz"
)


def _softplus(z: np.ndarray) -> np.ndarray:
    return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))


@dataclass
class EvidentialDLOutcome:
    """Output of Dirichlet Evidential Deep Learning inference."""
    predicted_regime: Regime
    beliefs: Dict[Regime, float]
    evidence_alphas: Dict[Regime, float]
    total_evidence_S: float
    epistemic_uncertainty_u: float
    bayesian_drift: float = 0.0
    streaming_active: bool = False


class DirichletEvidentialNN:
    """
    Evidential Deep Learning (EDL) Dirichlet Network for regime classification.

    Architecture: 5 -> 16 (ReLU) -> 16 (ReLU) -> 3 (softplus -> Dirichlet alpha)
    Loads trained weights from models/edl_weights.npz if available.
    Supports Online Streaming Bayesian Updating via DirichletBayesianTracker.
    """
    _REGIME_ORDER = [Regime.TRENDING, Regime.RANGING, Regime.HIGH_VOLATILITY]

    def __init__(
        self,
        num_classes: int = 3,
        seed: int = 42,
        weights_path: Optional[str] = None,
        streaming_tracker: Optional[DirichletBayesianTracker] = None,
    ) -> None:
        self.K = num_classes
        self.weights_path = weights_path or _DEFAULT_WEIGHTS
        self.streaming_tracker = streaming_tracker

        np.random.seed(seed)

        # Xavier initialization (same shape as trainer)
        self.W1 = np.random.randn(5, 64) * np.sqrt(2.0 / 5)
        self.b1 = np.zeros((1, 64))
        self.W2 = np.random.randn(64, 64) * np.sqrt(2.0 / 64)
        self.b2 = np.zeros((1, 64))
        self.W3 = np.random.randn(64, num_classes) * np.sqrt(2.0 / 64)
        self.b3 = np.zeros((1, num_classes))

        # Load trained weights if available
        self._loaded = self._try_load_weights()
        self._norm_mu = None
        self._norm_sigma = None
        self._try_load_norm_stats()

    def _try_load_weights(self) -> bool:
        """Attempt to load trained weights from disk."""
        if not os.path.exists(self.weights_path):
            return False
        try:
            data = np.load(self.weights_path)
            self.W1 = data["W1"]
            self.b1 = data["b1"]
            self.W2 = data["W2"]
            self.b2 = data["b2"]
            self.W3 = data["W3"]
            self.b3 = data["b3"]
            return True
        except Exception:
            return False

    def _try_load_norm_stats(self):
        """Load Z-score normalization stats saved during training."""
        norm_path = os.path.join(os.path.dirname(self.weights_path), "edl_norm_stats.npz")
        if os.path.exists(norm_path):
            try:
                data = np.load(norm_path)
                self._norm_mu = data["mu"]
                self._norm_sigma = data["sigma"]
            except Exception:
                pass

    @property
    def is_trained(self) -> bool:
        return self._loaded

    def _features_to_vector(self, f: RegimeFeatures) -> np.ndarray:
        """Convert RegimeFeatures to 5-element input vector, with Z-score normalization."""
        raw = np.array([
            f.atr,
            f.adx,
            f.realised_volatility,
            f.log_return,
            f.volume_ratio,
        ], dtype=np.float64).reshape(1, -1)

        if self._norm_mu is not None and self._norm_sigma is not None:
            return (raw - self._norm_mu) / self._norm_sigma
        # Fallback manual normalization (pre-training)
        return np.array([
            f.atr,
            f.adx / 50.0,
            f.realised_volatility * 50.0,
            f.log_return,
            f.volume_ratio,
        ], dtype=np.float64).reshape(1, -1)

    def predict(self, features: RegimeFeatures, use_streaming: bool = True) -> EvidentialDLOutcome:
        """
        Forward pass: features -> Dirichlet evidence -> regime + uncertainty.
        When use_streaming=True and streaming_tracker is configured, performs
        closed-form Bayesian evidence fusion with the online streaming prior.
        """
        x = self._features_to_vector(features)

        # Layer 1
        z1 = x @ self.W1 + self.b1
        a1 = np.maximum(0.0, z1)

        # Layer 2
        z2 = a1 @ self.W2 + self.b2
        a2 = np.maximum(0.0, z2)

        # Layer 3 -> logits
        logits = a2 @ self.W3 + self.b3

        # Evidence -> Dirichlet
        evidence = _softplus(logits)

        if use_streaming and self.streaming_tracker is not None:
            alpha_eff, S, u, _ = self.streaming_tracker.fuse(evidence[0])
            evidence_dict = {r: float(alpha_eff[i]) for i, r in enumerate(self._REGIME_ORDER)}
            beliefs = {r: float((alpha_eff[i] - 1.0) / S) for i, r in enumerate(self._REGIME_ORDER)}
            max_idx = int(np.argmax(alpha_eff))
            predicted_regime = self._REGIME_ORDER[max_idx]
            drift = self.streaming_tracker.compute_kl_drift()
            streaming_active = True
        else:
            alphas = evidence + 1.0
            S = float(np.sum(alphas))
            u = self.K / S
            beliefs = {r: float(evidence[0, i] / S) for i, r in enumerate(self._REGIME_ORDER)}
            evidence_dict = {r: float(alphas[0, i]) for i, r in enumerate(self._REGIME_ORDER)}
            max_idx = int(np.argmax(alphas))
            predicted_regime = self._REGIME_ORDER[max_idx]
            drift = 0.0
            streaming_active = False

        return EvidentialDLOutcome(
            predicted_regime=predicted_regime,
            beliefs=beliefs,
            evidence_alphas=evidence_dict,
            total_evidence_S=S,
            epistemic_uncertainty_u=u,
            bayesian_drift=round(drift, 6),
            streaming_active=streaming_active,
        )

    def reload_weights(self) -> bool:
        """Hot-reload weights from disk (e.g. after training)."""
        self._loaded = self._try_load_weights()
        self._try_load_norm_stats()
        return self._loaded
