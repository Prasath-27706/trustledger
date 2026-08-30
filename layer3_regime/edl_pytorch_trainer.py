"""
Layer 3 — PyTorch GPU Trainer for Dirichlet Evidential Deep Learning (EDL).

Memory-efficient: loads CSV directly as numpy arrays (no Python dicts),
vectorised feature extraction, chunks the 9.67M bars to fit in 8GB RAM.

Trains 5→32→32→3 EDL on GTX 1650 GPU, saves NumPy weights compatible
with evidential_edl.py inference.
"""
import os
import sys
import json
import time
import numpy as np
from typing import Tuple

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader


# ---------------------------------------------------------------------------
# 1. Data Loading — numpy arrays directly (no Python dicts)
# ---------------------------------------------------------------------------

def load_csv_chunked(csv_path: str, skip: int = 0, take: int = None) -> np.ndarray:
    """Load CSV directly into numpy float64 array. ~1/10 the RAM of dicts."""
    arr = np.loadtxt(
        csv_path, delimiter=",", skiprows=1 + skip,
        max_rows=take, dtype=np.float64, comments=None
    )
    return arr  # columns: [timestamp, open, high, low, close]


# ---------------------------------------------------------------------------
# 2. Feature Extraction — fully vectorised numpy
# ---------------------------------------------------------------------------

def _rolling_ema(data: np.ndarray, period: int) -> np.ndarray:
    """Fully vectorised EMA via pandas-like expanding mean with weight decay."""
    import pandas as pd
    return pd.Series(data).ewm(span=period, adjust=False).mean().to_numpy()


def _rolling_std(data: np.ndarray, period: int):
    """Fully vectorised rolling standard deviation via pandas. Returns pandas Series."""
    import pandas as pd
    return pd.Series(data).rolling(period).std()


def _rolling_sum(data: np.ndarray, period: int) -> np.ndarray:
    """Fully vectorised rolling sum via cumulative sum."""
    cs = np.cumsum(data)
    out = np.empty_like(data)
    out[:period - 1] = np.nan
    out[period - 1] = cs[period - 1]
    out[period:] = cs[period:] - cs[:-period]
    return out


