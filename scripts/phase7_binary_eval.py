"""Phase 7: two-target binary evaluation (VOL_EXPANSION, TRENDING).

Offline research only. Same walk-forward protocol as production:
5 expanding-window folds + final 10% holdout, per-fold scalers,
quantile thresholds estimated from training rows only.
"""
import sys, json, warnings
import numpy as np
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from phase6_label_lab import load_tf, forward_stats, usable_slice, wf_bounds
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (roc_auc_score, roc_curve, precision_recall_curve,
                             balanced_accuracy_score, f1_score)

OUT = ROOT / "diagnostics" / "phase7"
MIN_VAL = 100


def recall_at_fpr(y, p, fpr_tol):
    fpr, tpr, _ = roc_curve(y, p)
    ok = fpr <= fpr_tol
    return float(tpr[ok].max()) if ok.any() else 0.0


def eval_binary(Xtr, ytr, Xho, yho):
    """Train RF + LogReg on train slice, evaluate on holdout."""
    mu, sg = Xtr.mean(0), Xtr.std(0) + 1e-8
    Xtr_n = ((Xtr - mu) / sg).astype(np.float32)
    Xho_n = ((Xho - mu) / sg).astype(np.float32)
    pos_rate = float(ytr.mean())
    maj_acc = float(max(yho.mean(), 1 - yho.mean()))  # always-neg or always-pos

    rf = RandomForestClassifier(n_estimators=300, max_depth=12, min_samples_leaf=50,
                                random_state=42, n_jobs=-1).fit(Xtr_n, ytr)
    pr = rf.predict_proba(Xho_n)[:, 1]
    ph = (pr >= 0.5).astype(int)

    lr = LogisticRegression(max_iter=500).fit(Xtr_n, ytr)
    pl = lr.predict_proba(Xho_n)[:, 1]

    def metrics(p, hard):
        try:
            auc = float(roc_auc_score(yho, p))
        except ValueError:
            auc = None
        prec, rec, _ = precision_recall_curve(yho, p)
        pr_auc = float(np.trapezoid(prec[::-1], rec[::-1])) if len(prec) > 1 else None
        return {"acc": round(float((hard == yho).mean()), 4),
                "bal_acc": round(float(balanced_accuracy_score(yho, hard)), 4),
                "f1_pos": round(float(f1_score(yho, hard, zero_division=0)), 4),
                "roc_auc": round(auc, 4) if auc is not None else None,
                "pr_auc": round(pr_auc, 4) if pr_auc else None,
                "recall@fpr5": round(recall_at_fpr(yho, p, 0.05), 4),
                "recall@fpr10": round(recall_at_fpr(yho, p, 0.10), 4),
                "pred_pos_rate": round(float(hard.mean()), 4)}

    return {"n_holdout": int(len(yho)), "pos_rate_holdout": round(float(yho.mean()), 4),
            "pos_rate_train": round(pos_rate, 4),
            "majority_baseline_acc": round(maj_acc, 4),
            "rf": metrics(pr, ph), "logreg_auc": round(float(roc_auc_score(yho, pl)), 4)
            if len(set(yho)) > 1 else None}


if __name__ == "__main__":
    TFS = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
    TARGETS = [
        ("vol_fixed_125", "vol", ("fixed", 1.25)),
        ("vol_q75", "vol", ("q75",)),
        ("trend_040", "trend", ("fixed", 0.40)),
        ("trend_045", "trend", ("fixed", 0.45)),
    ]

    results = {}
    for tf, H in TFS.items():
        c, h, l, atr, sv, X = load_tf(tf)
        n = len(c)
        fs = forward_stats(c, h, l, atr, H)
        sl = usable_slice(sv, H, n)
        v = np.zeros(n, bool); v[sl] = True
        nr_sl = fs["norm_ratio"][sl]
        eff_sl = fs["eff"][sl]
        finite = np.isfinite(nr_sl)
        Xs = X[:sl.stop - sl.start][finite]
        nr = nr_sl[finite]; eff = eff_sl[finite]
        n_total = len(Xs)
        n_hold = int(n_total * 0.10); n_wf = n_total - n_hold

        res_tf = {}
        for name, kind, rule in TARGETS:
            if kind == "vol":
                if rule[0] == "fixed":
                    thr_tr = rule[1]; thr_ho = rule[1]
                else:
                    thr_tr = float(np.nanquantile(nr[:n_wf], 0.75))
                    thr_ho = thr_tr
                score_tr = nr[:n_wf] > thr_tr
                score_ho = nr[n_wf:] > thr_ho
            else:
                thr_tr = thr_ho = rule[1]
                score_tr = eff[:n_wf] > thr_tr
                score_ho = eff[n_wf:] > thr_ho

            r = eval_binary(Xs[:n_wf], score_tr.astype(int),
                            Xs[n_wf:], score_ho.astype(int))
            r["threshold_train"] = round(thr_tr, 4)

            # fold-level AUC stability (RF probabilities on each fold's val segment)
            fold_aucs = []
            for fold in range(1, 6):
                tr_end = fold * (n_wf // 5)
                va_end = min((fold + 1) * (n_wf // 5), n_wf)
                if va_end - tr_end < MIN_VAL:
                    continue
                mu_f, sg_f = Xs[:tr_end].mean(0), Xs[:tr_end].std(0) + 1e-8
                if kind == "vol" and rule[0] == "q75":
                    ytr_f = (nr[:tr_end] > float(np.nanquantile(nr[:tr_end], 0.75))).astype(int)
                elif kind == "vol":
                    ytr_f = (nr[:tr_end] > 1.25).astype(int)
                elif rule[1] == 0.40:
                    ytr_f = (eff[:tr_end] > 0.40).astype(int)
                else:
                    ytr_f = (eff[:tr_end] > 0.45).astype(int)
                rf_f = RandomForestClassifier(n_estimators=200, max_depth=12,
                                              min_samples_leaf=50, random_state=42,
                                              n_jobs=-1).fit(
                    ((Xs[:tr_end] - mu_f) / sg_f).astype(np.float32), ytr_f)
                pv = rf_f.predict_proba(((Xs[tr_end:va_end] - mu_f) / sg_f).astype(np.float32))[:, 1]
                if kind == "vol" and rule[0] == "q75":
                    thr_f = float(np.nanquantile(nr[:tr_end], 0.75))
                    yv_f = (nr[tr_end:va_end] > thr_f).astype(int)
                elif kind == "vol":
                    yv_f = (nr[tr_end:va_end] > 1.25).astype(int)
                else:
                    yv_f = (eff[tr_end:va_end] > rule[1]).astype(int)
                if len(set(yv_f)) > 1:
                    fold_aucs.append(round(float(roc_auc_score(yv_f, pv)), 4))
            r["fold_val_aucs"] = fold_aucs
            r["fold_val_auc_mean"] = round(float(np.mean(fold_aucs)), 4) if fold_aucs else None
            res_tf[name] = r
            print(f"{tf} {name}: pos_rate={r['pos_rate_holdout']:.3f} "
                  f"maj={r['majority_baseline_acc']:.3f} | RF acc={r['rf']['acc']:.3f} "
                  f"AUC={r['rf']['roc_auc']} PR_AUC={r['rf']['pr_auc']} "
                  f"f1={r['rf']['f1_pos']} R@5%FPR={r['rf']['recall@fpr5']} "
                  f"| folds={r['fold_val_aucs']}")
        results[tf] = res_tf

    json.dump(results, open(OUT / "binary_eval.json", "w"), indent=2)
    print("Saved diagnostics/phase7/binary_eval.json")
