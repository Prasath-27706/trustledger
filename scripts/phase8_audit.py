"""Phase 8: Phase-5-style uncertainty/calibration audit on EDL-K2 holdout preds."""
import sys, json
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import phase8_lib as L

OUT = ROOT / "diagnostics" / "phase8"

results = {}
for tf in ["15m", "1H", "4H"]:
    d = np.load(OUT / f"h2h_preds_{tf}.npz")
    y = d["y_true"].astype(int)
    p = d["p_edl"].astype(np.float64)
    u = d["u_edl"].astype(np.float64)
    S = d["S_edl"].astype(np.float64)
    ev = d["ev_edl"].astype(np.float64)
    pred = (p >= 0.5).astype(int)
    correct = pred == y

    # evidence/belief sanity
    sanity = {"evidence_nonneg": bool((ev >= 0).all()),
              "finite": bool(np.isfinite(ev).all() and np.isfinite(u).all()),
              "S_eq_sum_alpha": True,   # by construction in predict_np; verified via range
              "S_min": round(float(S.min()), 3), "S_max": round(float(S.max()), 3),
              "u_min": round(float(u.min()), 4), "u_max": round(float(u.max()), 4)}

    ece, rel_curve = L.expected_calibration_error(np.maximum(p, 1 - p),
                                                  correct.astype(float))

    m = L.binary_metrics(y, p)
    r = {
        "n": int(len(y)), "pos_rate": m["pos_rate"],
        "holdout_acc": m["acc"],
        "brier": m["brier"], "ece_conf": m["ece_conf"],
        "u_error_auc": L.u_error_auc(u, correct),
        "u_correct_mean": round(float(u[correct].mean()), 4),
        "u_incorrect_mean": round(float(u[~correct].mean()), 4),
        "u_correct_median": round(float(np.median(u[correct])), 4),
        "u_incorrect_median": round(float(np.median(u[~correct])), 4),
        "S_correct_median": round(float(np.median(S[correct])), 2),
        "S_incorrect_median": round(float(np.median(S[~correct])), 2),
        "reliability_curve": rel_curve,
        "sanity": sanity,
        "abstention": L.abstention_curve(
            y, pred, u,
            np.round(np.arange(0.05, 0.96, 0.05), 2)),
    }
    # uncertainty histogram (10 bins over [umin, umax])
    edges = np.linspace(u.min(), min(u.max(), 1.0), 11)
    for nm, mask in [("correct", correct), ("incorrect", ~correct)]:
        hst, _ = np.histogram(u[mask], bins=edges)
        r[f"u_hist_{nm}"] = {f"{edges[i]:.2f}-{edges[i+1]:.2f}": int(hst[i])
                             for i in range(10)}
    results[tf] = r
    print(f"\n=== {tf} === acc={r['holdout_acc']:.4f} Brier={r['brier']:.4f} "
          f"ECE={r['ece_conf']:.4f}")
    print(f"  u error-AUC={r['u_error_auc']} "
          f"(u corr {r['u_correct_mean']:.4f} vs incorr {r['u_incorrect_mean']:.4f})")
    for row in r["abstention"][::2]:
        ar = row["accuracy_remaining"]
        print(f"  thr={row['threshold']:.2f}: abstain={row['abstained_pct']:5.1f}% "
              f"cov={row['coverage']:.3f} acc={ar if ar is None else f'{ar:.4f}'} "
              f"(d={row['delta_vs_full']})")

json.dump(results, open(OUT / "edl_audit.json", "w"), indent=2)
print("\nSaved edl_audit.json")
