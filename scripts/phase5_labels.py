"""Steps 1-3: label distributions, priority audit, horizon sensitivity."""
import sys, json, numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import pandas as pd
from layer3_regime.multi_tf_features import extract_features

DIAG = ROOT / "diagnostics"
DATA_DIR = ROOT / "data" / "multi_tf"
TFS = ["1m", "5m", "15m", "1H", "4H", "1D"]
CSV = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
       "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
PROD_HORIZON = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
CAND_HORIZONS = {"1m": [5, 10, 15, 30], "5m": [5, 10, 20], "15m": [5, 10, 20],
                 "1H": [5, 10, 20], "4H": [5, 10], "1D": [3, 5, 10]}
MAX_BARS = {"1m": 200000, "5m": 200000, "15m": 200000, "1H": None, "4H": None, "1D": None}
WF_FOLDS, WF_HOLDOUT = 5, 0.10
LN = {0: "TRENDING", 1: "RANGING", 2: "HIGH_VOL"}


def load(tf):
    df = pd.read_csv(DATA_DIR / CSV[tf], nrows=MAX_BARS[tf])
    return df


def forward_labels_vec(c, h, l, atr, H):
    """Vectorised forward-looking labels identical to generate_forward_labels."""
    n = len(c)
    diff = np.abs(np.diff(c, prepend=c[0]))           # |close_t - close_{t-1}|
    cs_diff = np.concatenate([[0.0], np.cumsum(diff)])
    # path length over closes[i+1 .. i+H+1] -> diffs indices i+2..i+H+1 => cumsum window
    idx0 = np.arange(n)
    idxH = np.minimum(idx0 + H, n - 1)
    idx1 = np.minimum(idx0 + 1, n - 1)
    pl = cs_diff[idxH + 1] - cs_diff[idx1]
    net = np.abs(c[idxH] - c[idx1])
    eff = np.where(pl > 0, net / np.maximum(pl, 1e-12), 0.0)
    s = pd.Series(h).rolling(H).max().to_numpy()
    t = pd.Series(l).rolling(H).min().to_numpy()
    fut_hi = s[idxH]
    fut_lo = t[idxH]
    rng_ = fut_hi - fut_lo
    rr = np.where(atr > 0, rng_ / atr, 0.0)
    labels = np.full(n, -1, dtype=np.int64)
    valid = np.arange(n) < n - H
    lab = np.where(rr > 2.0, 2, np.where(eff > 0.5, 0, 1))
    labels[valid] = lab[valid]
    return labels, eff, net, rng_, rr


def dist(Y):
    uc, cc = np.unique(Y, return_counts=True)
    d = {LN[int(u)]: int(c) for u, c in zip(uc, cc)}
    d_pct = {k: round(v / len(Y) * 100, 2) for k, v in d.items()}
    maj = max(d.values()) / len(Y)
    return d, d_pct, round(float(maj), 4)


out = {"step1_folds": {}, "step2_priority": {}, "step3_horizons": {}}

