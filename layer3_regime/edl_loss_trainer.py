"""
Layer 3 — Dirichlet Evidential Deep Learning (EDL) Loss & Trainer
Sensoy et al. (2018) + Deng et al. (2023) Dirichlet Evidential Loss
with KL true-class evidence masking (tilde_alpha = y + (1-y)⊙alpha) per Sensoy Sec 3.3.

Architecture: 5 -> 16 (ReLU) -> 16 (ReLU) -> 3 (softplus -> Dirichlet alpha)
Backprop: analytical chain rule through ReLU + linear layers.
"""
import os
import json
import numpy as np
from dataclasses import dataclass
from typing import List, Tuple, Dict, Optional


# ---------------------------------------------------------------------------
# Math helpers
# ---------------------------------------------------------------------------

def softplus(x: np.ndarray) -> np.ndarray:
    return np.log1p(np.exp(-np.abs(x))) + np.maximum(x, 0.0)

def softplus_deriv(x: np.ndarray) -> np.ndarray:
    """d/dx softplus(x) = sigmoid(x)."""
    return 1.0 / (1.0 + np.exp(-np.clip(x, -500.0, 500.0)))

def digamma(x: np.ndarray) -> np.ndarray:
    x_safe = np.maximum(x, 1e-6)
    res = np.zeros_like(x_safe)
    big = x_safe >= 7.0
    if np.any(big):
        xb = x_safe[big]
        res[big] = np.log(xb) - 1.0/(2*xb) - 1.0/(12*xb**2) + 1.0/(120*xb**4)
    small = ~big
    if np.any(small):
        xs = x_safe[small]
        shift = 7.0 - np.floor(xs)
        xs_s = xs + shift
        psi_s = np.log(xs_s) - 1.0/(2*xs_s) - 1.0/(12*xs_s**2)
        corr = np.zeros_like(xs)
        mk = int(np.max(shift))
        for k in range(mk):
            m = shift > k
            corr[m] += 1.0 / (xs[m] + k)
        res[small] = psi_s - corr
    return res

def trigamma(x: np.ndarray) -> np.ndarray:
    x_safe = np.maximum(x, 1e-6)
    res = np.zeros_like(x_safe)
    big = x_safe >= 7.0
    if np.any(big):
        xb = x_safe[big]
        res[big] = 1.0/xb + 1.0/(2*xb**2) + 1.0/(6*xb**3) - 1.0/(30*xb**5)
    small = ~big
    if np.any(small):
        xs = x_safe[small]
        shift = 7.0 - np.floor(xs)
        xs_s = xs + shift
        tri_s = 1.0/xs_s + 1.0/(2*xs_s**2) + 1.0/(6*xs_s**3)
        corr = np.zeros_like(xs)
        mk = int(np.max(shift))
        for k in range(mk):
            m = shift > k
            corr[m] += 1.0 / (xs[m] + k)**2
        res[small] = tri_s - corr
    return res

def lgamma_approx(x: np.ndarray) -> np.ndarray:
    x_safe = np.maximum(x, 1e-6)
    return (x_safe - 0.5)*np.log(x_safe) - x_safe + 0.5*np.log(2*np.pi) + 1.0/(12*x_safe)


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

@dataclass
class EDLMetrics:
    total_loss: float
    mse_loss: float
    kl_loss: float
    accuracy: float
    mean_epistemic_u: float

@dataclass
class TrainResult:
    best_val_loss: float
    best_epoch: int
    total_epochs: int
    final_train_metrics: EDLMetrics
    final_val_metrics: Optional[EDLMetrics]
    history: List[Dict[str, float]]
    weights_path: str


# ---------------------------------------------------------------------------
# Model with analytical backprop
# ---------------------------------------------------------------------------

