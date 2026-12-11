"""Phase 8 library (RESEARCH & TRAINING - used offline to train/verify K=2 heads).

Single prediction target: VOL_EXPANSION = norm_ratio > q75 (or persistent
expansion), where thresholds are estimated STRICTLY from training rows of each
walk-forward split.
Target timeframes: 15m, 1H, 4H only (Phase 7 gate decision).
"""
import math
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TARGET_TFS = ["15m", "1H", "4H"]
EXCLUDED_TFS = ["1m", "5m", "1D"]
QUANTILE = 0.75


def q75_threshold(nr_train):
    """Quantile threshold from TRAINING ROWS ONLY. Pure function of its input."""
    nr_train = np.asarray(nr_train, dtype=np.float64)
    return float(np.nanquantile(nr_train[np.isfinite(nr_train)], QUANTILE))


def vol_target(nr_slice, thr):
    """Binary target from a norm_ratio slice and an externally supplied thr."""
    nr = np.asarray(nr_slice, dtype=np.float64)
    out = np.zeros(len(nr), dtype=np.int64)
    ok = np.isfinite(nr)
    out[ok] = (nr[ok] > thr).astype(np.int64)
    return out


# ----------------------------- metrics -----------------------------
def binary_metrics(y, p, fpr_tols=(0.05, 0.10)):
    """Full metric set for score p against binary y."""
    from sklearn.metrics import (
        roc_auc_score,
        roc_curve,
        precision_recall_curve,
        balanced_accuracy_score,
        f1_score,
    )

    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=np.float64)
    pred = (p >= 0.5).astype(int)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)

    def r_at_fpr(tol):
        fpr, tpr, _ = roc_curve(y, p)
        ok = fpr <= tol
        return float(tpr[ok].max()) if ok.any() else 0.0

    try:
        auc = round(float(roc_auc_score(y, p)), 4)
    except ValueError:
        auc = None
    pr, rc, _ = precision_recall_curve(y, p)
    pr_auc = float(np.trapezoid(pr[::-1], rc[::-1])) if len(pr) > 1 else None

    conf = np.maximum(p, 1.0 - p)
    correct = (pred == y).astype(float)
    ece, _ = expected_calibration_error(conf, correct)
    brier = float(((p - y) ** 2).mean())

    return {
        "acc": round(float((pred == y).mean()), 4),
        "bal_acc": round(float(balanced_accuracy_score(y, pred)), 4),
        "f1_pos": round(float(f1_score(y, pred, zero_division=0)), 4),
        "precision_pos": round(prec, 4),
        "recall_pos": round(rec, 4),
        "roc_auc": auc,
        "pr_auc": round(pr_auc, 4) if pr_auc is not None else None,
        **{f"recall@fpr{int(t * 100)}": round(r_at_fpr(t), 4) for t in fpr_tols},
        "ece_conf": round(ece, 4),
        "brier": round(brier, 4),
        "n": int(len(y)),
        "pos_rate": round(float(y.mean()), 4),
    }


def expected_calibration_error(conf, correct, n_bins=15):
    conf = np.asarray(conf, dtype=np.float64)
    correct = np.asarray(correct, dtype=np.float64)
    bins = np.linspace(0, 1, n_bins + 1)
    idx = np.digitize(conf, bins) - 1
    ece, curve = 0.0, []
    for b in range(n_bins):
        m = idx == b
        if not m.any():
            continue
        c, a = float(conf[m].mean()), float(correct[m].mean())
        curve.append(
            {
                "bin_lo": round(float(bins[b]), 3),
                "bin_hi": round(float(bins[b + 1]), 3),
                "n": int(m.sum()),
                "conf": round(c, 4),
                "acc": round(a, 4),
            }
        )
        ece += m.mean() * abs(c - a)
    return float(ece), curve


# ------------------------- EDL-K2 (binary) -------------------------
K2 = 2