def extract_features(data: np.ndarray, atr_period=14, adx_period=14,
                     vol_period=20) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Extract 5 features + labels from raw bar array. Fully vectorised — no Python loops."""
    highs = data[:, 2]
    lows = data[:, 3]
    closes = data[:, 4]
    n = len(closes)

    print(f"  Vectorised feature extraction on {n:,} bars...")

    # --- Log returns ---
    log_returns = np.zeros(n, dtype=np.float64)
    log_returns[1:] = np.log(closes[1:] / closes[:-1])

    # --- True Range (vectorised) ---
    prev_close = np.empty(n, dtype=np.float64)
    prev_close[0] = closes[0]
    prev_close[1:] = closes[:-1]
    tr = np.maximum(
        highs - lows,
        np.maximum(np.abs(highs - prev_close), np.abs(lows - prev_close))
    )

    # --- ATR (EMA of TR, vectorised via pandas) ---
    atr = _rolling_ema(tr, atr_period)

    # --- Realised Volatility (rolling std of log returns) ---
    realised_vol = _rolling_std(log_returns, vol_period).fillna(0.0).to_numpy().astype(np.float64)

    # --- ADX: rolling sums of TR, +DM, -DM (vectorised via cumsum) ---
    up_move = np.diff(highs, prepend=highs[0])
    down_move = -np.diff(lows, prepend=lows[0])
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    sum_tr = _rolling_sum(tr, adx_period)
    sum_pdm = _rolling_sum(plus_dm, adx_period)
    sum_mdm = _rolling_sum(minus_dm, adx_period)

    safe_sum_tr = np.where(sum_tr > 0, sum_tr, 1.0)
    pdi = 100.0 * sum_pdm / safe_sum_tr
    mdi = 100.0 * sum_mdm / safe_sum_tr
    di_sum = pdi + mdi
    safe_di_sum = np.where(di_sum > 0, di_sum, 1.0)
    dx = np.where(di_sum > 0, 100.0 * np.abs(pdi - mdi) / safe_di_sum, 0.0)

    adx = _rolling_ema(dx, adx_period)

    # --- Build features and labels (vectorised) ---
    start_valid = adx_period * 2 + vol_period

    safe_closes = np.where(closes[start_valid:] > 0, closes[start_valid:], 0.001)
    atr_col = atr[start_valid:] / safe_closes
    adx_col = adx[start_valid:]
    rv_col = realised_vol[start_valid:]
    lr_col = log_returns[start_valid:]

    X = np.column_stack([
        atr_col.astype(np.float32),
        adx_col.astype(np.float32),
        rv_col.astype(np.float32),
        lr_col.astype(np.float32),
        np.ones(len(atr_col), dtype=np.float32),
    ])

    vol_75 = np.percentile(rv_col, 75)
    Y = np.where(
        rv_col > vol_75, 2,
        np.where(adx_col > 25.0, 0, 1)
    ).astype(np.int64)

    mu = X.mean(axis=0).astype(np.float32)
    sigma = (X.std(axis=0) + 1e-8).astype(np.float32)
    X = (X - mu) / sigma

    return X, Y, mu, sigma


class EDLDataset(Dataset):
    def __init__(self, X, Y):
        self.X = torch.tensor(X, dtype=torch.float32)
        self.Y = torch.tensor(Y, dtype=torch.long)

    def __len__(self):
        return len(self.X)

    def __getitem__(self, idx):
        return self.X[idx], self.Y[idx]


class EDLNet(nn.Module):
    def __init__(self, input_dim=5, hidden_dim=16, num_classes=3):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, num_classes),
        )

    def forward(self, x):
        logits = self.net(x)
        evidence = F.softplus(logits)
        alphas = evidence + 1.0
        return alphas, logits


def evidential_loss(alphas, y_onehot, annealing):
    S = alphas.sum(dim=1, keepdim=True)
    K = alphas.shape[1]
    ece = (y_onehot * (torch.digamma(S) - torch.digamma(alphas))).sum(dim=1).mean()
    S_flat = alphas.sum(dim=1)
    kl_term = (
        torch.lgamma(S_flat)
        - torch.lgamma(torch.tensor(float(K), device=alphas.device))
        - torch.lgamma(alphas).sum(dim=1)
        + ((alphas - 1.0) * (torch.digamma(alphas) - torch.digamma(S))).sum(dim=1)
    ).mean()
    return ece + annealing * kl_term


def train_edl(
    csv_path: str,
    epochs: int = 100,
    batch_size: int = 2048,
    lr: float = 0.001,
    patience: int = 15,
    subsample: int = None,
    save_dir: str = "models",
):
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Device: {device}")
    if device.type == "cuda":
        print(f"GPU: {torch.cuda.get_device_name(0)}")
        vram = torch.cuda.get_device_properties(0).total_memory / 1e9
        print(f"VRAM: {vram:.1f} GB")

    print(f"\nLoading {csv_path}...")
    t0 = time.time()
    if subsample and subsample > 0:
        all_data = load_csv_chunked(csv_path)
        step = max(1, len(all_data) // subsample)
        data = all_data[::step]
        del all_data
        print(f"Loaded {len(data):,} bars (1/{step} subsample) in {time.time()-t0:.1f}s")
    else:
        data = load_csv_chunked(csv_path)
        print(f"Loaded {len(data):,} bars in {time.time()-t0:.1f}s")

    print("\nExtracting features...")
    t0 = time.time()
    X, Y, mu, sigma = extract_features(data)
    del data
    print(f"Features: X={X.shape}, Y={Y.shape} in {time.time()-t0:.1f}s")

    unique, counts = np.unique(Y, return_counts=True)
    total = len(Y)
    print(f"\nClass distribution:")
    labels = ["TRENDING", "RANGING", "HIGH_VOLATILITY"]
    for u, c in zip(unique, counts):
        print(f"  {labels[u]:20s}: {c:8d} ({c/total*100:.1f}%)")

    split = int(0.9 * len(X))
    X_train, X_val = X[:split], X[split:]
    Y_train, Y_val = Y[:split], Y[split:]
    print(f"\nTrain: {len(X_train):,} | Val: {len(X_val):,}")

    train_loader = DataLoader(
        EDLDataset(X_train, Y_train), batch_size=batch_size, shuffle=True,
        num_workers=2, pin_memory=True, persistent_workers=True
    )
    val_loader = DataLoader(
        EDLDataset(X_val, Y_val), batch_size=batch_size, shuffle=False,
        num_workers=2, pin_memory=True, persistent_workers=True
    )

    model = EDLNet(input_dim=5, hidden_dim=64, num_classes=3).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-5)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    n_params = sum(p.numel() for p in model.parameters())
    print(f"\nModel: 5→64→64→3 ({n_params:,} parameters)")
    print(f"Training: {epochs} epochs, batch={batch_size}, lr={lr}\n")

    best_val_acc = 0.0
    best_epoch = 0
    best_state = None
    history = []

    print("=" * 70)
    for epoch in range(1, epochs + 1):
        t0 = time.time()

        model.train()
        tr_loss, tr_correct, tr_total = 0.0, 0, 0
        for X_b, Y_b in train_loader:
            X_b, Y_b = X_b.to(device, non_blocking=True), Y_b.to(device, non_blocking=True)
            Y_oh = F.one_hot(Y_b, 3).float()
            alphas, _ = model(X_b)
            annealing = min(1.0, epoch / 50.0)
            loss = evidential_loss(alphas, Y_oh, annealing)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            tr_loss += loss.item() * len(Y_b)
            tr_correct += (alphas.argmax(dim=1) == Y_b).sum().item()
            tr_total += len(Y_b)
        scheduler.step()

        model.eval()
        vl_loss, vl_correct, vl_total = 0.0, 0, 0
        vl_u_sum = 0.0
        vl_u_n = 0
        with torch.no_grad():
            for X_b, Y_b in val_loader:
                X_b, Y_b = X_b.to(device, non_blocking=True), Y_b.to(device, non_blocking=True)
                Y_oh = F.one_hot(Y_b, 3).float()
                alphas, _ = model(X_b)
                loss = evidential_loss(alphas, Y_oh, annealing)
                vl_loss += loss.item() * len(Y_b)
                vl_correct += (alphas.argmax(dim=1) == Y_b).sum().item()
                vl_total += len(Y_b)
                S = alphas.sum(dim=1)
                vl_u_sum += (3.0 / S).sum().item()
                vl_u_n += len(Y_b)

        rec = {
            "epoch": epoch,
            "tr_loss": tr_loss / tr_total, "tr_acc": tr_correct / tr_total,
            "val_loss": vl_loss / vl_total, "val_acc": vl_correct / vl_total,
            "val_u": vl_u_sum / vl_u_n,
        }
        history.append(rec)

        if rec["val_acc"] > best_val_acc:
            best_val_acc = rec["val_acc"]
            best_epoch = epoch
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            marker = " *"
        else:
            marker = ""

        if epoch % 5 == 0 or epoch == 1 or marker:
            print(f"  Ep {epoch:4d}/{epochs} | "
                  f"tr_loss={rec['tr_loss']:.4f} acc={rec['tr_acc']:.3f} | "
                  f"val_loss={rec['val_loss']:.4f} acc={rec['val_acc']:.3f} u={rec['val_u']:.4f} | "
                  f"{time.time()-t0:.1f}s{marker}")

        if epoch - best_epoch >= patience:
            print(f"\n  Early stop @ epoch {epoch} (best: epoch {best_epoch})")
            break

    print("\n" + "=" * 70)
    print(f"Saving best model (epoch {best_epoch}, val_acc={best_val_acc:.4f})...")
    model.load_state_dict(best_state)
    model.eval()

    os.makedirs(save_dir, exist_ok=True)
    state = model.state_dict()
    np.savez(
        os.path.join(save_dir, "edl_weights.npz"),
        W1=state["net.0.weight"].cpu().numpy().T,
        b1=state["net.0.bias"].cpu().numpy().reshape(1, -1),
        W2=state["net.2.weight"].cpu().numpy().T,
        b2=state["net.2.bias"].cpu().numpy().reshape(1, -1),
        W3=state["net.4.weight"].cpu().numpy().T,
        b3=state["net.4.bias"].cpu().numpy().reshape(1, -1),
    )
    np.savez(
        os.path.join(save_dir, "edl_norm_stats.npz"),
        mu=mu, sigma=sigma,
    )
    with open(os.path.join(save_dir, "edl_weights_meta.json"), "w") as f:
        json.dump({
            "input_dim": 5, "hidden_dim": 32, "num_classes": 3,
            "training_samples": len(X_train), "val_samples": len(X_val),
            "best_epoch": best_epoch, "best_val_acc": float(best_val_acc),
            "device": str(device),
        }, f, indent=2)
    with open(os.path.join(save_dir, "edl_training_history.json"), "w") as f:
        json.dump(history, f, indent=2)

    print("\nVerifying saved weights with NumPy inference...")
    verify_inference(os.path.join(save_dir, "edl_weights.npz"), mu, sigma)

    print("\n" + "=" * 70)
    print(f"DONE. Best epoch: {best_epoch}, val_acc: {best_val_acc:.4f}")
    print(f"Weights: {save_dir}/edl_weights.npz")
    print("=" * 70)


def verify_inference(weights_path, mu, sigma):
    from layer3_regime.evidential_edl import DirichletEvidentialNN
    from layer3_regime.classifier import RegimeFeatures

    nn_infer = DirichletEvidentialNN(num_classes=3, seed=42, weights_path=weights_path)
    nn_infer._norm_mu = mu
    nn_infer._norm_sigma = sigma

    quiet = RegimeFeatures(atr=0.0001, adx=5.0, realised_volatility=0.0001,
                           log_return=0.00001, volume_ratio=1.0)
    noisy = RegimeFeatures(atr=0.001, adx=40.0, realised_volatility=0.0005,
                           log_return=0.001, volume_ratio=2.0)
    crash = RegimeFeatures(atr=0.005, adx=70.0, realised_volatility=0.002,
                           log_return=0.01, volume_ratio=5.0)

    out_q = nn_infer.predict(quiet)
    out_n = nn_infer.predict(noisy)
    out_c = nn_infer.predict(crash)

    print(f"  Quiet:  regime={out_q.predicted_regime.value:15s} u={out_q.epistemic_uncertainty_u:.4f}")
    print(f"  Noisy:  regime={out_n.predicted_regime.value:15s} u={out_n.epistemic_uncertainty_u:.4f}")
    print(f"  Crash:  regime={out_c.predicted_regime.value:15s} u={out_c.epistemic_uncertainty_u:.4f}")
    print(f"  Monotonic u: {out_q.epistemic_uncertainty_u <= out_n.epistemic_uncertainty_u <= out_c.epistemic_uncertainty_u}")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--data", default="data/raw_m1/eurusd-m1-bid-2003-05-04T19-2025-12-31.csv")
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--batch-size", type=int, default=2048)
    p.add_argument("--lr", type=float, default=0.001)
    p.add_argument("--subsample", type=int, default=None)
    p.add_argument("--save-dir", default="models")
    args = p.parse_args()

    train_edl(
        csv_path=args.data,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        subsample=args.subsample,
        save_dir=args.save_dir,
    )
