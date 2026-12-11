"""
Online Causal Bayesian Logistic Meta-Risk Estimator (Layer 3).

Learns strategy-specific entry loss probability strictly causally from settled
trades (never touching the current trade's outcome or any future bar):
    x_entry in R^D  (stationary 19F OHLCV [+ BarEDL p_persist, u_bar])
      -> Newton-IRLS L2 Logistic Regression (MAP weights w)
      -> Laplace Posterior Covariance Cov = H^{-1}
      -> MacKay probit approximation: p_loss = sigmoid(z / sqrt(1 + (pi/8) * s^2))
      -> Epistemic posterior uncertainty: u_epi = sqrt(s^2) / (1 + sqrt(s^2))
      -> Upper-confidence loss risk: risk_ucb = p_loss + ucb_lambda * u_epi

Pure NumPy — zero sklearn or PyTorch runtime dependency, deterministic across
sequential runs and seek/rebuild.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence

import numpy as np

DEFAULT_META_MIN_SAMPLES: int = 150
DEFAULT_META_REFIT_EVERY: int = 25
DEFAULT_META_REG_LAMBDA: float = 20.0
DEFAULT_META_UCB_LAMBDA: float = 0.25
DEFAULT_META_MAX_HISTORY: int = 4000


@dataclass(frozen=True)
class BayesMetaOutcome:
    p_loss: float
    u_epi: float
    risk_ucb: float


def fit_bayes_logreg_laplace(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    reg_lambda: float = DEFAULT_META_REG_LAMBDA,
    max_iter: int = 25,
) -> tuple[np.ndarray, np.ndarray]:
    """Pure-NumPy Newton-IRLS L2 logistic regression + Laplace Hessian inverse."""
    X_tr = np.asarray(X_tr, dtype=np.float64)
    y_tr = np.asarray(y_tr, dtype=np.float64)
    n, d = X_tr.shape
    Xa = np.empty((n, d + 1), dtype=np.float64)
    Xa[:, :d] = X_tr
    Xa[:, d] = 1.0

    w = np.zeros(d + 1, dtype=np.float64)
    reg = np.full(d + 1, float(reg_lambda), dtype=np.float64)
    reg[-1] = 1e-4  # lightly regularize intercept

    for _ in range(max_iter):
        z = np.clip(Xa @ w, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-z))
        g = Xa.T @ (p - y_tr) + reg * w
        W = np.maximum(p * (1.0 - p), 1e-9)
        H = (Xa * W[:, None]).T @ Xa
        H[np.diag_indices_from(H)] += reg
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-6:
            break

    z = np.clip(Xa @ w, -30.0, 30.0)
    p = 1.0 / (1.0 + np.exp(-z))
    W = np.maximum(p * (1.0 - p), 1e-9)
    H = (Xa * W[:, None]).T @ Xa
    H[np.diag_indices_from(H)] += reg
    cov = np.linalg.inv(H)
    return w, cov


class OnlineBayesMeta:
    """Strictly causal online Bayesian logistic meta-estimator for trade loss risk."""

    def __init__(
        self,
        min_samples: int = DEFAULT_META_MIN_SAMPLES,
        refit_every: int = DEFAULT_META_REFIT_EVERY,
        reg_lambda: float = DEFAULT_META_REG_LAMBDA,
        ucb_lambda: float = DEFAULT_META_UCB_LAMBDA,
        max_history: int = DEFAULT_META_MAX_HISTORY,
        clip_z: float = 6.0,
    ) -> None:
        self.min_samples = max(10, int(min_samples))
        self.refit_every = max(1, int(refit_every))
        self.reg_lambda = float(reg_lambda)
        self.ucb_lambda = float(ucb_lambda)
        self.max_history = max(self.min_samples, int(max_history))
        self.clip_z = float(clip_z)
        self.reset()

    def reset(self) -> None:
        self._features: List[np.ndarray] = []
        self._losses: List[float] = []
        self._since_refit: int = 0
        self._dim: Optional[int] = None
        self._w: Optional[np.ndarray] = None
        self._cov: Optional[np.ndarray] = None
        self._mu: Optional[np.ndarray] = None
        self._sigma: Optional[np.ndarray] = None

    @property
    def samples(self) -> int:
        return len(self._losses)

    def ready(self) -> bool:
        return self._w is not None and self._cov is not None and self._mu is not None

    def observe(self, features: Sequence[float], loss: bool) -> None:
        """Record one settled trade's ENTRY feature vector and realised loss (pnl <= 0)."""
        if features is None:
            return
        vec = np.asarray(features, dtype=np.float64).reshape(-1)
        if vec.size == 0 or not np.all(np.isfinite(vec)):
            return
        if self._dim is None:
            self._dim = int(vec.size)
        elif int(vec.size) != self._dim:
            return

        self._features.append(vec.copy())
        self._losses.append(1.0 if loss else 0.0)
        if len(self._losses) > self.max_history:
            drop = len(self._losses) - self.max_history
            del self._features[:drop]
            del self._losses[:drop]

        self._since_refit += 1
        if len(self._losses) >= self.min_samples and (
            not self.ready() or self._since_refit >= self.refit_every
        ):
            self._refit()

    def _refit(self) -> None:
        X = np.vstack(self._features)
        y = np.asarray(self._losses, dtype=np.float64)
        mu = X.mean(axis=0)
        sigma = np.maximum(X.std(axis=0), 1e-8)
        X_n = np.clip((X - mu) / sigma, -self.clip_z, self.clip_z)
        w, cov = fit_bayes_logreg_laplace(X_n, y, reg_lambda=self.reg_lambda)
        self._mu = mu
        self._sigma = sigma
        self._w = w
        self._cov = cov
        self._since_refit = 0

    def predict(self, features: Sequence[float]) -> Optional[BayesMetaOutcome]:
        """Predict posterior P(loss), epistemic uncertainty u_epi, and UCB score."""
        if not self.ready() or features is None:
            return None
        vec = np.asarray(features, dtype=np.float64).reshape(-1)
        if vec.size != self._dim or not np.all(np.isfinite(vec)):
            return None
        x_n = np.clip((vec - self._mu) / self._sigma, -self.clip_z, self.clip_z)
        xa = np.empty(self._dim + 1, dtype=np.float64)
        xa[: self._dim] = x_n
        xa[self._dim] = 1.0

        z = float(xa @ self._w)
        s2 = max(0.0, float(xa @ self._cov @ xa))
        kappa = 1.0 / math.sqrt(1.0 + (math.pi / 8.0) * s2)
        arg = max(-20.0, min(20.0, z * kappa))
        p_loss = 1.0 / (1.0 + math.exp(-arg))
        s_std = math.sqrt(s2)
        u_epi = s_std / (1.0 + s_std)
        risk_ucb = p_loss + self.ucb_lambda * u_epi
        return BayesMetaOutcome(p_loss=p_loss, u_epi=u_epi, risk_ucb=risk_ucb)
