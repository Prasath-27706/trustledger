"""Phase 8 requirement 7: H in {5,10,20} sensitivity ANALYSIS ONLY (EDL-K2).
No production horizon change is implied by this table."""
import sys, json
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import phase8_lib as L
from phase6_label_lab import load_tf, forward_stats, usable_slice, wf_bounds

OUT = ROOT / "diagnostics" / "phase8"
res = {}
for tf in ["15m", "1H", "4H"]:
    c, h, l, atr, sv, X = load_tf(tf)
    n = len(c)
    res[tf] = {}
    for H in [5, 10, 20]:
        fs = forward_stats(c, h, l, atr, H)
        sl = usable_slice(sv, H, n)
        ok = L.hygiene_mask(atr[sl]) & np.isfinite(fs["norm_ratio"][sl])
        Xs = X[:sl.stop - sl.start][ok]
        nr = fs["norm_ratio"][sl][ok]
        n_total = len(Xs)
        n_wf, n_hold, _ = wf_bounds(n_total)
        thr = L.q75_threshold(nr[:n_wf])
        ywf = L.vol_target(nr[:n_wf], thr)
        yho = L.vol_target(nr[n_wf:], thr)
        mu, sg = Xs[:n_wf].mean(0), Xs[:n_wf].std(0) + 1e-8
        state, _, _, _ = L.train_edl_k2(
            ((Xs[:n_wf] - mu) / sg).astype(np.float32), ywf,
            ((Xs[n_wf:] - mu) / sg).astype(np.float32), yho, epochs=40)
        out = L.edl_k2_predict_np(state, mu, sg, Xs[n_wf:])
        m = L.binary_metrics(yho, out["p_pos"])
        res[tf][str(H)] = {"thr": round(thr, 4), "pos_rate": m["pos_rate"],
                           **{k: m[k] for k in ["roc_auc", "pr_auc", "f1_pos",
                                                "precision_pos", "recall_pos",
                                                "recall@fpr5", "brier", "ece_conf"]}}
        print(f"{tf} H={H}: AUC={m['roc_auc']} PR_AUC={m['pr_auc']} "
              f"F1={m['f1_pos']} P={m['precision_pos']} R={m['recall_pos']} "
              f"R@5%={m['recall@fpr5']}", flush=True)
json.dump(res, open(OUT / "horizon_sensitivity.json", "w"), indent=2)
print("saved")
