"""Phase 6 Experiment F: RF predictability of candidate label formulations.

Candidates (all forward-looking; features = existing 4):
  C1_norm_125_t45 : HV = norm_ratio > 1.25 ; TRENDING = eff > 0.45 ; priority HV>T>R
  C2_norm_100_t40 : HV = norm_ratio > 1.00 ; TRENDING = eff > 0.40
  C3_quantile75   : HV = norm_ratio > train-q75(per fold) ; TRENDING = eff > 0.45

Walk-forward identical to production protocol: 5 expanding folds + final 10% holdout.
"""
import sys, json, warnings
import numpy as np
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from phase6_label_lab import load_tf, forward_stats, usable_slice, class_dist
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import balanced_accuracy_score, f1_score, confusion_matrix

OUT = ROOT / "diagnostics" / "phase6"
TFS = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
LN = {0: "TRENDING", 1: "RANGING", 2: "HIGH_VOL"}
MIN_VAL = 100


def label_C(fs, v, cand, hv_thr_override=None):
    if cand.startswith("C3"):
        thr_arr = hv_thr_override
        hv = v & (fs["norm_ratio"] > thr_arr)
    elif cand.startswith("C2"):
        hv = v & (fs["norm_ratio"] > 1.00)
    else:
        hv = v & (fs["norm_ratio"] > 1.25)
    t_thr = 0.40 if cand.startswith("C2") else 0.45
    trend = v & (fs["eff"] > t_thr)
    lab = np.full(len(v), -1, dtype=np.int64)
    lab[v & hv] = 2
    lab[v & ~hv & trend] = 0
    lab[v & ~hv & ~trend] = 1
    return lab


