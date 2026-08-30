"""Phase 5B+5C: does EDL uncertainty distinguish errors? Calibration + abstention sim."""
import json, numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIAG = ROOT / "diagnostics"
TFS = ["1m", "5m", "15m", "1H", "4H", "1D"]
LABEL_NAMES = {0: "TRENDING", 1: "RANGING", 2: "HIGH_VOL"}
THRESHOLDS = [0.2, 0.3, 0.4, 0.5]
N_BINS = 15

def ece(conf, correct, n_bins=N_BINS):
    bins = np.linspace(0, 1, n_bins + 1)
    idx = np.digitize(conf, bins) - 1
    e = 0.0
    curve = []
    for b in range(n_bins):
        m = idx == b
        if m.sum() == 0:
            continue
        c, a = conf[m].mean(), correct[m].mean()
        curve.append({"bin": [float(bins[b]), float(bins[b+1])], "n": int(m.sum()),
                      "mean_conf": float(c), "acc": float(a)})
        e += m.sum() / len(conf) * abs(c - a)
    return float(e), curve


def per_class_prf(y_true, y_pred):
    out = {}
    for c, name in LABEL_NAMES.items():
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        p = tp / max(tp + fp, 1)
        r = tp / max(tp + fn, 1)
        f1 = 2 * p * r / (p + r) if p + r > 0 else 0.0
        out[name] = {"precision": round(p, 4), "recall": round(r, 4),
                     "f1": round(f1, 4), "support": int((y_true == c).sum())}
    return out


results = {}
for tf in TFS:
    d = np.load(DIAG / f"phase5_holdout_{tf}.npz")
    y, yp = d["y_true"], d["y_pred"]
    u, S, bel = d["u"].astype(np.float64), d["S"].astype(np.float64), d["belief_pred"].astype(np.float64)
    correct = (yp == y)

    # one-hot Brier (multiclass): mean over classes of (p_k - y_k)^2 summed
    n = len(y)
    P = np.zeros((n, 3))
    P[np.arange(n), yp] = bel
    Yoh = np.zeros((n, 3))
    Yoh[np.arange(n), y] = 1.0
    brier = float(((P - Yoh) ** 2).sum(axis=1).mean())

    conf = bel
    ece_val, rel_curve = ece(conf, correct.astype(float))

    r = {
        "n": int(n),
        "accuracy": round(float(correct.mean()), 4),
        "brier_score": round(brier, 4),
        "ece_15bin": round(ece_val, 4),
        "unc_correct_mean": round(float(u[correct].mean()), 4),
        "unc_incorrect_mean": round(float(u[~correct].mean()), 4),
        "unc_correct_median": round(float(np.median(u[correct])), 4),
        "unc_incorrect_median": round(float(np.median(u[~correct])), 4),
        "unc_correct_std": round(float(u[correct].std()), 4),
        "unc_incorrect_std": round(float(u[~correct].std()), 4),
        "S_correct_median": round(float(np.median(S[correct])), 2),
        "S_incorrect_median": round(float(np.median(S[~correct])), 2),
        "conf_correct_median": round(float(np.median(conf[correct])), 4),
        "conf_incorrect_median": round(float(np.median(conf[~correct])), 4),
        "auc_u_separates_errors": None,
        "reliability_curve": rel_curve,
        "unc_histogram_correct": {},
        "unc_histogram_incorrect": {},
        "abstention": [],
        "per_class_full": per_class_prf(y, yp),
    }

    # rank-statistic AUC: does LOW uncertainty rank correct predictions higher?
    order = np.argsort(u)
    ranks = np.empty(n); ranks[order] = np.arange(n)
    n1, n0 = correct.sum(), (~correct).sum()
    if n1 > 0 and n0 > 0:
        auc = (ranks[correct].sum() - n1 * (n1 - 1) / 2) / (n1 * n0)
        r["auc_u_separates_errors"] = round(float(auc), 4)  # >0.5 => low-u more often correct

    # histograms of uncertainty (10 equal-width bins over observed range)
    edges = np.linspace(0, 1, 11)
    for name, mask in [("correct", correct), ("incorrect", ~correct)]:
        h, _ = np.histogram(np.clip(u[mask], 0, 1), bins=edges)
        r[f"unc_histogram_{name}"] = {f"{edges[i]:.1f}-{edges[i+1]:.1f}": int(h[i]) for i in range(10)}

    # abstention simulation: refuse when u > threshold
    base_counts = {LABEL_NAMES[c]: int((y == c).sum()) for c in range(3)}
    for thr in THRESHOLDS:
        keep = u <= thr
        cov = keep.mean()
        if keep.sum() == 0:
            row = {"threshold": thr, "abstained_pct": 100.0, "coverage": 0.0,
                   "accuracy_remaining": None}
        else:
            acc_r = correct[keep].mean()
            row = {"threshold": thr,
                   "abstained_pct": round(float((~keep).mean() * 100), 2),
                   "coverage": round(float(cov), 4),
                   "accuracy_remaining": round(float(acc_r), 4)}
            pc = per_class_prf(y[keep], yp[keep])
            row["per_class"] = pc
        results.setdefault("t", {})
        r["abstention"].append(row)

    results[tf] = r
    print(f"\n=== {tf} === n={n:,} acc={r['accuracy']:.4f} "
          f"Brier={r['brier_score']:.4f} ECE={r['ece_15bin']:.4f}")
    print(f"  u correct   : mean={r['unc_correct_mean']:.4f} med={r['unc_correct_median']:.4f}")
    print(f"  u incorrect : mean={r['unc_incorrect_mean']:.4f} med={r['unc_incorrect_median']:.4f}")
    print(f"  AUC(low-u => correct)={r['auc_u_separates_errors']}")
    for row in r["abstention"]:
        ar = row.get("accuracy_remaining")
        print(f"  thr={row['threshold']:.1f}: abstain={row['abstained_pct']:5.1f}% "
              f"coverage={row['coverage']:.3f} acc_remaining={ar if ar is None else f'{ar:.4f}'}")

with open(DIAG / "phase5bc_uncertainty.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved diagnostics/phase5bc_uncertainty.json")