class DirichletEvidentialModel:
    """
    5 -> 16 (ReLU) -> 16 (ReLU) -> 3 -> softplus -> Dirichlet alpha
    Backprop: hybrid — numerical gradient on logits (3 values) + analytical chain rule.
    """
    def __init__(self, input_dim=5, hidden_dim=16, num_classes=3, seed=42):
        np.random.seed(seed)
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.K = num_classes

        # Xavier init
        self.W1 = np.random.randn(input_dim, hidden_dim) * np.sqrt(2.0/input_dim)
        self.b1 = np.zeros((1, hidden_dim))
        self.W2 = np.random.randn(hidden_dim, hidden_dim) * np.sqrt(2.0/hidden_dim)
        self.b2 = np.zeros((1, hidden_dim))
        self.W3 = np.random.randn(hidden_dim, num_classes) * np.sqrt(2.0/hidden_dim)
        self.b3 = np.zeros((1, num_classes))

        # Adam state
        self._m = {}
        self._v = {}
        self._t = 0

        # Forward cache
        self._X = self._z1 = self._a1 = self._z2 = self._a2 = self._logits = None
        self._alphas = self._S = self._probs = None

    # ---- forward ----------------------------------------------------------

    def forward(self, X):
        self._X = X
        N = X.shape[0]

        self._z1 = X @ self.W1 + self.b1
        self._a1 = np.maximum(0.0, self._z1)

        self._z2 = self._a1 @ self.W2 + self.b2
        self._a2 = np.maximum(0.0, self._z2)

        self._logits = self._a2 @ self.W3 + self.b3
        evidence = softplus(self._logits)
        self._alphas = evidence + 1.0
        self._S = np.sum(self._alphas, axis=1, keepdims=True)
        self._probs = self._alphas / self._S
        self._u = self.K / self._S.squeeze(-1)
        return self._logits, self._alphas, self._probs, self._u

    # ---- loss -------------------------------------------------------------

    def _loss_from_logits(self, logits, Y_onehot, kl_weight):
        """Compute loss given logits (used for numerical grad on logits)."""
        evidence = softplus(logits)
        alphas = evidence + 1.0
        S = np.sum(alphas, axis=1, keepdims=True)
        probs = alphas / S

        # MSE
        err_sq = np.sum((Y_onehot - probs)**2, axis=1, keepdims=True)
        var = np.sum((probs * (1.0 - probs)) / (S + 1.0), axis=1, keepdims=True)
        mse = float(np.mean(err_sq + var))

        # KL — Sensoy et al. true-class evidence masking: tilde_alpha_k = y_k + (1 - y_k) * alpha_k
        # Prevents KL penalty from suppressing evidence for the true class when p_true ~ 1.0
        K = self.K
        tilde_alpha = Y_onehot + (1.0 - Y_onehot) * alphas  # y_k + (1 - y_k) ⊙ alpha_k
        tS = np.sum(tilde_alpha, axis=1, keepdims=True)
        t1 = lgamma_approx(tS) - lgamma_approx(np.array([K])) - np.sum(lgamma_approx(tilde_alpha), axis=1, keepdims=True)
        t2 = np.sum((tilde_alpha - 1.0) * (digamma(tilde_alpha) - digamma(tS)), axis=1, keepdims=True)
        kl = float(np.mean(t1 + t2))

        return mse + kl_weight * kl, mse, kl, probs

    def compute_evidential_loss(self, X, Y_onehot, kl_weight=0.1):
        self.forward(X)
        return self._loss_from_logits(self._logits, Y_onehot, kl_weight)

    # ---- backprop ---------------------------------------------------------

    def _backward(self, Y_onehot, kl_weight):
        """
        Compute gradients of all parameters.

        Strategy: compute dL/d(logits) numerically (only 3 values per sample),
        then chain backward analytically through the layers.
        """
        X = self._X
        N = X.shape[0]
        logits = self._logits.copy()
        eps = 1e-5

        # Numerical gradient w.r.t. logits: dL/d(logits)
        d_logits = np.zeros_like(logits)
        for k in range(logits.shape[1]):
            logits[:, k] += eps
            l_plus, _, _, _ = self._loss_from_logits(logits, Y_onehot, kl_weight)
            logits[:, k] -= 2*eps
            l_minus, _, _, _ = self._loss_from_logits(logits, Y_onehot, kl_weight)
            logits[:, k] += eps
            d_logits[:, k] = (l_plus - l_minus) / (2*eps)

        # Chain through linear3: logits = a2 @ W3 + b3
        dW3 = (self._a2.T @ d_logits) / N
        db3 = np.mean(d_logits, axis=0, keepdims=True)

        # Chain through ReLU2: a2 = relu(z2)
        d_a2 = d_logits @ self.W3.T
        d_z2 = d_a2 * (self._z2 > 0).astype(np.float64)

        # Chain through linear2: z2 = a1 @ W2 + b2
        dW2 = (self._a1.T @ d_z2) / N
        db2 = np.mean(d_z2, axis=0, keepdims=True)

        # Chain through ReLU1: a1 = relu(z1)
        d_a1 = d_z2 @ self.W2.T
        d_z1 = d_a1 * (self._z1 > 0).astype(np.float64)

        # Chain through linear1: z1 = X @ W1 + b1
        dW1 = (X.T @ d_z1) / N
        db1 = np.mean(d_z1, axis=0, keepdims=True)

        return [dW1, db1, dW2, db2, dW3, db3]

    # ---- Adam -------------------------------------------------------------

    def _adam_step(self, grads, lr, beta1=0.9, beta2=0.999, eps=1e-8):
        self._t += 1
        params = [self.W1, self.b1, self.W2, self.b2, self.W3, self.b3]
        names = ["W1","b1","W2","b2","W3","b3"]
        for p, g, n in zip(params, grads, names):
            if n not in self._m:
                self._m[n] = np.zeros_like(p)
                self._v[n] = np.zeros_like(p)
            self._m[n] = beta1*self._m[n] + (1-beta1)*g
            self._v[n] = beta2*self._v[n] + (1-beta2)*g**2
            m_hat = self._m[n] / (1 - beta1**self._t)
            v_hat = self._v[n] / (1 - beta2**self._t)
            p -= lr * m_hat / (np.sqrt(v_hat) + eps)
        self.W1, self.b1, self.W2, self.b2, self.W3, self.b3 = params

    # ---- train step -------------------------------------------------------

    def train_step(self, X, Y_onehot, lr=0.005, kl_weight=0.1):
        loss, _, _, _ = self.compute_evidential_loss(X, Y_onehot, kl_weight)
        grads = self._backward(Y_onehot, kl_weight)
        self._adam_step(grads, lr)
        return loss

    # ---- inference --------------------------------------------------------

    def predict(self, X):
        _, alphas, probs, u = self.forward(X)
        return alphas, probs, u

    # ---- persistence ------------------------------------------------------

    def save_weights(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        np.savez(path, W1=self.W1, b1=self.b1, W2=self.W2, b2=self.b2, W3=self.W3, b3=self.b3)
        meta = {"input_dim": self.input_dim, "hidden_dim": self.hidden_dim, "num_classes": self.K}
        with open(path.replace(".npz", "_meta.json"), "w") as f:
            json.dump(meta, f)

    def load_weights(self, path):
        if not os.path.exists(path): return False
        d = np.load(path)
        self.W1, self.b1 = d["W1"], d["b1"]
        self.W2, self.b2 = d["W2"], d["b2"]
        self.W3, self.b3 = d["W3"], d["b3"]
        return True


# ---------------------------------------------------------------------------
# Training loop
# ---------------------------------------------------------------------------

def _onehot(Y, K):
    oh = np.zeros((Y.size, K), dtype=np.float64)
    oh[np.arange(Y.size), Y] = 1.0
    return oh

def _accuracy(preds, Y):
    return float(np.mean(preds == Y))


def train_model(
    model: DirichletEvidentialModel,
    X_train: np.ndarray,
    Y_train: np.ndarray,
    X_val: np.ndarray = None,
    Y_val: np.ndarray = None,
    epochs: int = 100,
    batch_size: int = 64,
    lr: float = 0.005,
    kl_weight: float = 0.1,
    patience: int = 15,
    weights_path: str = "models/_archive_3class/edl_weights.npz",
    verbose: bool = True,
) -> TrainResult:
    Y_train_oh = _onehot(Y_train, model.K)
    N = X_train.shape[0]
    best_val_loss = float("inf")
    best_epoch = 0
    best_weights = [p.copy() for p in [model.W1, model.b1, model.W2, model.b2, model.W3, model.b3]]
    history = []

    for epoch in range(1, epochs+1):
        perm = np.random.permutation(N)
        X_s, Y_s = X_train[perm], Y_train_oh[perm]
        losses = []
        for s in range(0, N, batch_size):
            e = min(s+batch_size, N)
            loss = model.train_step(X_s[s:e], Y_s[s:e], lr=lr, kl_weight=kl_weight)
            losses.append(loss)

        train_loss = float(np.mean(losses))
        _, tmse, tkl, tprobs = model.compute_evidential_loss(X_train, Y_train_oh, kl_weight)
        tac = _accuracy(np.argmax(tprobs, axis=1), Y_train)
        _, _, _, tu = model.forward(X_train)
        mu = float(np.mean(tu))

        rec = {"epoch": epoch, "loss": train_loss, "acc": tac, "u": mu}

        if X_val is not None:
            Y_val_oh = _onehot(Y_val, model.K)
            vl, vmse, vkl, vprobs = model.compute_evidential_loss(X_val, Y_val_oh, kl_weight)
            vacc = _accuracy(np.argmax(vprobs, axis=1), Y_val)
            rec["val_loss"] = vl
            rec["val_acc"] = vacc
            if vl < best_val_loss:
                best_val_loss = vl
                best_epoch = epoch
                best_weights = [p.copy() for p in [model.W1, model.b1, model.W2, model.b2, model.W3, model.b3]]
            if epoch - best_epoch >= patience:
                if verbose: print(f"  Early stop at epoch {epoch} (best: {best_val_loss:.6f} @ {best_epoch})")
                break
        else:
            if train_loss < best_val_loss:
                best_val_loss = train_loss
                best_epoch = epoch
                best_weights = [p.copy() for p in [model.W1, model.b1, model.W2, model.b2, model.W3, model.b3]]

        history.append(rec)
        if verbose and epoch % 10 == 0:
            vs = f" val_loss={rec.get('val_loss',0):.6f} val_acc={rec.get('val_acc',0):.3f}" if X_val is not None else ""
            print(f"  Epoch {epoch:4d}  loss={train_loss:.6f}  acc={tac:.3f}  u={mu:.4f}{vs}")

    model.W1, model.b1, model.W2, model.b2, model.W3, model.b3 = best_weights
    model.save_weights(weights_path)

    Y_train_oh = _onehot(Y_train, model.K)
    tl, tmse, tkl, tprobs = model.compute_evidential_loss(X_train, Y_train_oh, kl_weight)
    tac = _accuracy(np.argmax(tprobs, axis=1), Y_train)
    _, _, _, tu = model.forward(X_train)
    ft = EDLMetrics(total_loss=tl, mse_loss=tmse, kl_loss=tkl, accuracy=tac, mean_epistemic_u=float(np.mean(tu)))

    fv = None
    if X_val is not None:
        Y_val_oh = _onehot(Y_val, model.K)
        vl, vmse, vkl, vprobs = model.compute_evidential_loss(X_val, Y_val_oh, kl_weight)
        vacc = _accuracy(np.argmax(vprobs, axis=1), Y_val)
        _, _, _, vu = model.forward(X_val)
        fv = EDLMetrics(total_loss=vl, mse_loss=vmse, kl_loss=vkl, accuracy=vacc, mean_epistemic_u=float(np.mean(vu)))

    return TrainResult(
        best_val_loss=best_val_loss, best_epoch=best_epoch, total_epochs=len(history),
        final_train_metrics=ft, final_val_metrics=fv, history=history, weights_path=weights_path,
    )