results = {}
for tf, H in TFS.items():
    c, h, l, atr, sv, X = load_tf(tf)
    n = len(c)
    fs = forward_stats(c, h, l, atr, H)
    sl = usable_slice(sv, H, n)
    v = np.zeros(n, bool); v[sl] = True

    # X rows are already truncated to start at bar sv; align explicitly
    Xv = X[:sl.stop - sl.start]
    n_total = len(Xv)
    n_hold = int(n_total * 0.10); n_wf = n_total - n_hold; n_fold = n_wf // 5

    res_tf = {}
    for cand in ["C1_norm_125_t45", "C2_norm_100_t40", "C3_quantile75"]:
        # full labels (for distribution reporting); C3 uses train-region q75
        if cand == "C3_quantile75":
            nr_sl = fs["norm_ratio"][sl]
            thr_full = float(np.nanquantile(nr_sl[:int(len(nr_sl) * 0.9)], 0.75))
            hv_f = v & (fs["norm_ratio"] > thr_full)
            tr_f = v & (fs["eff"] > 0.45)
            lab_all = np.full(n, -1, dtype=np.int64)
            lab_all[hv_f] = 2
            lab_all[~hv_f & tr_f] = 0
            lab_all[v & ~hv_f & ~tr_f] = 1
        else:
            lab_all = label_C(fs, v, cand)
        d_full = class_dist(lab_all)

        Y = lab_all[sl]
        Xs = Xv
        fold_rows = []
        for fold in range(1, 6):
            tr_end = fold * n_fold
            va_end = min((fold + 1) * n_fold, n_wf)
            if va_end - tr_end < MIN_VAL:
                continue
            Ytr_raw = Y[:tr_end]
            mu, sg = Xs[:tr_end].mean(0), Xs[:tr_end].std(0) + 1e-8
            if cand == "C3_quantile75":
                nr_tr = fs["norm_ratio"][sl][tr_end:]
                nr_hist = fs["norm_ratio"][sl][:tr_end]
                thr_f = float(np.nanquantile(nr_hist, 0.75))
            else:
                thr_f = None
            Ytr = label_C(fs, np.zeros(n, bool), cand,
                          hv_thr_override=thr_f)[sl][:tr_end] if False else None
            # relabel train/val consistently (quantile uses fold-train data only)
            if cand == "C3_quantile75":
                vv = np.zeros(n, bool); vv[sl] = True
                lab_fold = label_C(fs, vv, cand, hv_thr_override=thr_f)[sl]
                Yf = lab_fold
            else:
                Yf = Y
            rf = RandomForestClassifier(n_estimators=200, max_depth=12,
                                        min_samples_leaf=50, random_state=42,
                                        n_jobs=-1).fit(
                ((Xs[:tr_end] - mu) / sg).astype(np.float32), Yf[:tr_end])
            pv = rf.predict(((Xs[tr_end:va_end] - mu) / sg).astype(np.float32))
            yv = Yf[tr_end:va_end]
            maj = np.bincount(Yf[:tr_end], minlength=3).argmax()
            fold_rows.append({
                "fold": fold,
                "val_acc_rf": round(float((pv == yv).mean()), 4),
                "val_acc_majority": round(float((yv == maj).mean()), 4),
                "val_bal_acc_rf": round(float(balanced_accuracy_score(yv, pv)), 4),
                "val_macro_f1_rf": round(float(f1_score(yv, pv, average="macro")), 4),
                "train_q75_used": round(thr_f, 4) if thr_f else None})

        # holdout (quantile trained-region only)
        if cand == "C3_quantile75":
            thr_h = float(np.nanquantile(fs["norm_ratio"][sl][:n_wf], 0.75))
            vv = np.zeros(n, bool); vv[sl] = True
            Yh_vec = label_C(fs, vv, cand, hv_thr_override=thr_h)[sl]
        else:
            thr_h = None
            Yh_vec = Y
        mu, sg = Xs[:n_wf].mean(0), Xs[:n_wf].std(0) + 1e-8
        rf = RandomForestClassifier(n_estimators=300, max_depth=12,
                                    min_samples_leaf=50, random_state=42,
                                    n_jobs=-1).fit(
            ((Xs[:n_wf] - mu) / sg).astype(np.float32), Yh_vec[:n_wf])
        ph = rf.predict(((Xs[n_wf:] - mu) / sg).astype(np.float32))
        yh = Yh_vec[n_wf:]
        maj = np.bincount(Yh_vec[:n_wf], minlength=3).argmax()
        cm = confusion_matrix(yh, ph, labels=[0, 1, 2]).tolist()
        cm_arr = np.array(cm)
        per_class = {LN[i]: {
            "precision": round(float(cm_arr[j][i] / max(cm_arr[:, i].sum(), 1)), 3),
            "recall": round(float(cm_arr[i][j] / max(cm_arr[i].sum(), 1)), 3)}
            for i in range(3) for j in [i]}
        res_tf[cand] = {
            "full_distribution": d_full,
            "holdout_majority_baseline": round(float((yh == maj).mean()), 4),
            "holdout_rf_acc": round(float((ph == yh).mean()), 4),
            "holdout_balanced_acc": round(float(balanced_accuracy_score(yh, ph)), 4),
            "holdout_macro_f1": round(float(f1_score(yh, ph, average="macro")), 4),
            "per_class_recall": {k: r["recall"] for k, r in per_class.items()},
            "confusion_matrix_rows_true_cols_pred_T_R_HV": cm,
            "folds": fold_rows}
        f = res_tf[cand]
        print(f"{tf} {cand}: dist T/R/HV={d_full['TRENDING_pct']}/{d_full['RANGING_pct']}/"
              f"{d_full['HIGH_VOL_pct']}% | holdout maj={f['holdout_majority_baseline']:.3f} "
              f"rf={f['holdout_rf_acc']:.3f} bacc={f['holdout_balanced_acc']:.3f} "
              f"mF1={f['holdout_macro_f1']:.3f}")
    results[tf] = res_tf

json.dump(results, open(OUT / "expF_rf_predictability.json", "w"), indent=2)
print("Saved expF")