def edl_k2_loss(alphas, y_onehot, anneal):
    """Sensoy et al. (2018) Evidential MSE + true-class-masked Dirichlet KL."""
    import torch

    S = alphas.sum(dim=1, keepdim=True)
    p = alphas / S
    mse = (
        ((y_onehot - p) ** 2).sum(dim=1)
        + (p * (1.0 - p) / (S + 1.0)).sum(dim=1)
    ).mean()
    alpha_tilde = y_onehot + (1.0 - y_onehot) * alphas
    S_tilde = alpha_tilde.sum(dim=1, keepdim=True)
    kl = (
        torch.lgamma(S_tilde.squeeze(-1))
        - math.lgamma(float(K2))
        - torch.lgamma(alpha_tilde).sum(dim=1)
        + ((alpha_tilde - 1.0) * (torch.digamma(alpha_tilde) - torch.digamma(S_tilde))).sum(dim=1)
    ).mean()
    return mse + anneal * kl


def _layernorm_np(x: np.ndarray, w: np.ndarray, b: np.ndarray, eps: float = 1e-5) -> np.ndarray:
    mean = x.mean(axis=-1, keepdims=True)
    var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
    return ((x - mean) / np.sqrt(var + eps)) * w + b


def _silu_np(x: np.ndarray) -> np.ndarray:
    return x / (1.0 + np.exp(-np.clip(x, -60.0, 60.0)))


def edl_k2_forward_np(W, x):
    """Numpy forward: returns evidence (N,2). Supports legacy 4D ReLU and 19F LN+SiLU."""
    def sp(z):
        return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))

    x_arr = np.asarray(x, dtype=np.float64)
    if "ln1_w" in W:
        z1 = _layernorm_np(x_arr @ W["W1"] + W["b1"], W["ln1_w"], W["ln1_b"])
        a1 = _silu_np(z1)
        z2 = _layernorm_np(a1 @ W["W2"] + W["b2"], W["ln2_w"], W["ln2_b"])
        a2 = _silu_np(z2)
        return sp(a2 @ W["W3"] + W["b3"])

    a1 = np.maximum(0.0, x_arr @ W["W1"] + W["b1"])
    a2 = np.maximum(0.0, a1 @ W["W2"] + W["b2"])
    return sp(a2 @ W["W3"] + W["b3"])


def train_edl_k2(Xtr, ytr, Xv, yv, epochs=60, bs=2048, lr=1e-3, patience=15):
    """Train legacy 4-D binary EDL; select best epoch by validation ROC AUC."""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from torch.utils.data import Dataset, DataLoader
    from sklearn.metrics import roc_auc_score

    class DS(Dataset):
        def __init__(s, x, y):
            s.X = torch.tensor(x)
            s.Y = torch.tensor(y)

        def __len__(s):
            return len(s.X)

        def __getitem__(s, i):
            return s.X[i], s.Y[i]

    class Net(nn.Module):
        def __init__(s):
            super().__init__()
            s.net = nn.Sequential(
                nn.Linear(4, 64),
                nn.ReLU(),
                nn.Linear(64, 64),
                nn.ReLU(),
                nn.Linear(64, 2),
            )

        def forward(s, x):
            lo = s.net(x)
            return F.softplus(lo) + 1.0, lo

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tl = DataLoader(DS(Xtr, ytr), batch_size=bs, shuffle=True, num_workers=0)
    vl = DataLoader(DS(Xv, yv), batch_size=bs, shuffle=False)
    model = Net().to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-5)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)

    best_auc, best_ep, best_state = -1.0, 0, None
    history = []
    for ep in range(1, epochs + 1):
        model.train()
        for xb, yb in tl:
            xb, yb = xb.to(dev), yb.to(dev)
            al, _ = model(xb)
            loss = edl_k2_loss(al, F.one_hot(yb, K2).float(), 0.1 * min(1.0, ep / 30.0))
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()
        model.eval()
        ps, ys, us = [], [], []
        with torch.no_grad():
            for xb, yb in vl:
                xb = xb.to(dev)
                al, _ = model(xb)
                S = al.sum(1)
                bel = (al / S[:, None]).cpu().numpy()
                ps.extend(bel[:, 1])
                us.extend((K2 / S).cpu().numpy())
                ys.extend(yb.numpy())
        ps, ys = np.array(ps), np.array(ys)
        auc = float(roc_auc_score(ys, ps)) if len(set(ys.tolist())) > 1 else 0.5
        history.append(
            {
                "ep": ep,
                "val_auc": round(auc, 4),
                "val_u": round(float(np.mean(us)), 4),
            }
        )
        if auc > best_auc:
            best_auc, best_ep = auc, ep
            best_state = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
        if ep - best_ep >= patience:
            break
    return best_state, best_auc, best_ep, history


