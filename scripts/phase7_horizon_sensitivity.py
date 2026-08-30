"""Phase 7: horizon sensitivity of the VOL_EXPANSION signal on 1H and 4H."""
import sys, json, warnings
import numpy as np
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from phase6_label_lab import load_tf, forward_stats, usable_slice
from phase7_binary_eval import eval_binary
from sklearn.metrics import roc_auc_score

OUT = ROOT / "diagnostics" / "phase7"
res = {}
for tf in ["1H", "4H", "15m"]:
    res[tf] = {}
    for H in [5, 10, 20]:
        c, h, l, atr, sv, X = load_tf(tf)
        n = len(c)
        fs = forward_stats(c, h, l, atr, H)
        sl = usable_slice(sv, H, n)
        nr_sl = fs["norm_ratio"][sl]
        finite = np.isfinite(nr_sl)
        Xs = X[:sl.stop - sl.start][finite]
        nr = nr_sl[finite]
        n_total = len(Xs); n_hold = int(n_total * 0.10); n_wf = n_total - n_hold
        row = {"H": H}
        for name, rule_thr in [("fixed_125", None), ("q75", 0.75)]:
            if rule_thr is None:
                thr_tr = thr_ho = 1.25
            else:
                thr_tr = float(np.nanquantile(nr[:n_wf], rule_thr)); thr_ho = thr_tr
            ytr = (nr[:n_wf] > thr_tr).astype(int)
            yho = (nr[n_wf:] > thr_ho).astype(int)
            r = eval_binary(Xs[:n_wf], ytr, Xs[n_wf:], yho)
            row[name] = {"pos_rate": r["pos_rate_holdout"], "rf": r["rf"]}
        res[tf][str(H)] = row
        for name in ["fixed_125", "q75"]:
            rf = row[name]["rf"]
            print(f"{tf} H={H} {name}: pos={row[name]['pos_rate']:.3f} "
                  f"AUC={rf['roc_auc']} PR_AUC={rf['pr_auc']} f1={rf['f1_pos']} "
                  f"R@5%={rf['recall@fpr5']}")
json.dump(res, open(OUT / "horizon_sensitivity.json", "w"), indent=2)
print("Saved horizon_sensitivity.json")
