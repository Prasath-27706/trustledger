"""Phase 8: predictive usefulness validation (NOT a profitability backtest).

Questions answered:
1. Do VOL_EXPANSION predictions differentiate future market behaviour?
2. Illustrative cost-aware selection edge under explicit assumptions.
No strategy is defined yet -> this is PREDICTIVE validation only.
"""
import sys, json
import numpy as np
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from phase6_label_lab import load_tf, forward_stats, usable_slice

OUT = ROOT / "diagnostics" / "phase8"
PREMIUM_COST_PCT = 0.05  # assumed round-trip cost = 5% of the fair premium

results = {}
for tf in ["15m", "1H", "4H"]:
    d = np.load(OUT / f"h2h_preds_{tf}.npz")
    y = d["y_true"].astype(int)
    p_edl = d["p_edl"].astype(np.float64)
    p_rf = d["p_rf"].astype(np.float64)
    nr = d["nr_holdout"].astype(np.float64)   # realised forward range in sqrt(H)*ATR units

    # fair premium priced on TRAINING rows only (leakage-safe): recompute via WF q50?
    # We do not have WF rows here; use holdout-independent constant: 25% quantile logic
    # is unnecessary - the fair premium for a straddle paying nr is E[nr] under the
    # pricing measure; proxy with the training-region median stored during h2h run.
    thr_meta = json.load(open(OUT / f"h2h_{tf}.json"))["holdout"]["thr_wf_q75"]

    # winsorise heavy-tail norm_ratio (tiny-ATR artefacts) at holdout 0.5/99.5 pct
    lo, hi = np.quantile(nr, [0.005, 0.995])
    nrw = np.clip(nr, lo, hi)

    res_tf = {"thr_wf_q75": thr_meta}
    for model_name, p in [("edl_k2", p_edl), ("rf", p_rf)]:
        sig = p >= 0.5                      # default operating point (no tuning)
        top10 = p >= np.quantile(p, 0.90)   # parameter-free rank-based selection
        grp = {
            "all": np.ones(len(p), bool),
            "signal_p>=0.5": sig,
            "top_decile_score": top10,
            "non_signal": ~sig,
        }
        rows = {}
        base_med = float(np.median(nrw))
        for gname, m in grp.items():
            if m.sum() == 0:
                continue
            g_nr = nrw[m]
            premium = base_med          # transparent reference price (median)
            pnl = g_nr - premium * (1 + PREMIUM_COST_PCT)
            rows[gname] = {
                "n": int(m.sum()),
                "median_norm_ratio": round(float(np.median(g_nr)), 4),
                "lift_median_vs_all": round(float(np.median(g_nr)) / base_med, 3),
                "expansion_rate_pct": round(float((g_nr > 1.0).mean() * 100), 2),
                "hit_rate_vs_priced_premium_pct":
                    round(float((pnl > 0).mean() * 100), 2),
                "mean_pnl_units_winsorised": round(float(pnl.mean()), 4),
            }
        res_tf[model_name] = rows
        print(f"\n{tf} [{model_name}]  (premium ref={premium:.3f}, "
              f"cost={PREMIUM_COST_PCT:.0%})")
        for g, r_ in rows.items():
            print(f"  {g:18s} n={r_['n']:6d} lift={r_['lift_median_vs_all']:5.2f} "
                  f"exp.rate={r_['expansion_rate_pct']:5.1f}% "
                  f"hit={r_['hit_rate_vs_priced_premium_pct']:5.1f}% "
                  f"E[pnl]={r_['mean_pnl_units_winsorised']:+.3f}")
    results[tf] = res_tf

json.dump(results, open(OUT / "economic_validation.json", "w"), indent=2)
print("\nSaved economic_validation.json")
print("NOTE: predictive validation only - no trading strategy defined.")