def train_stationary_edl_k2(
    Xtr,
    ytr,
    Xv,
    yv,
    epochs=35,
    bs=1024,
    lr=1e-3,
    hidden=64,
    dropout=0.2,
    kl_weight=0.1,
    patience=12,
    seed=42,
):
    """Train stationary 19-D LayerNorm+SiLU binary EDL with Sensoy masked KL."""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from torch.utils.data import TensorDataset, DataLoader
    from sklearn.metrics import roc_auc_score

    torch.manual_seed(seed)
    np.random.seed(seed)
    in_dim = int(Xtr.shape[1])

    class StationaryNet(nn.Module):
        def __init__(s):
            super().__init__()
            s.net = nn.Sequential(
                nn.Linear(in_dim, hidden),
                nn.LayerNorm(hidden),
                nn.SiLU(),
                nn.Dropout(dropout),
                nn.Linear(hidden, hidden),
                nn.LayerNorm(hidden),
                nn.SiLU(),
                nn.Dropout(dropout),
                nn.Linear(hidden, K2),
            )

        def forward(s, x):
            lo = s.net(x)
            return F.softplus(lo) + 1.0, lo

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    Xtr_t = torch.from_numpy(np.asarray(Xtr, dtype=np.float32))
    ytr_t = torch.from_numpy(np.asarray(ytr, dtype=np.int64))
    Xv_t = torch.from_numpy(np.asarray(Xv, dtype=np.float32)).to(dev)
    yv_np = np.asarray(yv, dtype=np.int64)

    tl = DataLoader(TensorDataset(Xtr_t, ytr_t), batch_size=bs, shuffle=True, num_workers=0)
    model = StationaryNet().to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-3)

    best_auc, best_ep, best_state = -1.0, 0, None
    history = []
    anneal_denom = max(1.0, epochs * 0.5)
    for ep in range(1, epochs + 1):
        model.train()
        for xb, yb in tl:
            xb, yb = xb.to(dev), yb.to(dev)
            al, _ = model(xb)
            loss = edl_k2_loss(al, F.one_hot(yb, K2).float(), kl_weight * min(1.0, ep / anneal_denom))
            opt.zero_grad()
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            al_v, _ = model(Xv_t)
            S_v = al_v.sum(dim=1)
            ps = (al_v[:, 1] / S_v).cpu().numpy()
            us = (K2 / S_v).cpu().numpy()
        auc = float(roc_auc_score(yv_np, ps)) if len(set(yv_np.tolist())) > 1 else 0.5
        history.append(
            {
                "ep": ep,
                "val_auc": round(auc, 4),
                "val_u": round(float(np.mean(us)), 4),
            }
        )
        if auc > best_auc:
            best_auc, best_ep = auc, ep
            best_state = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
        if ep - best_ep >= patience:
            break
    return best_state, best_auc, best_ep, history


