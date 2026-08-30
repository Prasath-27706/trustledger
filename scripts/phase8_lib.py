"""Phase 8 library (RESEARCH ONLY - nothing here is wired to production).

Single prediction target: VOL_EXPANSION = norm_ratio > q75, where the quantile
threshold is estimated STRICTLY from training rows of each walk-forward split.
Target timeframes: 15m, 1H, 4H only (Phase 7 gate decision).
"""
import sys
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))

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
    from sklearn.metrics import roc_auc_score, roc_curve, precision_recall_curve, \
        balanced_accuracy_score, f1_score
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

    conf = np.maximum(p, 1.0 - p)              # confidence in predicted class
    correct = (pred == y).astype(float)
    ece, _ = expected_calibration_error(conf, correct)
    brier = float(((p - y) ** 2).mean())

    return {"acc": round(float((pred == y).mean()), 4),
            "bal_acc": round(float(balanced_accuracy_score(y, pred)), 4),
            "f1_pos": round(float(f1_score(y, pred, zero_division=0)), 4),
            "precision_pos": round(prec, 4), "recall_pos": round(rec, 4),
            "roc_auc": auc,
            "pr_auc": round(pr_auc, 4) if pr_auc is not None else None,
            **{f"recall@fpr{int(t*100)}": round(r_at_fpr(t), 4) for t in fpr_tols},
            "ece_conf": round(ece, 4), "brier": round(brier, 4),
            "n": int(len(y)), "pos_rate": round(float(y.mean()), 4)}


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
        curve.append({"bin_lo": round(float(bins[b]), 3),
                      "bin_hi": round(float(bins[b + 1]), 3),
                      "n": int(m.sum()), "conf": round(c, 4), "acc": round(a, 4)})
        ece += m.mean() * abs(c - a)
    return float(ece), curve


# ------------------------- EDL-K2 (binary) -------------------------
K2 = 2


def edl_k2_loss(alphas, y_onehot, anneal):
    import torch
    S = alphas.sum(dim=1, keepdim=True)
    ece = (y_onehot * (torch.digamma(S) - torch.digamma(alphas))).sum(dim=1).mean()
    kl = (torch.lgamma(S.squeeze())
          - torch.lgamma(torch.tensor(float(K2), device=alphas.device))
          - torch.lgamma(alphas).sum(dim=1)
          + ((alphas - 1.0) * (torch.digamma(alphas) - torch.digamma(S))).sum(dim=1)
          ).mean()
    return ece + anneal * kl


def edl_k2_forward_np(W, x):
    """Numpy forward: returns evidence (N,2). Mirrors production softplus clip."""
    def sp(z):
        return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))
    a1 = np.maximum(0, x @ W["W1"] + W["b1"])
    a2 = np.maximum(0, a1 @ W["W2"] + W["b2"])
    return sp(a2 @ W["W3"] + W["b3"])


def train_edl_k2(Xtr, ytr, Xv, yv, epochs=60, bs=2048, lr=1e-3, patience=15):
    """Train binary EDL; select best epoch by validation ROC AUC (not holdout)."""
    import torch, torch.nn as nn, torch.nn.functional as F
    from torch.utils.data import Dataset, DataLoader
    from sklearn.metrics import roc_auc_score

    class DS(Dataset):
        def __init__(s, x, y):
            s.X = torch.tensor(x); s.Y = torch.tensor(y)
        def __len__(s):
            return len(s.X)
        def __getitem__(s, i):
            return s.X[i], s.Y[i]

    class Net(nn.Module):
        def __init__(s):
            super().__init__()
            s.net = nn.Sequential(nn.Linear(4, 64), nn.ReLU(),
                                  nn.Linear(64, 64), nn.ReLU(), nn.Linear(64, 2))
        def forward(s, x):
            lo = s.net(x)
            return F.softplus(lo), lo

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tl = DataLoader(DS(Xtr, ytr), batch_size=bs, shuffle=True, num_workers=0,
                    pin_memory=True)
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
            loss = edl_k2_loss(al, F.one_hot(yb, K2).float(), min(1.0, ep / 50.0))
            opt.zero_grad(); loss.backward(); opt.step()
        sched.step()
        model.eval()
        ps, ys, us = [], [], []
        with torch.no_grad():
            for xb, yb in vl:
                xb = xb.to(dev)
                al, _ = model(xb)
                S = al.sum(1)
                bel = (al / S[:, None]).cpu().numpy()
                ps.extend(bel[:, 1]); us.extend((K2 / S).cpu().numpy())
                ys.extend(yb.numpy())
        ps, ys = np.array(ps), np.array(ys)
        auc = float(roc_auc_score(ys, ps)) if len(set(ys.tolist())) > 1 else 0.5
        history.append({"ep": ep, "val_auc": round(auc, 4),
                        "val_u": round(float(np.mean(us)), 4)})
        if auc > best_auc:
            best_auc, best_ep = auc, ep
            best_state = {k: v.detach().cpu().numpy() for k, v in model.state_dict().items()}
        if ep - best_ep >= patience:
            break
    return best_state, best_auc, best_ep, history


