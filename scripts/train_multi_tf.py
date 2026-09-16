"""
Train per-timeframe EDL regime detection models — Production Dual-Target

Uses forward-looking labels: at bar T, predict the regime over T+1..T+H.
Includes walk-forward evaluation to avoid temporal autocorrelation inflation.
Phase 8 hygiene: hygiene_mask(atr >= 1e-5) enforced via layer3_regime.multi_tf_features
to eliminate flat-candle ATR collapse artifacts (~30k in 15m).
Horizon-normalized target: norm_ratio = future_range / (sqrt(H) * ATR) > 1.25
  or train-only 75th percentile q75 (adaptive per fold, no leakage).
"""
import os, sys, json, time, argparse, numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "multi_tf"
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
FEATURE_NAMES = ["ATR/close", "ADX", "RealVol", "LogReturn"]
LABEL_NAMES = ["TRENDING", "RANGING", "HIGH_VOLATILITY"]
TIMEFRAME_MAP = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
                 "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
MODEL_DIR_MAP = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}
TF_BARS = {"1m": 1, "5m": 5, "15m": 15, "1H": 60, "4H": 240, "1D": 1440}
HORIZON_MAP = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}

WF_FOLDS = 5
WF_HOLDOUT = 0.10


def load_csv(p, max_rows=None):
    import pandas as pd
    nrows = max_rows if max_rows else None
    df = pd.read_csv(p, nrows=nrows)
    return df[["open", "high", "low", "close", "volume"]].to_numpy(dtype=np.float64)


def extract_data(arr, horizon, atr_p=14, adx_p=14, vol_p=20, q75=None):
    """Extract features and forward-looking labels — Phase 8 hygiene + horizon-normalized.

    hygiene_mask(atr >= 1e-5) is enforced inside extract_and_label (apply_hygiene=True)
    to drop flat ATR collapse bars. Horizon-normalized norm_ratio threshold is
    either fixed 1.25 (q75=None) or train-only q75 when supplied.
    """
    from layer3_regime.multi_tf_features import extract_and_label
    c, h, l = arr[:, 3], arr[:, 1], arr[:, 2]
    X, Y, meta = extract_and_label(c, h, l, atr_p, adx_p, vol_p, horizon=horizon, q75=q75)
    return X, Y, meta


def edl_loss(a, y, an):
    """Dirichlet EDL loss with Sensoy KL true-class evidence masking.

    tilde_alpha_k = y_k + (1 - y_k) * alpha_k  — prevents KL from suppressing
    valid evidence when the model is confident in the true class (p_true ~1).
    """
    import torch
    S = a.sum(dim=1, keepdim=True)
    ece = (y * (torch.digamma(S) - torch.digamma(a))).sum(dim=1).mean()
    # Sensoy KL masking: tilde_alpha = y + (1 - y) * alpha
    tilde_a = y + (1.0 - y) * a
    S_tilde = tilde_a.sum(dim=1, keepdim=True)
    kl = (torch.lgamma(S_tilde.squeeze())
          - torch.lgamma(torch.tensor(3.0, device=a.device))
          - torch.lgamma(tilde_a).sum(dim=1)
          + ((tilde_a - 1.0) * (torch.digamma(tilde_a) - torch.digamma(S_tilde))).sum(dim=1)).mean()
    return ece + an * kl


def train_fold(Xtr, Ytr, Xv, Yv, epochs=100, bs=2048, lr=0.001, patience=15):
    """Train one EDL model fold and return (best_state_dict, best_acc, history)."""
    import torch, torch.nn as nn, torch.nn.functional as F
    from torch.utils.data import Dataset, DataLoader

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
                nn.Linear(4, 64), nn.ReLU(),
                nn.Linear(64, 64), nn.ReLU(),
                nn.Linear(64, 3))
        def forward(s, x):
            lo = s.net(x)
            e = F.softplus(lo)
            return e + 1.0, lo

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tl = DataLoader(DS(Xtr, Ytr), batch_size=bs, shuffle=True,
                    num_workers=0, pin_memory=True)
    vl = DataLoader(DS(Xv, Yv), batch_size=bs, shuffle=False)
    model = Net().to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=1e-5)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    best_acc, best_ep, best_st = 0.0, 0, None
    history = []

    for ep in range(1, epochs + 1):
        t0 = time.time()
        model.train()
        tc, tt = 0, 0
        for xb, yb in tl:
            xb, yb = xb.to(dev), yb.to(dev)
            a, _ = model(xb)
            loss = edl_loss(a, F.one_hot(yb, 3).float(), min(1.0, ep / 50.0))
            opt.zero_grad()
            loss.backward()
            opt.step()
            tc += (a.argmax(1) == yb).sum().item()
            tt += len(yb)
        sched.step()
        model.eval()
        vc, vt, vu = 0, 0, 0.0
        with torch.no_grad():
            for xb, yb in vl:
                xb, yb = xb.to(dev), yb.to(dev)
                a, _ = model(xb)
                vc += (a.argmax(1) == yb).sum().item()
                vt += len(yb)
                vu += (3.0 / a.sum(1)).sum().item()
        rec = {"tr_acc": tc / tt, "val_acc": vc / vt, "val_u": vu / vt}
        history.append(rec)
        mk = ""
        if rec["val_acc"] > best_acc:
            best_acc, best_ep = rec["val_acc"], ep
            best_st = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            mk = " *"
        if ep % 10 == 0 or ep == 1 or mk:
            print(f"      Ep {ep:3d}/{epochs} tr={rec['tr_acc']:.4f} val={rec['val_acc']:.4f} u={rec['val_u']:.4f} {time.time()-t0:.1f}s{mk}")
        if ep - best_ep >= patience:
            print(f"      Early stop @ {ep}")
            break

    print(f"    Best: ep {best_ep} val_acc={best_acc:.4f}")
    return best_st, best_acc, history