def state_to_np(state):
    """Map torch state_dict {net.L.weight/bias} to numpy weight dict."""
    if "net.8.weight" in state:
        return {
            "W1": state["net.0.weight"].T.astype(np.float64),
            "b1": state["net.0.bias"].reshape(1, -1).astype(np.float64),
            "ln1_w": state["net.1.weight"].reshape(1, -1).astype(np.float64),
            "ln1_b": state["net.1.bias"].reshape(1, -1).astype(np.float64),
            "W2": state["net.4.weight"].T.astype(np.float64),
            "b2": state["net.4.bias"].reshape(1, -1).astype(np.float64),
            "ln2_w": state["net.5.weight"].reshape(1, -1).astype(np.float64),
            "ln2_b": state["net.5.bias"].reshape(1, -1).astype(np.float64),
            "W3": state["net.8.weight"].T.astype(np.float64),
            "b3": state["net.8.bias"].reshape(1, -1).astype(np.float64),
        }
    return {
        "W1": state["net.0.weight"].T,
        "b1": state["net.0.bias"].reshape(1, -1),
        "W2": state["net.2.weight"].T,
        "b2": state["net.2.bias"].reshape(1, -1),
        "W3": state["net.4.weight"].T,
        "b3": state["net.4.bias"].reshape(1, -1),
    }


def edl_k2_predict_np(state, mu, sigma, X, clip_z=6.0):
    """Deterministic inference path identical to production numpy inference."""
    np_state = state_to_np(state) if "net.0.weight" in state else state
    z = (np.asarray(X, dtype=np.float64) - mu) / sigma
    if "ln1_w" in np_state and clip_z is not None:
        z = np.clip(z, -float(clip_z), float(clip_z))
        ev = edl_k2_forward_np(np_state, z.astype(np.float32))
    else:
        ev = edl_k2_forward_np(np_state, z.astype(np.float32))
    alphas = ev + 1.0
    S = alphas.sum(axis=1)
    u = K2 / S
    p_pos = alphas[:, 1] / S
    return {
        "p_pos": p_pos.astype(np.float64),
        "u": u.astype(np.float64),
        "S": S.astype(np.float64),
        "evidence": ev.astype(np.float64),
    }


def u_error_auc(u, correct):
    """AUC that HIGHER uncertainty associates with INCORRECT predictions."""
    u = np.asarray(u, dtype=np.float64)
    err = (~np.asarray(correct, dtype=bool)).astype(int)
    if err.sum() == 0 or (1 - err).sum() == 0:
        return None
    order = np.argsort(u)
    ranks = np.empty(len(u))
    ranks[order] = np.arange(len(u))
    n1, n0 = int(err.sum()), int((1 - err).sum())
    return round(float((ranks[err == 1].sum() - n1 * (n1 - 1) / 2) / (n1 * n0)), 4)


def abstention_curve(y, pred, u, thresholds):
    """Coverage/accuracy when refusing predictions with u above each threshold."""
    y = np.asarray(y)
    pred = np.asarray(pred)
    u = np.asarray(u)
    rows = []
    base_acc = float((pred == y).mean())
    for t in thresholds:
        keep = u <= t
        cov = float(keep.mean())
        acc = float((pred[keep] == y[keep]).mean()) if keep.any() else None
        rows.append(
            {
                "threshold": round(float(t), 3),
                "abstained_pct": round((1 - cov) * 100, 2),
                "coverage": round(cov, 4),
                "accuracy_remaining": round(acc, 4) if acc is not None else None,
                "delta_vs_full": round(acc - base_acc, 4) if acc is not None else None,
            }
        )
    return rows


# ------------------------- data hygiene -------------------------
ATR_FLOOR = 1e-5


def hygiene_mask(atr_slice):
    """Rows whose ATR denominator is non-degenerate. Pure function."""
    a = np.asarray(atr_slice, dtype=np.float64)
    return np.isfinite(a) & (a >= ATR_FLOOR)


def hygiene_report(atr_slice):
    a = np.asarray(atr_slice, dtype=np.float64)
    return {
        "n": int(len(a)),
        "n_excluded_zero": int((a == 0).sum()),
        "n_excluded_below_floor": int(((a > 0) & (a < ATR_FLOOR)).sum()),
        "n_kept": int(hygiene_mask(a).sum()),
    }
