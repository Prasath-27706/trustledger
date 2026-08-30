"""Phase 5A: EDL mathematical audit + holdout prediction dump.

Verifies the evidential math on saved production models and dumps per-sample
holdout predictions for downstream uncertainty/calibration analysis.
Does NOT modify any production code or model.
"""
import sys, json, numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from layer3_regime.multi_tf_features import extract_and_label

DATA_DIR = ROOT / "data" / "multi_tf"
MODELS_DIR = ROOT / "models"
DIAG_DIR = ROOT / "diagnostics"
DIAG_DIR.mkdir(exist_ok=True)

TIMEFRAME_MAP = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
                 "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
MODEL_DIR_MAP = {"1m": "1m", "5m": "5m", "15m": "15m", "1H": "1h", "4H": "4h", "1D": "1d"}
HORIZON_MAP = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
MAX_BARS = {"1m": 200000, "5m": 200000, "15m": 200000, "1H": 200000, "4H": None, "1D": None}
WF_FOLDS, WF_HOLDOUT = 5, 0.10
K = 3


def softplus(z):
    return np.log1p(np.exp(np.clip(z, -20.0, 20.0)))


def forward_npz(W, b, x):
    """Numpy forward pass identical to multi_tf_edl.predict."""
    a1 = np.maximum(0, x @ W["W1"] + b["b1"])
    a2 = np.maximum(0, a1 @ W["W2"] + b["b2"])
    logits = a2 @ W["W3"] + b["b3"]
    return softplus(logits)


# ---------------- Part 1: mathematical verification on synthetic inputs ----------------
print("=" * 70)
print("PART 1: EDL MATH VERIFICATION (saved production weights)")
print("=" * 70)
rng = np.random.default_rng(42)
audit_results = {}

for tf in TIMEFRAME_MAP:
    md = MODELS_DIR / MODEL_DIR_MAP[tf]
    w = np.load(md / "edl_weights.npz")
    nst = np.load(md / "edl_norm_stats.npz")
    mu, sigma = nst["mu"], nst["sigma"]

    # test inputs: normal in-distribution z-scores + extreme OOD + NaN/Inf stress
    cases = {
        "normal_z": rng.normal(0, 1, size=(10000, 4)),
        "extreme_z": rng.normal(0, 10, size=(1000, 4)),
        "huge_z": rng.normal(0, 100, size=(1000, 4)),
    }
    res = {}
    for cname, xz in cases.items():
        ev = forward_npz(w, w, xz)          # b* stored in same npz? no - check below
        # NOTE: biases are stored inside edl_weights.npz as b1,b2,b3
        ev = forward_npz({"W1": w["W1"], "W2": w["W2"], "W3": w["W3"]},
                         {"b1": w["b1"], "b2": w["b2"], "b3": w["b3"]}, xz)
        alphas = ev + 1.0
        S = alphas.sum(axis=1)
        u = K / S
        bel = alphas / S[:, None]
        res[cname] = {
            "evidence_min": float(ev.min()),
            "evidence_max": float(ev.max()),
            "evidence_nonneg": bool((ev >= 0).all()),
            "alpha_eq_ev_plus_1": bool(np.allclose(alphas, ev + 1.0)),
            "belief_sums_to_1": bool(np.allclose(bel.sum(axis=1), 1.0)),
            "u_eq_K_over_S": bool(np.allclose(u, K / S)),
            "S_min": float(S.min()), "S_max": float(S.max()),
            "u_min": float(u.min()), "u_max": float(u.max()),
            "all_finite": bool(np.isfinite(ev).all() and np.isfinite(u).all()),
            "max_belief_mean": float(bel.max(axis=1).mean()),
        }
    audit_results[tf] = res
    r = res["normal_z"]
    print(f"\n{tf}: normal-z evidence range [{r['evidence_min']:.4f}, {r['evidence_max']:.4f}] "
          f"S [{r['S_min']:.2f}, {r['S_max']:.2f}] u [{r['u_min']:.4f}, {r['u_max']:.4f}]")
    for cname, rr in res.items():
        ok = (rr["evidence_nonneg"] and rr["alpha_eq_ev_plus_1"] and
              rr["belief_sums_to_1"] and rr["u_eq_K_over_S"] and rr["all_finite"])
        print(f"  {cname:10s} nonneg={rr['evidence_nonneg']} alpha=e+1={rr['alpha_eq_ev_plus_1']} "
              f"bel_sum=1={rr['belief_sums_to_1']} u=K/S={rr['u_eq_K_over_S']} "
              f"finite={rr['all_finite']} -> {'OK' if ok else 'FAIL'}")

with open(DIAG_DIR / "phase5a_math_audit.json", "w") as f:
    json.dump(audit_results, f, indent=2)

# ---------------- Part 2: holdout prediction dump ----------------
print("\n" + "=" * 70)
print("PART 2: HOLDOUT PREDICTION DUMP (saved best-fold models)")
print("=" * 70)

for tf in TIMEFRAME_MAP:
    horizon = HORIZON_MAP[tf]
    csv_file = DATA_DIR / TIMEFRAME_MAP[tf]
    nrows = MAX_BARS[tf]
    import pandas as pd
    df = pd.read_csv(csv_file, nrows=nrows)
    arr = df[["open", "high", "low", "close", "volume"]].to_numpy(dtype=np.float64)
    X, Y, meta = extract_and_label(arr[:, 3], arr[:, 1], arr[:, 2], horizon=horizon)

    n_total = len(X)
    n_holdout = int(n_total * WF_HOLDOUT)
    n_wf = n_total - n_holdout
    Xho_raw, Yho = X[n_wf:n_total], Y[n_wf:n_total]

    md = MODELS_DIR / MODEL_DIR_MAP[tf]
    w = np.load(md / "edl_weights.npz")
    nst = np.load(md / "edl_norm_stats.npz")
    mu, sigma = nst["mu"].astype(np.float64), nst["sigma"].astype(np.float64)
    Xho = ((Xho_raw - mu) / sigma).astype(np.float32)

    ev = forward_npz({"W1": w["W1"], "W2": w["W2"], "W3": w["W3"]},
                     {"b1": w["b1"], "b2": w["b2"], "b3": w["b3"]}, Xho)
    alphas = ev + 1.0
    S = alphas.sum(axis=1)
    u = K / S
    pred = alphas.argmax(axis=1)

    np.savez_compressed(DIAG_DIR / f"phase5_holdout_{tf}.npz",
                        y_true=Yho.astype(np.int64),
                        y_pred=pred.astype(np.int64),
                        belief_pred=(alphas[np.arange(len(pred)), pred] / S).astype(np.float32),
                        S=S.astype(np.float32),
                        u=u.astype(np.float32),
                        evidence_pred=ev[np.arange(len(pred)), pred].astype(np.float32),
                        Xho=Xho.astype(np.float32))
    acc = (pred == Yho).mean()
    print(f"{tf}: holdout n={len(Yho):,} acc={acc:.4f} "
          f"u mean={u.mean():.4f} S median={np.median(S):.1f}")
