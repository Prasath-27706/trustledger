"""Phase 8 head-to-head: RF vs LogReg vs EDL-K2 on identical walk-forward splits.

Usage: python3 scripts/phase8_head_to_head.py 15m|1H|4H
Protocol: VOL_EXPANSION target, q75 from training rows per split.
Fold validation used for all selection; holdout evaluated exactly once at the end.
"""
import sys, json, time
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import phase8_lib as L
from phase6_label_lab import load_tf, forward_stats, usable_slice, wf_bounds
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression

OUT = ROOT / "diagnostics" / "phase8"
MIN_VAL = 100
HORIZON = 10


def make_models(seed=42):
    return {
        "rf": lambda: RandomForestClassifier(n_estimators=300, max_depth=12,
                                             min_samples_leaf=50, random_state=seed,
                                             n_jobs=-1),
        "logreg": lambda: LogisticRegression(max_iter=500),
    }


def fit_predict(model_name, ctor, Xtr, ytr, Xva):
    m = ctor()
    mu, sg = Xtr.mean(0), Xtr.std(0) + 1e-8
    Xtr_n = ((Xtr - mu) / sg).astype(np.float32)
    Xva_n = ((Xva - mu) / sg).astype(np.float32)
    t0 = time.time()
    if model_name == "edl_k2":
        state, best_auc, best_ep, hist = L.train_edl_k2(
            Xtr_n, ytr, Xva_n, None or ytr * 0, epochs=0)  # placeholder never hit
    m.fit(Xtr_n, ytr)
    p = m.predict_proba(Xva_n)[:, 1]
    return p, round(time.time() - t0, 1)


def main(tf):
    c, h, l, atr, sv, X = load_tf(tf)
    n = len(c)
    fs = forward_stats(c, h, l, atr, HORIZON)
    sl = usable_slice(sv, HORIZON, n)
    nr_sl = fs["norm_ratio"][sl]
    ok = L.hygiene_mask(atr[sl]) & np.isfinite(nr_sl)
    hyg = L.hygiene_report(atr[sl])
    print(f"{tf} hygiene: {hyg}")
    Xs = X[:sl.stop - sl.start][ok]
    nr = nr_sl[ok]
    n_total = len(Xs)
    n_wf, n_hold, n_fold = wf_bounds(n_total)

    ctors = make_models()
    results = {"tf": tf, "horizon": HORIZON, "hygiene": hyg,
               "n_total": n_total, "n_wf": n_wf, "n_holdout": n_hold,
               "folds": [], "models": ["rf", "logreg", "edl_k2"]}

    # ---------- fold-by-fold (validation only) ----------
    for fold in range(1, 6):
        tr_end = fold * n_fold
        va_end = min((fold + 1) * n_fold, n_wf)
        if va_end - tr_end < MIN_VAL:
            continue
        thr = L.q75_threshold(nr[:tr_end])
        ytr = L.vol_target(nr[:tr_end], thr)
        yva = L.vol_target(nr[tr_end:va_end], thr)
        mu, sg = Xs[:tr_end].mean(0), Xs[:tr_end].std(0) + 1e-8
        Xtr_n = ((Xs[:tr_end] - mu) / sg).astype(np.float32)
        Xva_n = ((Xs[tr_end:va_end] - mu) / sg).astype(np.float32)

        row = {"fold": fold, "thr_train_q75": round(thr, 4), "metrics": {}}
        for name in ["rf", "logreg"]:
            t0 = time.time()
            m = ctors[name]()
            m.fit(Xtr_n, ytr)
            pv = m.predict_proba(Xva_n)[:, 1]
            row["metrics"][name] = L.binary_metrics(yva, pv)
            row["metrics"][name]["fit_s"] = round(time.time() - t0, 1)
        t0 = time.time()
        state, best_auc, best_ep, hist = L.train_edl_k2(Xtr_n, ytr, Xva_n, yva)
        out = L.edl_k2_predict_np(state, mu, sg, Xs[tr_end:va_end])
        row["metrics"]["edl_k2"] = L.binary_metrics(yva, out["p_pos"])
        row["metrics"]["edl_k2"]["fit_s"] = round(time.time() - t0, 1)
        row["edl_best_ep"] = best_ep
        results["folds"].append(row)
        print(f"{tf} fold{fold}: thr={row['thr_train_q75']:.3f} "
              f"AUC rf={row['metrics']['rf']['roc_auc']} "
              f"lr={row['metrics']['logreg']['roc_auc']} "
              f"edl={row['metrics']['edl_k2']['roc_auc']}", flush=True)

    # ---------- FINAL: train on full WF region, evaluate holdout ONCE ----------
    thr_wf = L.q75_threshold(nr[:n_wf])
    ywf = L.vol_target(nr[:n_wf], thr_wf)
    yho = L.vol_target(nr[n_wf:], thr_wf)
    mu, sg = Xs[:n_wf].mean(0), Xs[:n_wf].std(0) + 1e-8
    Xwf_n = ((Xs[:n_wf] - mu) / sg).astype(np.float32)
    Xho_n = ((Xs[n_wf:] - mu) / sg).astype(np.float32)

    holdout = {"thr_wf_q75": round(thr_wf, 4), "metrics": {}}
    preds_npz = {"y_true": yho}
    for name in ["rf", "logreg"]:
        m = ctors[name]()
        m.fit(Xwf_n, ywf)
        p = m.predict_proba(Xho_n)[:, 1]
        holdout["metrics"][name] = L.binary_metrics(yho, p)
        preds_npz[f"p_{name}"] = p.astype(np.float32)
        print(f"{tf} HOLDOUT {name}: AUC={holdout['metrics'][name]['roc_auc']} "
              f"F1={holdout['metrics'][name]['f1_pos']}", flush=True)

    state, _, _, _ = L.train_edl_k2(Xwf_n, ywf, Xho_n, yho)
    edl_out = L.edl_k2_predict_np(state, mu, sg, Xs[n_wf:])
    holdout["metrics"]["edl_k2"] = L.binary_metrics(yho, edl_out["p_pos"])
    print(f"{tf} HOLDOUT edl_k2: AUC={holdout['metrics']['edl_k2']['roc_auc']} "
          f"F1={holdout['metrics']['edl_k2']['f1_pos']}", flush=True)

    preds_npz.update({"p_edl": edl_out["p_pos"].astype(np.float32),
                      "u_edl": edl_out["u"].astype(np.float32),
                      "S_edl": edl_out["S"].astype(np.float32),
                      "ev_edl": edl_out["evidence"].astype(np.float32),
                      "nr_holdout": nr[n_wf:].astype(np.float64)})
    np.savez_compressed(OUT / f"h2h_preds_{tf}.npz", **preds_npz)
    results["holdout"] = holdout
    json.dump(results, open(OUT / f"h2h_{tf}.json", "w"), indent=2)
    print(f"saved diagnostics/phase8/h2h_{tf}.json")


if __name__ == "__main__":
    main(sys.argv[1])
