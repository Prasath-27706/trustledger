"""Phase 6 label-design laboratory (EXPERIMENTAL - not production code).

Vectorised forward-looking market-state quantities and candidate labelling
functions. All labels at bar i use ONLY bars i+1..i+H plus conditioning
variables known at time i (ATR_i as a volatility yardstick).
"""
import sys
import numpy as np
import pandas as pd
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from layer3_regime.multi_tf_features import extract_features


def forward_stats(c, h, l, atr, H):
    """All forward-looking quantities for windows i+1..i+H, vectorised.

    Returns dict of full-length arrays; entries valid for i < n-H.
      eff       directional efficiency |c[i+H]-c[i+1]| / path length
      net_ret   signed c[i+H]-c[i+1]
      abs_ret   |net_ret|
      norm_ratio  future_range / (sqrt(H) * ATR_i)   <- horizon-normalised
      raw_ratio   future_range / ATR_i               <- production definition
      dir_cons  fraction of steps in window moving in the net direction
      mfe       max favourable excursion from entry c[i+1] (net-direction)
      mae       max adverse excursion from entry c[i+1]
    """
    n = len(c)
    idx0 = np.arange(n)
    idx1 = np.minimum(idx0 + 1, n - 1)
    idxH = np.minimum(idx0 + H, n - 1)
    valid = idx0 < n - H

    diff_abs = np.abs(np.diff(c, prepend=c[0]))
    cs = np.concatenate([[0.0], np.cumsum(diff_abs)])
    path_len = cs[np.minimum(idx0 + H + 1, n)] - cs[idx1]

    net_ret = c[idxH] - c[idx1]
    abs_ret = np.abs(net_ret)
    eff = np.where(path_len > 0, abs_ret / np.maximum(path_len, 1e-12), 0.0)

    fut_hi = pd.Series(h).rolling(H).max().to_numpy()[idxH]
    fut_lo = pd.Series(l).rolling(H).min().to_numpy()[idxH]
    fut_range = np.maximum(fut_hi - fut_lo, 0.0)
    atr_safe = np.where(atr > 0, atr, np.nan)
    norm_ratio = fut_range / (np.sqrt(H) * atr_safe)
    raw_ratio = fut_range / atr_safe

    # directional consistency: fraction of window steps moving in the SAME
    # direction (one-sidedness). Uses rolling counts of up/down steps.
    step_up = (np.diff(c, prepend=c[0]) > 0).astype(float)
    step_dn = (np.diff(c, prepend=c[0]) < 0).astype(float)
    cs_up = np.concatenate([[0.0], np.cumsum(step_up)])
    cs_dn = np.concatenate([[0.0], np.cumsum(step_dn)])
    hi_idx = np.minimum(idx0 + H + 1, n)
    lo_idx = idx1
    up_cnt = cs_up[hi_idx] - cs_up[lo_idx]
    dn_cnt = cs_dn[hi_idx] - cs_dn[lo_idx]
    dir_cons = np.maximum(up_cnt, dn_cnt) / H
    dir_cons[~valid] = 0.0

    sign_net = np.sign(net_ret)
    up = sign_net >= 0
    mfe = np.where(up, fut_hi - c[idx1], c[idx1] - fut_lo) * (sign_net != 0)
    mae = np.where(up, c[idx1] - fut_lo, fut_hi - c[idx1]) * (sign_net != 0)

    return {"eff": eff, "net_ret": net_ret, "abs_ret": abs_ret,
            "norm_ratio": norm_ratio, "raw_ratio": raw_ratio,
            "dir_cons": dir_cons, "mfe": mfe, "mae": mae, "valid": valid}


def assign_3class(fs, trending_thr, hv_rule):
    """Priority HV > TRENDING > RANGING (same structure as production).

    hv_rule: ('fixed', thr)          -> raw_ratio > thr      (production form)
             ('norm', thr)           -> norm_ratio > thr
             ('quantile', q_fn)      -> norm_ratio > per-row threshold array
    Returns int labels (-1 where invalid), plus boolean cond arrays.
    """
    if hv_rule[0] == 'fixed':
        hv = fs["raw_ratio"] > hv_rule[1]
    elif hv_rule[0] == 'norm':
        hv = fs["norm_ratio"] > hv_rule[1]
    else:
        hv = fs["norm_ratio"] > hv_rule[1]
    trend = fs["eff"] > trending_thr
    rng = (~trend) & (~hv)
    lab = np.full(len(fs["eff"]), -1, dtype=np.int64)
    v = fs["valid"]
    lab[v & hv] = 2
    lab[v & ~hv & trend] = 0
    lab[v & rng] = 1
    return lab, trend, rng, hv


def class_dist(labels):
    v = labels >= 0
    n = int(v.sum())
    out = {"n": n}
    for k, name in [(0, "TRENDING"), (1, "RANGING"), (2, "HIGH_VOL")]:
        cnt = int((labels == k).sum())
        out[name] = cnt
        out[f"{name}_pct"] = round(cnt / n * 100, 2) if n else 0.0
    counts = [out["TRENDING"], out["RANGING"], out["HIGH_VOL"]]
    out["majority_baseline"] = round(max(counts) / n, 4) if n else None
    return out


def load_tf(tf):
    CSV = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
           "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
    MAXB = {"1m": 200000, "5m": 200000, "15m": 200000, "1H": None, "4H": None, "1D": None}
    df = pd.read_csv(ROOT / "data" / "multi_tf" / CSV[tf], nrows=MAXB[tf])
    arr = df[["open", "high", "low", "close"]].to_numpy(np.float64)
    X_full, meta = extract_features(arr[:, 3], arr[:, 1], arr[:, 2])
    return arr[:, 3], arr[:, 1], arr[:, 2], meta["atr_raw"], meta["start_valid"], X_full


def usable_slice(start_valid, H, n):
    sv = start_valid
    return slice(sv, min(sv + (n - H - sv), n - H))


def wf_bounds(n_total, holdout=0.10, folds=5):
    nh = int(n_total * holdout)
    nwf = n_total - nh
    return nwf, nh, nwf // folds
