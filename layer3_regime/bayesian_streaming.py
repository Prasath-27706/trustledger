"""
Layer 3 — Online Streaming Bayesian Updating (Continual Learning)
Dirichlet-Multinomial Conjugate Recursive Filter with Exponential Forgetting.

Enables continuous online adaptation of Evidential Deep Learning (EDL) priors
to shifting market volatility regimes without neural network backpropagation,
without GPU compute, and with ZERO catastrophic forgetting.

Mathematical Formulation:
  alpha_stream^(t) = lambda * alpha_stream^(t-1) + (1 - lambda) * 1 + gamma * Delta_e_t
  alpha_effective^(t+1) = e_net(x_(t+1)) + alpha_stream^(t)
  S_effective = sum(alpha_effective)
  u_effective = K / S_effective
  D_KL(Dir(alpha_stream) || Dir(alpha_0)) = Analytical Dirichlet KL Divergence
"""
from __future__ import annotations

import os
import json
import math
import numpy as np
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple, Union


def _lgamma(x: float | np.ndarray) -> np.ndarray:
    """Log-gamma function using scipy if available, or math.lgamma vectorised."""
    try:
        from scipy.special import gammaln
        return gammaln(x)
    except ImportError:
        arr = np.asarray(x, dtype=np.float64)
        flat = arr.ravel()
        res = np.array([math.lgamma(max(float(v), 1e-6)) for v in flat], dtype=np.float64)
        return res.reshape(arr.shape)


def _digamma(x: float | np.ndarray) -> np.ndarray:
    """Digamma function using scipy if available, or asymptotic expansion."""
    try:
        from scipy.special import digamma
        return digamma(x)
    except ImportError:
        x_safe = np.maximum(np.asarray(x, dtype=np.float64), 1e-6)
        res = np.zeros_like(x_safe)
        big = x_safe >= 7.0
        if np.any(big):
            xb = x_safe[big]
            res[big] = np.log(xb) - 1.0 / (2.0 * xb) - 1.0 / (12.0 * xb**2) + 1.0 / (120.0 * xb**4)
        small = ~big
        if np.any(small):
            xs = x_safe[small]
            shift = 7.0 - np.floor(xs)
            xs_s = xs + shift
            psi_s = np.log(xs_s) - 1.0 / (2.0 * xs_s) - 1.0 / (12.0 * xs_s**2)
            corr = np.zeros_like(xs)
            mk = int(np.max(shift))
            for k in range(mk):
                m = shift > k
                corr[m] += 1.0 / (xs[m] + k)
            res[small] = psi_s - corr
        return res


@dataclass
class BayesianStreamingSnapshot:
    """Telemetry snapshot of the current streaming Bayesian Dirichlet prior state."""
    total_updates: int
    alpha_stream: List[float]
    class_names: List[str]
    streaming_total_evidence_S: float
    streaming_uncertainty_u: float
    kl_drift: float
    decay_lambda: float
    gain_gamma: float
    last_updated_timestamp: float