def state_to_np(state):
    """Map torch state_dict {net.L.weight/bias} to numpy W1..W3/b1..b3."""
    return {"W1": state["net.0.weight"].T, "b1": state["net.0.bias"].reshape(1, -1),
            "W2": state["net.2.weight"].T, "b2": state["net.2.bias"].reshape(1, -1),
            "W3": state["net.4.weight"].T, "b3": state["net.4.bias"].reshape(1, -1)}


def edl_k2_predict_np(state, mu, sigma, X):
    """Deterministic inference path identical to production numpy inference.
    Accepts torch-style state_dict or pre-converted numpy weights."""
    np_state = state_to_np(state) if "net.0.weight" in state else state
    ev = edl_k2_forward_np(np_state, ((X - mu) / sigma).astype(np.float32))
    alphas = ev + 1.0
    S = alphas.sum(axis=1)
    u = K2 / S
    p_pos = alphas[:, 1] / S
    return {"p_pos": p_pos.astype(np.float64), "u": u.astype(np.float64),
            "S": S.astype(np.float64), "evidence": ev.astype(np.float64)}


def u_error_auc(u, correct):
    """AUC that HIGHER uncertainty associates with INCORRECT predictions.
    0.5 = uninformative; <0.5 = inverted signal; >0.5 = useful."""
    u = np.asarray(u, dtype=np.float64)
    err = (~np.asarray(correct, dtype=bool)).astype(int)
    if err.sum() == 0 or (1 - err).sum() == 0:
        return None
    order = np.argsort(u)
    ranks = np.empty(len(u)); ranks[order] = np.arange(len(u))
    n1, n0 = int(err.sum()), int((1 - err).sum())
    return round(float((ranks[err == 1].sum() - n1 * (n1 - 1) / 2) / (n1 * n0)), 4)


def abstention_curve(y, pred, u, thresholds):
    """Coverage/accuracy when refusing predictions with u above each threshold."""
    y = np.asarray(y); pred = np.asarray(pred); u = np.asarray(u)
    rows = []
    base_acc = float((pred == y).mean())
    for t in thresholds:
        keep = u <= t
        cov = float(keep.mean())
        acc = float((pred[keep] == y[keep]).mean()) if keep.any() else None
        rows.append({"threshold": round(float(t), 3),
                     "abstained_pct": round((1 - cov) * 100, 2),
                     "coverage": round(cov, 4),
                     "accuracy_remaining": round(acc, 4) if acc is not None else None,
                     "delta_vs_full": round(acc - base_acc, 4) if acc is not None else None})
    return rows


# ------------------------- data hygiene -------------------------
# Degenerate-candle filter. 15m source data contains ~30k flat candles
# (high==low, dead sessions); their exponentially-decayed ATR collapses toward
# zero, producing absurd norm_ratio values (~1e6). Healthy 15m ATR starts at
# ~1e-5. This is a fixed data-quality constant, NOT tuned on any split.
ATR_FLOOR = 1e-5


def hygiene_mask(atr_slice):
    """Rows whose ATR denominator is non-degenerate. Pure function."""
    a = np.asarray(atr_slice, dtype=np.float64)
    return np.isfinite(a) & (a >= ATR_FLOOR)


def hygiene_report(atr_slice):
    a = np.asarray(atr_slice, dtype=np.float64)
    return {"n": int(len(a)),
            "n_excluded_zero": int((a == 0).sum()),
            "n_excluded_below_floor": int(((a > 0) & (a < ATR_FLOOR)).sum()),
            "n_kept": int(hygiene_mask(a).sum())}