for tf in TFS:
    df = load(tf)
    c = df["close"].to_numpy(np.float64)
    h = df["high"].to_numpy(np.float64)
    l = df["low"].to_numpy(np.float64)
    X_full, meta = extract_features(c, h, l)
    atr_raw = meta["atr_raw"]
    start_valid = meta["start_valid"]

    # ---------- STEP 1: production-horizon fold distributions ----------
    H = PROD_HORIZON[tf]
    Y_full, _, _, _, _ = forward_labels_vec(c, h, l, atr_raw, H)
    sv = start_valid
    usable = len(c) - sv - H
    Y = Y_full[sv:sv + usable]
    n_total = len(Y)
    n_holdout = int(n_total * WF_HOLDOUT)
    n_wf = n_total - n_holdout
    n_fold = n_wf // WF_FOLDS

    folds_info = []
    MIN_VAL = 100
    for fold in range(1, WF_FOLDS + 1):
        train_end = fold * n_fold
        val_end = min((fold + 1) * n_fold, n_wf)
        Ytr, Yv = Y[:train_end], Y[train_end:val_end]
        entry = {}
        if len(Yv) >= MIN_VAL:
            dtr, ptr, mtr = dist(Ytr)
            dv, pv, mv = dist(Yv)
            entry = {"fold": fold, "train_n": len(Ytr), "train_dist": dtr,
                     "train_pct": ptr, "train_majority_baseline": mtr,
                     "val_n": len(Yv), "val_dist": dv, "val_pct": pv,
                     "val_majority_baseline": mv}
        else:
            entry = {"fold": fold, "skipped": True, "val_n": len(Yv)}
        folds_info.append(entry)
    dh, ph, mh = dist(Y[n_wf:])
    out["step1_folds"][tf] = {
        "horizon": H, "total_usable": n_total,
        "overall_dist": dh, "overall_pct": ph,
        "majority_baseline_overall": mh,
        "holdout_dist": dh, "holdout_pct": ph,
        "holdout_majority_baseline": mh, "folds": folds_info}

    # ---------- STEP 2: priority audit ----------
    # raw conditions BEFORE priority resolution
    eff_all, net_all, rng_all, rr_all = [], [], [], []
    for Hc in [H]:
        pass
    Yf, eff, net, frange, rr = forward_labels_vec(c, h, l, atr_raw, H)
    valid_idx = np.arange(len(c)) < len(c) - H
    vi = np.arange(sv, sv + usable)          # global bar indices used by training rows
    e, r_, rv_ = eff[vi], rr[vi], net[vi]
    cond_hv = r_ > 2.0
    cond_tr = (e > 0.5) & (~cond_hv)
    cond_ra = (e <= 0.3) & (~cond_hv)
    tiny = rv_ <= 1e-9
    pre = {
        "n_rows": int(usable),
        "raw_HIGH_VOL_range_gt_2atr": int(cond_hv.sum()),
        "raw_TRENDING_eff_gt_05_any": int((e > 0.5).sum()),
        "raw_RANGING_eff_le_03_any": int((e <= 0.3).sum()),
        "tiny_return_samples": int(tiny.sum()),
        "eff_gt_05_and_not_hv": int(cond_tr.sum()),
        "eff_le_03_and_not_hv": int(cond_ra.sum()),
        "eff_between_03_and_05_and_not_hv": int(((e > 0.3) & (e <= 0.5) & (~cond_hv)).sum()),
        "hv_consumed_from_eff_gt_05": int((cond_hv & (e > 0.5)).sum()),
        "hv_consumed_from_eff_le_03": int((cond_hv & (e <= 0.3)).sum()),
        "final_TRENDING": int((Y == 0).sum()),
        "final_RANGING": int((Y == 1).sum()),
        "final_HIGH_VOL": int((Y == 2).sum()),
        "efficiency_percentiles": {p: round(float(np.percentile(e, p)), 4)
                                   for p in [25, 50, 75, 90, 95]},
        "range_ratio_percentiles": {p: round(float(np.percentile(r_, p)), 3)
                                    for p in [50, 75, 90, 95]},
    }
    out["step2_priority"][tf] = pre

    # ---------- STEP 3: horizon sensitivity ----------
    hz_out = []
    for Hc in CAND_HORIZONS[tf]:
        Yh, effh, neth, rh, rrh = forward_labels_vec(c, h, l, atr_raw, Hc)
        us_h = len(c) - sv - Hc
        Yhh = Yh[sv:sv + us_h]
        dh2, ph2, mh2 = dist(Yhh)
        nc = len(c)
        idx0h = np.arange(nc)
        netret = np.abs(c[np.minimum(idx0h + Hc, nc - 1)] - c[np.minimum(idx0h + 1, nc - 1)])[vi]
        futa = np.abs(c[np.minimum(idx0h + Hc, nc - 1)] - c[idx0h])[sv:sv + us_h]
        hz_out.append({
            "horizon": Hc,
            "dist": dh2, "pct": ph2, "majority_baseline": mh2,
            "mean_abs_net_return_pips_x1e4": round(float(netret.mean() * 1e4), 2),
            "mean_future_range_pips_x1e4": round(float(rh[vi].mean() * 1e4), 2),
            "median_efficiency": round(float(np.median(effh[vi])), 4),
            "eff_gt_05_pct": round(float((effh[vi] > 0.5).mean() * 100), 2),
        })
    out["step3_horizons"][tf] = hz_out
    print(f"{tf}: prod H={H} overall={ph} majority={mh}")

with open(DIAG / "phase5_labels.json", "w") as f:
    json.dump(out, f, indent=2)

print("\n--- STEP 2 summary ---")
for tf in TFS:
    s = out["step2_priority"][tf]
    print(f"{tf}: final T/R/HV = {s['final_TRENDING']}/{s['final_RANGING']}/{s['final_HIGH_VOL']} "
          f"| HV consumed from eff>0.5: {s['hv_consumed_from_eff_gt_05']} "
          f"({round(s['hv_consumed_from_eff_gt_05']/usable*100,1)}% of rows) "
          f"| eff pctiles 50/90/95: {s['efficiency_percentiles'][50]}/"
          f"{s['efficiency_percentiles'][90]}/{s['efficiency_percentiles'][95]}")

print("\n--- STEP 3 summary ---")
for tf in TFS:
    for row in out["step3_horizons"][tf]:
        print(f"{tf} H={row['horizon']:>2}: T={row['pct'].get('TRENDING',0):5.1f}% "
              f"R={row['pct'].get('RANGING',0):5.1f}% HV={row['pct'].get('HIGH_VOL',0):5.1f}% "
              f"maj={row['majority_baseline']:.3f} "
              f"medEff={row['median_efficiency']:.3f}")