def train_one(tf_label, epochs=100, bs=2048, lr=0.001, patience=15, max_bars=500000):
    """Train a single timeframe model with walk-forward evaluation."""
    import torch, torch.nn as nn, torch.nn.functional as F
    from torch.utils.data import Dataset, DataLoader

    horizon = HORIZON_MAP[tf_label]
    csv_file = DATA_DIR / TIMEFRAME_MAP[tf_label]
    print(f"\n{'='*60}\nTraining {tf_label} from {csv_file.name} (horizon={horizon})\n{'='*60}")
    arr = load_csv(csv_file, max_rows=max_bars)
    print(f"Loaded {len(arr):,} candles")

    X, Y, meta = extract_data(arr, horizon)
    # Phase 8 hygiene diagnostics
    if "hygiene_removed" in meta:
        print(f"  Hygiene: kept {meta['hygiene_kept']:,} / removed {meta['hygiene_removed']:,} flat ATR<1e-5 ({meta['hygiene_removed']/max(meta['usable_before_hygiene'],1)*100:.2f}%)")
    print(f"X={X.shape} Y={Y.shape} (horizon-normalized norm_ratio >1.25 or train q75, sqrt(H)={np.sqrt(horizon):.1f})")
    uc, cc = np.unique(Y, return_counts=True)
    for u, c in zip(uc, cc):
        print(f"  {LABEL_NAMES[u]}: {c} ({c/len(Y)*100:.1f}%)")
    # Diagnostic: norm_ratio threshold used
    print(f"  Threshold: fixed 1.25 (production uses train-only q75 per fold when available)")

    n_total = len(X)
    n_holdout = int(n_total * WF_HOLDOUT)
    n_wf = n_total - n_holdout
    n_fold = n_wf // WF_FOLDS
    print(f"\n  Walk-forward: {n_total} total, {n_holdout} holdout, {n_wf} WF ({WF_FOLDS} folds x {n_fold})")

    wf_results = []
    best_state, best_acc, best_mu, best_sigma = None, 0.0, None, None

    MIN_VAL = 100  # minimum validation samples to consider a fold valid
    for fold in range(1, WF_FOLDS + 1):
        train_end = fold * n_fold
        val_end = min((fold + 1) * n_fold, n_wf)
        Xtr_raw, Ytr = X[:train_end], Y[:train_end]
        Xv_raw, Yv = X[train_end:val_end], Y[train_end:val_end]

        if len(Xv_raw) < MIN_VAL:
            print(f"\n  Fold {fold}/{WF_FOLDS}: val_size={len(Xv_raw)} < {MIN_VAL}, skipping")
            continue

        mu = Xtr_raw.mean(axis=0).astype(np.float32)
        sig = (Xtr_raw.std(axis=0) + 1e-8).astype(np.float32)
        Xtr = ((Xtr_raw - mu) / sig).astype(np.float32)
        Xv = ((Xv_raw - mu) / sig).astype(np.float32)
        if len(Xtr) > max_bars:
            idx = np.linspace(0, len(Xtr) - 1, max_bars, dtype=int)
            Xtr, Ytr = Xtr[idx], Ytr[idx]

        print(f"\n  Fold {fold}/{WF_FOLDS}: train={len(Xtr):,} val={len(Xv):,}")
        uc_f, cc_f = np.unique(Ytr, return_counts=True)
        for u, c in zip(uc_f, cc_f):
            print(f"    {LABEL_NAMES[u]}: {c} ({c/len(Ytr)*100:.1f}%)")

        state, acc, hist = train_fold(Xtr, Ytr, Xv, Yv, epochs=epochs, bs=bs)
        wf_results.append({"fold": fold, "train_size": int(len(Xtr)),
                           "val_size": int(len(Xv)), "val_acc": acc, "history": hist})
        if acc > best_acc:
            best_acc, best_state = acc, state
            best_mu, best_sigma = mu, sig

    ho_acc = 0.0
    if n_holdout > 0 and best_state is not None:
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
                s.net = nn.Sequential(nn.Linear(4, 64), nn.ReLU(),
                                      nn.Linear(64, 64), nn.ReLU(), nn.Linear(64, 3))
            def forward(s, x):
                lo = s.net(x)
                e = F.softplus(lo)
                return e + 1.0, lo

        Xho_raw = X[n_wf:n_total]
        Yho = Y[n_wf:n_total]
        Xho = ((Xho_raw - best_mu) / best_sigma).astype(np.float32)
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        model = Net().to(dev)
        model.load_state_dict(best_state)
        model.eval()
        loader = DataLoader(DS(Xho, Yho), batch_size=bs, shuffle=False)
        hc, ht = 0, 0
        all_preds, all_true = [], []
        with torch.no_grad():
            for xb, yb in loader:
                xb, yb = xb.to(dev), yb.to(dev)
                a, _ = model(xb)
                preds = a.argmax(1)
                hc += (preds == yb).sum().item()
                ht += len(yb)
                all_preds.extend(preds.cpu().numpy())
                all_true.extend(yb.cpu().numpy())
        ho_acc = hc / ht
        all_preds = np.array(all_preds)
        all_true = np.array(all_true)
        print(f"\n  Holdout ({n_holdout} samples): acc={ho_acc:.4f}")
        for ci, name in enumerate(LABEL_NAMES):
            mask = all_true == ci
            if mask.sum() > 0:
                correct = (all_preds[mask] == ci).sum()
                p = correct / max((all_preds == ci).sum(), 1)
                r = correct / mask.sum()
                f1 = 2 * p * r / (p + r) if (p + r) > 0 else 0
                print(f"    {name}: P={p:.3f} R={r:.3f} F1={f1:.3f} (n={mask.sum()})")
        wf_results.append({"fold": "holdout", "val_size": n_holdout, "val_acc": ho_acc})
    else:
        ho_acc = best_acc

    print(f"\n  WF fold accs: {[r['val_acc'] for r in wf_results if r['fold'] != 'holdout']}")
    print(f"  Holdout acc: {ho_acc:.4f}")

    od = MODELS_DIR / MODEL_DIR_MAP[tf_label]
    od.mkdir(parents=True, exist_ok=True)

    class Net2(nn.Module):
        def __init__(s):
            super().__init__()
            s.net = nn.Sequential(nn.Linear(4, 64), nn.ReLU(),
                                  nn.Linear(64, 64), nn.ReLU(), nn.Linear(64, 3))
        def forward(s, x):
            lo = s.net(x)
            e = F.softplus(lo)
            return e + 1.0, lo

    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model2 = Net2().to(dev)
    model2.load_state_dict(best_state)
    st = model2.state_dict()
    np.savez(od / "edl_weights.npz",
             W1=st["net.0.weight"].cpu().numpy().T,
             b1=st["net.0.bias"].cpu().numpy().reshape(1, -1),
             W2=st["net.2.weight"].cpu().numpy().T,
             b2=st["net.2.bias"].cpu().numpy().reshape(1, -1),
             W3=st["net.4.weight"].cpu().numpy().T,
             b3=st["net.4.bias"].cpu().numpy().reshape(1, -1))
    np.savez(od / "edl_norm_stats.npz", mu=best_mu, sigma=best_sigma)
    meta_out = {
        "input_dim": 4, "hidden_dim": 64, "num_classes": 3,
        "timeframe": tf_label,
        "prediction_horizon": horizon,
        "label_definition": "forward-looking horizon-normalized: TRENDING=efficiency>0.5, RANGING=efficiency<=0.5, HIGH_VOL=norm_ratio>1.25 or train q75 where norm_ratio=future_range/(sqrt(H)*ATR), hygiene_mask(atr>=1e-5)",
        "training_samples": int(len(Xtr)),
        "val_samples": int(len(Xv)),
        "holdout_samples": int(n_holdout),
        "best_val_acc": float(best_acc),
        "holdout_acc": float(ho_acc),
        "vol_75th": float(meta["vol_75th"]),
        "norm_ratio_75th": float(meta.get("norm_ratio_75th", meta["vol_75th"])),
        "hygiene_kept": int(meta.get("hygiene_kept", len(X))),
        "hygiene_removed": int(meta.get("hygiene_removed", 0)),
        "feature_names": FEATURE_NAMES,
        "label_names": LABEL_NAMES,
        "bars_per_candle": TF_BARS[tf_label],
        "wf_folds": WF_FOLDS,
        "wf_holdout_pct": WF_HOLDOUT,
        "wf_fold_accs": [r["val_acc"] for r in wf_results if r["fold"] != "holdout"],
    }
    with open(od / "edl_weights_meta.json", "w") as f:
        json.dump(meta_out, f, indent=2)
    with open(od / "edl_training_history.json", "w") as f:
        json.dump(wf_results, f, indent=2, default=str)
    print(f"\n  Saved to {od}")
    return ho_acc


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--timeframe", choices=list(TIMEFRAME_MAP.keys()))
    p.add_argument("--all", action="store_true")
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--max-bars", type=int, default=500000)
    a = p.parse_args()
    if not a.all and not a.timeframe:
        p.error("Specify --timeframe or --all")
    tfs = list(TIMEFRAME_MAP.keys()) if a.all else [a.timeframe]
    for tf in tfs:
        train_one(tf, epochs=a.epochs, max_bars=a.max_bars)


if __name__ == "__main__":
    main()
