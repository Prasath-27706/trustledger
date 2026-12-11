"""Train and export stationary 19-D binary volatility-expansion EDL-K2 heads.

Outputs (under trustledger/models/):
  1h/                 EURUSD 1H, horizon 12, stationary 19F BarEDL (y_persist)
  4h/                 EURUSD 4H, horizon 12, stationary 19F BarEDL (y_persist)
  xauusd_1h/          XAUUSD 1H pure-1H (>= 2019-06-03 16:00), horizon 12, stationary 19F BarEDL

Protocol:
  - Strictly causal 19-D pure-OHLCV stationary features via
    `extract_stationary_features_batch` (identical code object to runtime
    `StationaryFeatureStream`, zero train/serve skew, zero trade-outcome leakage).
  - Target `y_persist` (H=12): forward directional net displacement > 1.2*ATR14
    AND path efficiency > 0.35.
  - Chronological splits:
      EURUSD 1H (>= 2012-01-01): fit < 2020-01-01 (85/15 train/val), holdout >= 2020-01-01
      EURUSD 4H (full):          fit < 2020-01-01 (85/15 train/val), holdout >= 2020-01-01
      XAUUSD 1H (>= 2019-06-03 16:00 pure 1H): fit < 2023-01-01 (85/15 train/val), holdout >= 2023-01-01
  - Validation tail selects best epoch (ROC AUC) and calibrated operating threshold;
    holdout remains untouched until final single evaluation.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import phase8_lib as L
from layer3_regime.stationary_features import (
    FEATURE_NAMES_19F,
    N_FEATURES_19F,
    extract_stationary_features_batch,
)
from scripts.phase6_label_lab import forward_stats

HORIZON = 12
NET_ATR_THR = 1.2
EFF_THR = 0.35
CLIP_Z = 6.0
TRAIN_WARMUP = 240  # Wait for full 240-bar causal z-score baseline in training


def _calibrate_threshold(y, p):
    """Pick validation threshold maximizing F1 within realistic positive-rate band [0.12, 0.26]."""
    y = np.asarray(y).astype(int)
    p = np.asarray(p, dtype=np.float64)
    best_t, best_f1 = 0.5, -1.0
    for t in np.linspace(0.15, 0.75, 121):
        pred = p >= t
        pos_rate = float(pred.mean())
        if pos_rate < 0.12 or pos_rate > 0.26:
            continue
        tp = int(((pred == 1) & (y == 1)).sum())
        fp = int(((pred == 1) & (y == 0)).sum())
        fn = int(((pred == 0) & (y == 1)).sum())
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = 2.0 * prec * rec / max(prec + rec, 1e-12)
        if f1 > best_f1:
            best_f1, best_t = f1, float(t)
    if best_f1 < 0.0:
        target_pos = float(np.clip(y.mean(), 0.15, 0.24))
        best_t = float(np.quantile(p, 1.0 - target_pos))
    acc = float(((p >= best_t) == y).mean())
    return round(best_t, 4), acc


def _metrics_at(y, p, thr):
    y = np.asarray(y).astype(int)
    pred = np.asarray(p) >= thr
    tp = int(((pred == 1) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    rec = tp / max(tp + fn, 1)
    spec = tn / max(tn + fp, 1)
    prec = tp / max(tp + fp, 1)
    return {
        "acc": round(float((pred == y).mean()), 4),
        "bal_acc": round(float(0.5 * (rec + spec)), 4),
        "precision_pos": round(float(prec), 4),
        "recall_pos": round(float(rec), 4),
        "pred_pos_rate": round(float(pred.mean()), 4),
    }


def _save(out_dir: Path, state, mu, sigma, meta: dict):
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_dir / "edl_weights.npz", **L.state_to_np(state))
    np.savez_compressed(out_dir / "edl_norm_stats.npz", mu=mu, sigma=sigma)
    (out_dir / "edl_weights_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"saved {out_dir}")


def _build_dataset(df: pd.DataFrame):
    o = df["open"].to_numpy(np.float64)
    h = df["high"].to_numpy(np.float64)
    l = df["low"].to_numpy(np.float64)
    c = df["close"].to_numpy(np.float64)
    v = df["volume"].to_numpy(np.float64) if "volume" in df.columns else np.full(len(df), 100.0)
    ts = df.iloc[:, 0].astype(str).tolist()
    ts_pd = pd.to_datetime(df.iloc[:, 0], utc=True)

    X, valid_feat, meta_feat = extract_stationary_features_batch(o, h, l, c, v, ts)
    atr14 = meta_feat["atr14"]
    fs = forward_stats(c, h, l, atr14, HORIZON)
    net_atr = np.zeros(len(df), dtype=np.float64)
    net_atr[:-HORIZON] = np.abs(c[HORIZON:] - c[:-HORIZON]) / np.maximum(atr14[:-HORIZON], 1e-6)
    y = ((net_atr > NET_ATR_THR) & (fs["eff"] > EFF_THR)).astype(np.int64)
    idx = np.arange(len(df))
    usable = (
        valid_feat
        & (idx >= TRAIN_WARMUP)
        & fs["valid"]
        & L.hygiene_mask(atr14)
        & np.all(np.isfinite(X), axis=1)
    )
    return X, y, ts_pd, usable


def _train_chronological(
    df: pd.DataFrame,
    holdout_cutoff: str,
    tf: str,
    dataset_label: str,
    out_name: str,
    seed: int = 42,
):
    X, y, ts_pd, usable = _build_dataset(df)
    cutoff_ts = pd.Timestamp(holdout_cutoff, tz="UTC")
    fit_idx = np.where(usable & (ts_pd < cutoff_ts).to_numpy())[0]
    hold_idx = np.where(usable & (ts_pd >= cutoff_ts).to_numpy())[0]
    if len(fit_idx) < 1000 or len(hold_idx) < 200:
        raise RuntimeError(
            f"{out_name}: insufficient rows fit={len(fit_idx)} hold={len(hold_idx)}"
        )

    sp = int(len(fit_idx) * 0.85)
    tr_idx = fit_idx[:sp]
    va_idx = fit_idx[sp:]

    mu = X[tr_idx].mean(axis=0)
    sigma = X[tr_idx].std(axis=0) + 1e-8
    Xn = np.clip((X - mu) / sigma, -CLIP_Z, CLIP_Z).astype(np.float32)

    state, best_auc, best_ep, hist = L.train_stationary_edl_k2(
        Xn[tr_idx], y[tr_idx], Xn[va_idx], y[va_idx],
        epochs=35, bs=1024, lr=1e-3, hidden=64, dropout=0.2, kl_weight=0.1,
        patience=12, seed=seed,
    )

    val_out = L.edl_k2_predict_np(state, mu, sigma, X[va_idx], clip_z=CLIP_Z)
    thr_op, val_acc = _calibrate_threshold(y[va_idx], val_out["p_pos"])

    hold_out = L.edl_k2_predict_np(state, mu, sigma, X[hold_idx], clip_z=CLIP_Z)
    hold_metrics = L.binary_metrics(y[hold_idx], hold_out["p_pos"])
    hold_at_op = _metrics_at(y[hold_idx], hold_out["p_pos"], thr_op)
    hold_pred_op = hold_out["p_pos"] >= thr_op
    u_err = L.u_error_auc(hold_out["u"], hold_pred_op == (y[hold_idx] == 1))

    meta = {
        "num_classes": 2,
        "input_dim": N_FEATURES_19F,
        "feature_names": list(FEATURE_NAMES_19F),
        "architecture": "19->64(LN+SiLU)->64(LN+SiLU)->2",
        "clip_z": CLIP_Z,
        "label_names": ["NO_EXPANSION", "VOL_EXPANSION"],
        "label_definition": (
            f"persistent expansion H={HORIZON}: |close[t+H]-close[t]|/ATR14 > {NET_ATR_THR} "
            f"& efficiency > {EFF_THR}"
        ),
        "timeframe": tf,
        "dataset": dataset_label,
        "prediction_horizon": HORIZON,
        "samples_total": int(len(fit_idx) + len(hold_idx)),
        "train_samples": int(len(tr_idx)),
        "val_samples": int(len(va_idx)),
        "holdout_samples": int(len(hold_idx)),
        "holdout_cutoff": holdout_cutoff,
        "operating_threshold": float(thr_op),
        "threshold_selection": "validation F1 subject to pred_pos_rate in [0.12, 0.26]",
        "validation_best_acc": round(float(val_acc), 4),
        "validation_mean_u": round(float(np.mean(val_out["u"])), 4),
        "validation_protocol": f"chronological <{holdout_cutoff} (85/15 train/val), >={holdout_cutoff} untouched holdout",
        "best_val_auc": round(float(best_auc), 4),
        "best_epoch": int(best_ep),
        "holdout_acc": round(float(hold_at_op["acc"]), 4),
        "holdout_bal_acc": round(float(hold_at_op["bal_acc"]), 4),
        "holdout_roc_auc": round(float(hold_metrics["roc_auc"]), 4),
        "holdout_recall_pos": round(float(hold_at_op["recall_pos"]), 4),
        "holdout_precision_pos": round(float(hold_at_op["precision_pos"]), 4),
        "holdout_pred_pos_rate": round(float(hold_at_op["pred_pos_rate"]), 4),
        "holdout_pos_rate": round(float(hold_metrics["pos_rate"]), 4),
        "holdout_mean_u": round(float(np.mean(hold_out["u"])), 4),
        "holdout_u_err_auc": u_err,
        "history": hist,
    }
    _save(ROOT / "models" / out_name, state, mu, sigma, meta)
    return meta


def train_eurusd(tf: str):
    csv_name = f"EURUSD_{tf.upper()}.csv"
    df = pd.read_csv(ROOT / "data" / "multi_tf" / csv_name)
    ts_col = df.columns[0]
    if tf.upper() == "1H":
        df = df[df[ts_col] >= "2012-01-01"].reset_index(drop=True)
        label = "EURUSD 1H multi-tf corpus (2012-2025)"
    else:
        label = f"EURUSD {tf.upper()} multi-tf corpus"
    return _train_chronological(df, "2020-01-01", tf.upper(), label, tf.lower(), seed=42)


def train_xauusd():
    from research_suite.gold_snap_benchmark import _resolve_data_path

    df = pd.read_csv(_resolve_data_path())
    # Drop early legacy daily bars (0..1959); pure 1H begins 2019-06-03 16:00:00
    df = df[df["timestamp"] >= "2019-06-03 16:00:00"].reset_index(drop=True)
    return _train_chronological(
        df, "2023-01-01", "1H", "XAUUSD_1h.csv pure-1H (>=2019-06-03 16:00)", "xauusd_1h", seed=42
    )


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "eurusd"):
        m1 = train_eurusd("1H")
        print("1H summary:", {k: v for k, v in m1.items() if k not in ("history", "feature_names")})
        m4 = train_eurusd("4H")
        print("4H summary:", {k: v for k, v in m4.items() if k not in ("history", "feature_names")})
    if which in ("all", "xauusd"):
        mx = train_xauusd()
        print("XAUUSD summary:", {k: v for k, v in mx.items() if k not in ("history", "feature_names")})
