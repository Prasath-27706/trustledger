"""Phase 6 Experiments A-D: horizon-normalised HV, quantiles, priority removal,
TRENDING threshold behaviour."""
import sys, json
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from phase6_label_lab import (load_tf, forward_stats, assign_3class,
                              class_dist, usable_slice)

OUT = ROOT / "diagnostics" / "phase6"
OUT.mkdir(parents=True, exist_ok=True)
TFS = {"1m": 5, "5m": 10, "15m": 10, "1H": 10, "4H": 10, "1D": 10}
THRS_A = [0.75, 1.00, 1.25, 1.50, 1.75, 2.00]
QUANTILES_B = [0.50, 0.60, 2/3, 0.75, 0.80, 0.90]
THRS_D = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]


def pct(x):
    return round(float(np.nanmean(x) * 100), 2)


resA, resB, resC, resD = {}, {}, {}, {}

for tf, H in TFS.items():
    c, h, l, atr, sv, X = load_tf(tf)
    n = len(c)
    fs = forward_stats(c, h, l, atr, H)
    sl = usable_slice(sv, H, n)
    v = np.zeros(n, bool); v[sl] = True

    # ---------- EXPERIMENT A: horizon-normalised HV ----------
    rows_a = []
    for thr in THRS_A:
        lab, trend, rng_, hv = assign_3class(fs, 0.45, ('norm', thr))
        d = class_dist(lab[v])
        d["threshold"] = thr
        d["hv_overlap_trending_cond_pct"] = pct(v & hv & (fs["eff"] > 0.5))
        d["hv_overlap_ranging_cond_pct"] = pct(v & hv & (fs["eff"] <= 0.3))
        rows_a.append(d)
    resA[tf] = {"horizon": H, "trend_thr_used_for_classes": 0.45, "sweep": rows_a}

    # ---------- EXPERIMENT B: forward-vol quantiles (leakage-safe) ----------
    n_total = sl.stop - sl.start
    nwf, nh, _ = __import__('phase6_label_lab').wf_bounds(n_total)
    train_mask = np.zeros(n, bool); train_mask[sl.start:sl.start + nwf] = True
    nr_train = fs["norm_ratio"][train_mask]
    nr_train = nr_train[np.isfinite(nr_train)]
    rows_b = []
    for q in QUANTILES_B:
        qv = float(np.quantile(nr_train, q))
        lab, _, _, hv_q = assign_3class(fs, 0.45, ('quantile', qv))
        d = class_dist(lab[v])
        d["quantile"] = round(q * 100, 1)
        d["train_quantile_value"] = round(qv, 4)
        rows_b.append(d)
    resB[tf] = {"horizon": H, "n_train_rows": int(train_mask.sum()),
                "note": "quantile estimated on walk-forward training region only",
                "sweep": rows_b}

    # ---------- EXPERIMENT C: independent binaries -> 4 states ----------
    states_c = {}
    for t_thr in [0.40, 0.50]:
        for hv_thr in [1.00, 1.25]:
            tr = v & (fs["eff"] > t_thr) & np.isfinite(fs["norm_ratio"])
            hvb = v & (fs["norm_ratio"] > hv_thr)
            key = f"t{t_thr}_hv{hv_thr}"
            states_c[key] = {
                "LOWVOL_RANGING_pct": pct(v & ~hvb & ~tr),
                "LOWVOL_TRENDING_pct": pct(v & ~hvb & tr),
                "HIGHVOL_RANGING_pct": pct(v & hvb & ~tr),
                "HIGHVOL_TRENDING_pct": pct(v & hvb & tr),
                "highvol_trending_n": int((v & hvb & tr).sum()),
            }
    # behavioural check: does HIGH_VOL+TRENDING differ from LOW_VOL+TRENDING?
    tr = v & (fs["eff"] > 0.40) & np.isfinite(fs["norm_ratio"])
    for hv_thr in [1.00, 1.25]:
        hvb = v & (fs["norm_ratio"] > hv_thr)
        both = tr & hvb; only_tr = tr & ~hvb
        if both.sum() > 30 and only_tr.sum() > 30:
            states_c[f"behaviour_t0.40_hv{hv_thr}"] = {
                "median_abs_ret_HV_TREND": round(float(np.median(fs["abs_ret"][both])), 6),
                "median_abs_ret_LOWVOL_TREND": round(float(np.median(fs["abs_ret"][only_tr])), 6),
                "mean_dir_cons_HV_TREND": round(float(np.mean(fs["dir_cons"][both])), 4),
                "mean_dir_cons_LOWVOL_TREND": round(float(np.mean(fs["dir_cons"][only_tr])), 4)}
    resC[tf] = states_c

    # ---------- EXPERIMENT D: TRENDING threshold sweep ----------
    rows_d = []
    eff_v = fs["eff"][v]
    for thr in THRS_D:
        m = v & (fs["eff"] > thr)
        comp = v & (fs["eff"] <= thr)
        rows_d.append({
            "threshold": thr,
            "frequency_pct": round(float(m.mean() * 100), 2),
            "median_net_ret_x1e4": round(float(np.median(fs["net_ret"][m]) * 1e4), 3),
            "median_abs_ret_x1e4": round(float(np.median(fs["abs_ret"][m]) * 1e4), 3),
            "median_abs_rest_x1e4": round(float(np.median(fs["abs_ret"][comp]) * 1e4), 3),
            "mean_dir_consistency": round(float(np.mean(fs["dir_cons"][m])), 4),
            "dir_cons_rest": round(float(np.mean(fs["dir_cons"][comp])), 4),
            "mean_mfe_x1e4": round(float(np.mean(fs["mfe"][m]) * 1e4), 3),
            "mean_mae_x1e4": round(float(np.mean(fs["mae"][m]) * 1e4), 3),
            "mfe_over_mae": round(float(np.mean(fs["mfe"][m]) /
                                        max(np.mean(fs["mae"][m]), 1e-12)), 4),
        })
    resD[tf] = {"horizon": H, "sweep": rows_d}
    print(f"{tf}: A done (thr=1.25 -> {rows_a[2]['HIGH_VOL_pct']}% HV, "
          f"T={rows_a[2]['TRENDING_pct']}%, maj={rows_a[2]['majority_baseline']})")

json.dump(resA, open(OUT / "expA_norm_hv.json", "w"), indent=2)
json.dump(resB, open(OUT / "expB_quantile_hv.json", "w"), indent=2)
json.dump(resC, open(OUT / "expC_no_priority.json", "w"), indent=2)
json.dump(resD, open(OUT / "expD_trending_thr.json", "w"), indent=2)
print("Saved expA-D JSONs")
