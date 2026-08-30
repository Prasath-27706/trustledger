"""Steps 4-5: feature sufficiency diagnostics + simple baselines (same WF protocol)."""
import sys, json, warnings
import numpy as np
import pandas as pd
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from layer3_regime.multi_tf_features import extract_and_label

DIAG = ROOT / "diagnostics"
DATA_DIR = ROOT / "data" / "multi_tf"
TFS = ["1m", "5m", "15m", "1H", "4H", "1D"]
CSV = {"1m": "EURUSD_1m.csv", "5m": "EURUSD_5m.csv", "15m": "EURUSD_15m.csv",
       "1H": "EURUSD_1H.csv", "4H": "EURUSD_4H.csv", "1D": "EURUSD_1D.csv"}
PROD_HORIZON = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
MAX_BARS = {"1m": 200000, "5m": 200000, "15m": 200000, "1H": None, "4H": None, "1D": None}
WF_FOLDS, WF_HOLDOUT = 5, 0.10
LN = {0: "TRENDING", 1: "RANGING", 2: "HIGH_VOL"}
FN = ["ATR/close", "ADX", "RealVol", "LogReturn"]
MIN_VAL = 100

from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score, mutual_info_score
from sklearn.feature_selection import mutual_info_classif


def wf_split(Y):
    n = len(Y); nh = int(n * WF_HOLDOUT); nwf = n - nh
    return n, nh, nwf, nwf // WF_FOLDS


def per_class_prf(y_true, y_pred):
    out = {}
    for c in [0, 1, 2]:
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        p = tp / max(tp + fp, 1); r = tp / max(tp + fn, 1)
        out[LN[c]] = {"P": round(p, 3), "R": round(r, 3),
                      "F1": round(2*p*r/(p+r) if p+r > 0 else 0.0, 3)}
    return out


results = {}
for tf in TFS:
    df = pd.read_csv(DATA_DIR / CSV[tf], nrows=MAX_BARS[tf])
    arr = df[["open", "high", "low", "close"]].to_numpy(np.float64)
    X, Y, meta = extract_and_label(arr[:, 3], arr[:, 1], arr[:, 2],
                                   horizon=PROD_HORIZON[tf])
    n_total, n_holdout, n_wf, n_fold = wf_split(Y)

    # ---------- STEP 4: feature sufficiency ----------
    mi = mutual_info_classif(X[:n_wf], Y[:n_wf], discrete_features=False,
                             random_state=42)
    corr = {}
    for j, fname in enumerate(FN):
        for cls in [0, 1, 2]:
            corr[f"{fname}__{LN[cls]}"] = round(float(np.corrcoef(
                X[:n_wf, j], (Y[:n_wf] == cls).astype(float))[0, 1]), 4)
    class_means = {}
    for cls in [0, 1, 2]:
        m = Y[:n_wf] == cls
        if m.sum() > 0:
            class_means[LN[cls]] = {FN[j]: [round(float(X[:n_wf][m, j].mean()), 6),
                                            round(float(X[:n_wf][m, j].std()), 6)]
                                    for j in range(4)}

    # ---------- STEP 5: baselines, same expanding-window walk-forward ----------
    fold_rows = []
    edl_holdout_src = np.load(DIAG / f"phase5_holdout_{tf}.npz")
    Xho_raw_full = None
    for fold in range(1, WF_FOLDS + 1):
        train_end = fold * n_fold
        val_end = min((fold + 1) * n_fold, n_wf)
        if val_end - train_end < MIN_VAL:
            continue
        Xtr, Ytr = X[:train_end], Y[:train_end]
        Xv, Yv = X[train_end:val_end], Y[train_end:val_end]
        mu, sg = Xtr.mean(0), Xtr.std(0) + 1e-8
        Xtr_n = ((Xtr - mu) / sg).astype(np.float32)
        Xv_n = ((Xv - mu) / sg).astype(np.float32)

        row = {"fold": fold, "val_acc": {}}
        maj_cls = np.bincount(Ytr, minlength=3).argmax()
        row["val_acc"]["majority"] = float((Yv == maj_cls).mean())

        lr = LogisticRegression(max_iter=500, C=1.0).fit(Xtr_n, Ytr)
        row["val_acc"]["logreg"] = float(lr.score(Xv_n, Yv))

        rf = RandomForestClassifier(n_estimators=100, max_depth=12,
                                    min_samples_leaf=50, random_state=42,
                                    n_jobs=-1).fit(Xtr_n, Ytr)
        row["val_acc"]["rf"] = float(rf.score(Xv_n, Yv))
        row["rf_importances"] = [round(float(v), 4) for v in rf.feature_importances_]
        row["lr_classes_seen"] = sorted(set(Ytr.tolist()))
        fold_rows.append(row)

    # holdout evaluation for each baseline (train on all WF data)
    Xtr_all, Ytr_all = X[:n_wf], Y[:n_wf]
    mu, sg = Xtr_all.mean(0), Xtr_all.std(0) + 1e-8
    Xho_raw, Yho = X[n_wf:], Y[n_wf:]
    holdout = {}
    maj_cls = np.bincount(Ytr_all, minlength=3).argmax()
    holdout["majority"] = {
        "acc": float((Yho == maj_cls).mean()),
        "pred_class": LN[int(maj_cls)],
        "per_class": per_class_prf(Yho, np.full(len(Yho), maj_cls))}
    lr = LogisticRegression(max_iter=500, C=1.0).fit(
        ((Xtr_all - mu) / sg).astype(np.float32), Ytr_all)
    yp_lr = lr.predict(((Xho_raw - mu) / sg).astype(np.float32))
    holdout["logreg"] = {"acc": float((yp_lr == Yho).mean()),
                         "per_class": per_class_prf(Yho, yp_lr)}
    rf = RandomForestClassifier(n_estimators=200, max_depth=12,
                                min_samples_leaf=50, random_state=42,
                                n_jobs=-1).fit(
        ((Xtr_all - mu) / sg).astype(np.float32), Ytr_all)
    yp_rf = rf.predict(((Xho_raw - mu) / sg).astype(np.float32))
    holdout["rf"] = {"acc": float((yp_rf == Yho).mean()),
                     "per_class": per_class_prf(Yho, yp_rf),
                     "importances": [round(float(v), 4)
                                     for v in rf.feature_importances_]}

    d_edl = np.load(DIAG / f"phase5_holdout_{tf}.npz")
    holdout["edl"] = {"acc": float((d_edl["y_pred"] == d_edl["y_true"]).mean()),
                      "per_class": per_class_prf(d_edl["y_true"], d_edl["y_pred"])}

    results[tf] = {
        "step4_feature_sufficiency": {
            "mutual_info_per_feature": {FN[j]: round(float(mi[j]), 5)
                                        for j in range(4)},
            "point_biserial_corr_feature_vs_class": corr,
            "class_means_std": class_means},
        "step5_baseline_folds": fold_rows,
        "step5_holdout": holdout,
    }

    ha = {k: round(v["acc"], 4) for k, v in holdout.items()}
    print(f"{tf}: holdout accs -> majority={ha['majority']} logreg={ha['logreg']} "
          f"rf={ha['rf']} EDL={ha['edl']}")
    print(f"     MI: {[round(float(m), 5) for m in mi]}")

with open(DIAG / "phase5_features_baselines.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved diagnostics/phase5_features_baselines.json")