class DirichletBayesianTracker:
    """
    Recursive Dirichlet Bayesian Tracker for streaming continual learning.

    Tracks incoming market bar evidence, updates Dirichlet concentration
    parameters via conjugate updating, and performs Bayesian evidence fusion
    with the static Evidential Deep Learning (EDL) neural network output.
    """

    def __init__(
        self,
        num_classes: int = 3,
        decay_lambda: float = 0.98,
        gain_gamma: float = 0.5,
        class_names: Optional[List[str]] = None,
        base_prior: Optional[np.ndarray] = None,
        state_file: Optional[str] = None,
    ) -> None:
        self.K = num_classes
        self.decay_lambda = float(np.clip(decay_lambda, 0.80, 0.9999))
        self.gain_gamma = float(max(gain_gamma, 0.0))
        self.class_names = class_names or [f'class_{i}' for i in range(num_classes)]
        if len(self.class_names) != self.K:
            raise ValueError(f'class_names length ({len(self.class_names)}) must equal num_classes ({self.K})')

        if base_prior is not None:
            self.base_prior = np.array(base_prior, dtype=np.float64).flatten()
        else:
            self.base_prior = np.ones(self.K, dtype=np.float64)

        self.alpha_stream = self.base_prior.copy()
        self.total_updates = 0
        self.last_updated_time = 0.0
        self.state_file = state_file

        if self.state_file and os.path.exists(self.state_file):
            self.load_state(self.state_file)

    def reset(self) -> None:
        self.alpha_stream = self.base_prior.copy()
        self.total_updates = 0
        self.last_updated_time = 0.0
        if self.state_file and os.path.exists(self.state_file):
            try:
                os.remove(self.state_file)
            except OSError:
                pass

    def update_from_evidence(
        self,
        realized_evidence: Union[np.ndarray, List[float], Dict[str, float]],
        timestamp: float = 0.0,
    ) -> np.ndarray:
        if isinstance(realized_evidence, dict):
            delta_e = np.array([float(realized_evidence.get(c, 0.0)) for c in self.class_names], dtype=np.float64)
        else:
            delta_e = np.array(realized_evidence, dtype=np.float64).flatten()

        if len(delta_e) != self.K:
            raise ValueError(f'Evidence vector length ({len(delta_e)}) must match K={self.K}')

        delta_e = np.maximum(delta_e, 0.0)

        decayed_memory = self.decay_lambda * self.alpha_stream
        prior_relaxation = (1.0 - self.decay_lambda) * self.base_prior
        new_evidence_gain = self.gain_gamma * delta_e

        self.alpha_stream = decayed_memory + prior_relaxation + new_evidence_gain
        self.alpha_stream = np.maximum(self.alpha_stream, 1.0)

        self.total_updates += 1
        self.last_updated_time = timestamp or self.last_updated_time

        if self.state_file and (self.total_updates % 25 == 0):
            self.save_state(self.state_file)

        return self.alpha_stream.copy()

    def update_from_outcome(
        self,
        class_index: int,
        confidence_weight: float = 1.0,
        timestamp: float = 0.0,
    ) -> np.ndarray:
        if not (0 <= class_index < self.K):
            raise IndexError(f'class_index {class_index} out of bounds for K={self.K}')
        one_hot = np.zeros(self.K, dtype=np.float64)
        one_hot[class_index] = float(max(confidence_weight, 0.0))
        return self.update_from_evidence(one_hot, timestamp=timestamp)

    def fuse(
        self,
        dnn_evidence: Union[np.ndarray, List[float]],
    ) -> Tuple[np.ndarray, float, float, Dict[str, float]]:
        e_net = np.array(dnn_evidence, dtype=np.float64).flatten()
        if len(e_net) != self.K:
            raise ValueError(f'DNN evidence length ({len(e_net)}) must match K={self.K}')

        e_net = np.maximum(e_net, 0.0)

        alpha_eff = e_net + self.alpha_stream
        S_eff = float(np.sum(alpha_eff))
        u_eff = float(self.K / max(S_eff, 1e-6))

        probs = (alpha_eff / S_eff).tolist()
        beliefs = {self.class_names[i]: float(probs[i]) for i in range(self.K)}

        return alpha_eff, S_eff, u_eff, beliefs

    def compute_kl_drift(self) -> float:
        alpha = self.alpha_stream
        beta = self.base_prior

        sum_alpha = float(np.sum(alpha))
        sum_beta = float(np.sum(beta))

        term1 = float(_lgamma(sum_alpha) - _lgamma(sum_beta))
        term2 = float(np.sum(_lgamma(alpha) - _lgamma(beta)))

        psi_alpha = _digamma(alpha)
        psi_sum_alpha = float(_digamma(sum_alpha))
        term3 = float(np.sum((alpha - beta) * (psi_alpha - psi_sum_alpha)))

        kl = term1 - term2 + term3
        return float(max(kl, 0.0))

    def get_snapshot(self) -> BayesianStreamingSnapshot:
        S = float(np.sum(self.alpha_stream))
        u = float(self.K / max(S, 1e-6))
        kl = self.compute_kl_drift()

        return BayesianStreamingSnapshot(
            total_updates=self.total_updates,
            alpha_stream=[round(float(a), 4) for a in self.alpha_stream],
            class_names=list(self.class_names),
            streaming_total_evidence_S=round(S, 4),
            streaming_uncertainty_u=round(u, 6),
            kl_drift=round(kl, 6),
            decay_lambda=self.decay_lambda,
            gain_gamma=self.gain_gamma,
            last_updated_timestamp=self.last_updated_time,
        )

    def to_dict(self) -> dict:
        return asdict(self.get_snapshot())

    def save_state(self, path: Optional[str] = None) -> None:
        target_path = path or self.state_file
        if not target_path:
            return
        os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
        with open(target_path, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, indent=2)

    def load_state(self, path: Optional[str] = None) -> bool:
        target_path = path or self.state_file
        if not (target_path and os.path.exists(target_path)):
            return False
        try:
            with open(target_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.total_updates = int(data.get('total_updates', 0))
            self.alpha_stream = np.array(data['alpha_stream'], dtype=np.float64)
            self.decay_lambda = float(data.get('decay_lambda', self.decay_lambda))
            self.gain_gamma = float(data.get('gain_gamma', self.gain_gamma))
            self.last_updated_time = float(data.get('last_updated_timestamp', 0.0))
            return True
        except Exception:
            return False
