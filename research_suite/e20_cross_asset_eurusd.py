#!/usr/bin/env python3
"""
E20 - Cross-Asset Risk-Coverage & Strategy Validation on EURUSD (1H & 4H).

Validates whether TrustLedger's causal predictive risk stack (19-D stationary
features + BarEDL + OnlineBayesMeta + WalkForwardIsotonicSizer + P-CRC)
generalizes outside XAUUSD 1H to EURUSD across multiple strategies and
timeframes:

  1. PivotFX (EURUSD 1H, >= 2012-01-01, 102,024 bars) -> models/1h/
  2. TopBottomEA (EURUSD 1H, >= 2012-01-01, 102,024 bars) -> models/1h/
  3. PivotFX (EURUSD 4H, 2003-2025, 39,904 bars) -> models/4h/

Protocol parity with E13:
  - Strict adverse-path-first OHLC execution, real 1.2 pip EURUSD spread (0.00012),
    0.10 standard FX lots ($1/pip, point_value = 10,000).
  - MechanismChain stepped causally bar-by-bar; outcomes fed strictly on exit bar
    using entry-bar features/uncertainty/risk_ucb.
  - Circular block-shuffle permutation nulls (block=10, 400 draws), AURC/AUEC,
    P-CRC marginal coverage, and strict >= 2020-01-01 holdout OOS metrics.

Run:
    cd trustledger_repo_skeleton/trustledger
    OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 python3 research_suite/e20_cross_asset_eurusd.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine.mechanism_pipeline import MechanismChain  # noqa: E402
from research_suite.e13_risk_coverage import (  # noqa: E402
    SEED,
    arm_multipliers,
    arm_null,
    attach_isotonic,
    attach_meta_risk,
    curve,
    equity_stats,
    profit_factor,
    random_curve,
)
from research_suite.gold_snap_benchmark import compute_indicators  # noqa: E402
from state.replay_state import OHLCVBar  # noqa: E402

DATA_1H = PROJECT_ROOT / "data" / "multi_tf" / "EURUSD_1H.csv"
DATA_4H = PROJECT_ROOT / "data" / "multi_tf" / "EURUSD_4H.csv"
REPORT_PATH = PROJECT_ROOT / "reports" / "e20_cross_asset_eurusd.json"

FX_SPREAD = 0.00012      # 1.2 pips institutional EURUSD spread
FX_POINT_VALUE = 10000.0 # 0.10 FX lots = 10,000 units ($1.00 per pip 0.0001)
OOS_CUTOFF = "2020-01-01"


# ---------------------------------------------------------------------------
# Baseline FX Strategies (strictly causal, adverse-path-first)
# ---------------------------------------------------------------------------
def simulate_pivot_fx(df: pd.DataFrame, *, min_sl: float, max_sl: float) -> list[dict]:
    """ATR-normalized swing-pivot breakout with trailing stop (FX port of GoldSnap)."""
    high = df["high"].values
    low = df["low"].values
    close = df["close"].values
    atr = df["atr14"].values
    ts = df["timestamp"].values
    n = len(df)

    trades: list[dict] = []
    in_pos = False
    side = 0
    entry = sl = tp = peak = t_arm = t_dist = 0.0
    open_i = 0
    b_lvl = s_lvl = 0.0
    b_age = s_age = 0
    wing = 2

    for i in range(60, n):
        if in_pos:
            ex = False
            ep = 0.0
            reason = ""
            if side == 1:
                if low[i] <= sl:
                    ex, ep, reason = True, sl, "SL"
                elif high[i] >= tp:
                    ex, ep, reason = True, tp, "TP"
                else:
                    fav = high[i] - entry
                    if fav > peak:
                        peak = fav
                    if peak >= t_arm:
                        nsl = entry + (peak - t_dist)
                        if nsl > sl + 0.00005:
                            sl = nsl
            else:
                if high[i] >= sl:
                    ex, ep, reason = True, sl, "SL"
                elif low[i] <= tp:
                    ex, ep, reason = True, tp, "TP"
                else:
                    fav = entry - low[i]
                    if fav > peak:
                        peak = fav
                    if peak >= t_arm:
                        nsl = entry - (peak - t_dist)
                        if nsl < sl - 0.00005:
                            sl = nsl
            if ex:
                pnl_pts = (ep - entry - FX_SPREAD) if side == 1 else (entry - ep - FX_SPREAD)
                pnl_usd = pnl_pts * FX_POINT_VALUE
                trades.append({
                    "open_time": str(ts[open_i]),
                    "close_time": str(ts[i]),
                    "side": "BUY" if side == 1 else "SELL",
                    "pnl_dollars": float(pnl_usd),
                    "won": pnl_usd > 0.0,
                    "reason": reason,
                })
                in_pos = False

        pb = i - wing - 1
        if pb >= wing:
            if all(high[pb - w] < high[pb] for w in range(1, wing + 1)) and all(
                high[pb + w] <= high[pb] for w in range(1, wing + 1)
            ):
                b_lvl, b_age = high[pb], i
            if all(low[pb - w] > low[pb] for w in range(1, wing + 1)) and all(
                low[pb + w] >= low[pb] for w in range(1, wing + 1)
            ):
                s_lvl, s_age = low[pb], i
        if i - b_age > 240:
            b_lvl = 0.0
        if i - s_age > 240:
            s_lvl = 0.0

        if not in_pos and atr[i] > 1e-6:
            if b_lvl > 0.0 and high[i] >= b_lvl and close[i - 1] < b_lvl:
                d = b_lvl - close[i - 1]
                if 0.5 * atr[i] <= d <= 6.0 * atr[i]:
                    in_pos = True
                    side = 1
                    entry = b_lvl + FX_SPREAD / 2.0
                    sld = max(min_sl, min(max_sl, float(atr[i]) * 1.5))
                    sl = entry - sld
                    tp = entry + sld * 1.9
                    peak = 0.0
                    t_arm = float(atr[i]) * 0.8
                    t_dist = float(atr[i]) * 0.25
                    open_i = i
                    b_lvl = 0.0
            elif s_lvl > 0.0 and low[i] <= s_lvl and close[i - 1] > s_lvl:
                d = close[i - 1] - s_lvl
                if 0.5 * atr[i] <= d <= 6.0 * atr[i]:
                    in_pos = True
                    side = -1
                    entry = s_lvl - FX_SPREAD / 2.0
                    sld = max(min_sl, min(max_sl, float(atr[i]) * 1.5))
                    sl = entry + sld
                    tp = entry - sld * 1.9
                    peak = 0.0
                    t_arm = float(atr[i]) * 0.8
                    t_dist = float(atr[i]) * 0.25
                    open_i = i
                    s_lvl = 0.0
    return trades


def simulate_top_bottom_fx(df: pd.DataFrame) -> list[dict]:
    """TopBottomEA (BB squeeze + WPR(110), 80 pips SL / 30 pips TP, 20:00-03:00 UTC)."""
    close = df["close"].values
    high = df["high"].values
    low = df["low"].values
    ts = df["timestamp"].values

    pt = 0.00001  # 5-digit MT5 pipette
    sl_d = 800 * pt
    tp_d = 300 * pt
    wmin = 150 * pt
    wmax = 1000 * pt

    s = pd.Series(close)
    width = (4.0 * s.rolling(20).std(ddof=0)).values
    hh = pd.Series(high).rolling(110).max().values
    ll = pd.Series(low).rolling(110).min().values
    wpr = np.where(hh > ll, (hh - close) / (hh - ll) * -100.0, -50.0)
    hrs = pd.to_datetime(df["timestamp"]).dt.hour.values

    trades: list[dict] = []
    in_pos = False
    side = 0
    entry = sl = tp = 0.0
    open_i = 0

    for i in range(115, len(df)):
        if in_pos:
            ex = False
            ep = 0.0
            reason = ""
            if side == 1:
                if low[i] <= sl:
                    ex, ep, reason = True, sl, "SL"
                elif high[i] >= tp:
                    ex, ep, reason = True, tp, "TP"
            else:
                if high[i] >= sl:
                    ex, ep, reason = True, sl, "SL"
                elif low[i] <= tp:
                    ex, ep, reason = True, tp, "TP"
            if ex:
                pnl_pts = (ep - entry - FX_SPREAD) if side == 1 else (entry - ep - FX_SPREAD)
                pnl_usd = pnl_pts * FX_POINT_VALUE
                trades.append({
                    "open_time": str(ts[open_i]),
                    "close_time": str(ts[i]),
                    "side": "BUY" if side == 1 else "SELL",
                    "pnl_dollars": float(pnl_usd),
                    "won": pnl_usd > 0.0,
                    "reason": reason,
                })
                in_pos = False
        if not in_pos and (hrs[i] >= 20 or hrs[i] <= 3) and (wmin < width[i] < wmax):
            if wpr[i] < -95:
                in_pos = True
                side = 1
                entry = close[i] + FX_SPREAD / 2.0
                sl = entry - sl_d
                tp = entry + tp_d
                open_i = i
            elif wpr[i] > -5:
                in_pos = True
                side = -1
                entry = close[i] - FX_SPREAD / 2.0
                sl = entry + sl_d
                tp = entry - tp_d
                open_i = i
    return trades


# ---------------------------------------------------------------------------
# Causal MechanismChain Evaluation
# ---------------------------------------------------------------------------
def evaluate_strategy_arm(
    name: str,
    df: pd.DataFrame,
    trades: list[dict],
    timeframe: str,
) -> dict:
    """Step MechanismChain over `df` cleanly and evaluate risk-coverage + equity arms."""
    print(f"\n[{name}] {len(df):,} bars ({df['timestamp'].iloc[0]} .. {df['timestamp'].iloc[-1]}), "
          f"{len(trades):,} baseline trades", flush=True)

    by_time = {str(t["open_time"]): t for t in trades}
    by_close: dict[str, list[dict]] = {}
    for t in trades:
        by_close.setdefault(str(t["close_time"]), []).append(t)
    entry_meta: dict[str, tuple[float | None, list[float] | None, float | None]] = {}

    chain = MechanismChain(symbol="EURUSD.m", timeframe=timeframe)
    records: list[dict] = []
    refusals_all = 0
    refusal_reasons_all: dict[str, int] = {}
    covered = 0
    settled = 0

    for i, row in enumerate(df.itertuples(index=False)):
        ts = str(row.timestamp)
        bar = OHLCVBar(
            timestamp=ts,
            open=float(row.open),
            high=float(row.high),
            low=float(row.low),
            close=float(row.close),
            volume=float(getattr(row, "volume", 100.0)),
            symbol="EURUSD.m",
        )
        snap = chain.evaluate(bar, spread=FX_SPREAD)
        if not snap.get("gate_approved", True):
            refusals_all += 1
            rr = str(snap.get("refusal_reason") or "UNKNOWN")
            refusal_reasons_all[rr] = refusal_reasons_all.get(rr, 0) + 1
        cov = snap.get("settled_covered")
        if cov is not None:
            settled += 1
            covered += int(cov)

        for closed in by_close.get(ts, ()):
            meta_rec = entry_meta.get(str(closed["open_time"]))
            if meta_rec is not None:
                u_e, feat_e, rk_e = meta_rec
                chain.record_trade_outcome(
                    u_e,
                    float(closed["pnl_dollars"]) <= 0.0,
                    entry_features=feat_e,
                    risk_score=rk_e,
                )

        if i == 100 and snap.get("edl_mode") != "binary":
            raise RuntimeError(f"EDL head failed to resolve on {timeframe}: {snap.get('edl_mode')}")

        trade = by_time.get(ts)
        if trade is None:
            continue
        price = float(snap["price"])
        records.append({
            "timestamp": ts,
            "pnl": float(trade["pnl_dollars"]),
            "won": bool(trade["won"]),
            "refusal_mass": float(snap["refusal_mass"]),
            "p_expand": float(snap["vol_expansion_prob"]),
            "q_rel": float(snap["quantile_q"]) / max(price, 1e-12),
            "epistemic_u": float(snap["epistemic_u"]),
            "m_t": float(snap["m_t"]),
            "gate_approved": bool(snap.get("gate_approved", True)),
            "refusal_reason": snap.get("refusal_reason"),
            "predictive_risk_refused": bool(snap.get("predictive_risk_refused", False)),
            "meta_risk_ucb": snap.get("meta_risk_ucb"),
            "size_scale": float(snap.get("size_scale", 1.0)),
            "conf_scale": float(snap.get("conf_scale", 1.0)),
        })
        u_val = float(snap["epistemic_u"]) if snap.get("epistemic_u") is not None else None
        mf_val = snap.get("meta_features")
        rk_val = float(snap["meta_risk_ucb"]) if snap.get("meta_risk_ucb") is not None else None
        if u_val is not None or mf_val is not None or rk_val is not None:
            entry_meta[ts] = (u_val, mf_val, rk_val)

    import research_suite.e13_risk_coverage as e13
    e13.TOTAL = len(records)

    pnls = [r["pnl"] for r in records]
    isotonic_probs = attach_isotonic(records)
    meta_scores = attach_meta_risk(records)
    scores = {
        "refusal_mass": [r["refusal_mass"] for r in records],
        "vol_expansion": [-r["p_expand"] for r in records],
        "conformal_q": [r["q_rel"] for r in records],
        "epistemic_u": [r["epistemic_u"] for r in records],
        "m_t": [-r["m_t"] for r in records],
        "isotonic": isotonic_probs,
        "meta_risk": meta_scores,
    }
    rand = random_curve(pnls)
    oracle = curve([-p for p in pnls], pnls, "oracle")
    aurc_summary = {}
    lo, hi = oracle["aurc"], rand["aurc"]
    for sname, svals in scores.items():
        res = curve(svals, pnls, sname)
        aurc_summary[sname] = {
            "aurc": round(res["aurc"], 4),
            "norm_aurc": round((res["aurc"] - lo) / (hi - lo), 4) if hi > lo else None,
            "auec": round(res["auec"], 2),
        }

    def _compute_arms(sub_records: list[dict]) -> dict:
        if not sub_records:
            return {}
        sub_pnls = [r["pnl"] for r in sub_records]
        mults = arm_multipliers(sub_records)
        arms: dict = {"baseline": equity_stats(sub_pnls)}
        nulls: dict = {}
        for aname, m in mults.items():
            arms[aname] = equity_stats([p * x for p, x in zip(sub_pnls, m)])
            nulls[aname] = arm_null(m, sub_pnls)
        arms["nulls"] = nulls
        arms["refused_entries"] = sum(1 for r in sub_records if not r["gate_approved"])
        return arms

    full_arms = _compute_arms(records)
    oos_records = [r for r in records if r["timestamp"] >= OOS_CUTOFF]
    oos_arms = _compute_arms(oos_records)

    cov_rate = round(covered / settled, 4) if settled else None
    print(f"  P-CRC coverage: {cov_rate} ({covered:,}/{settled:,}), all-bar refusals: {refusals_all} {refusal_reasons_all}")
    print(f"  meta_risk norm_AURC={aurc_summary['meta_risk']['norm_aurc']:.3f}, "
          f"AUEC=${aurc_summary['meta_risk']['auec']:.2f} vs rand=${rand['auec']:.2f}")
    for split_lbl, arms in [("FULL", full_arms), ("OOS >= 2020", oos_arms)]:
        if not arms:
            continue
        b = arms["baseline"]
        g = arms["gate_only"]
        sz = arms["sizing_only"]
        gs = arms["gate_plus_sizing"]
        n_gs = arms["nulls"]["gate_plus_sizing"]
        print(f"  [{split_lbl} n={b['n']}] "
              f"base=${b['net']:,.2f} (PF {b['pf']:.3f}, DD ${b['max_dd_dollars']:,.2f}) | "
              f"gate=${g['net']:,.2f} (PF {g['pf']:.3f}, DD ${g['max_dd_dollars']:,.2f}) | "
              f"sizing=${sz['net']:,.2f} (PF {sz['pf']:.3f}, DD ${sz['max_dd_dollars']:,.2f}) | "
              f"gate+sizing=${gs['net']:,.2f} (PF {gs['pf']:.3f}, DD ${gs['max_dd_dollars']:,.2f}, "
              f"Sharpe {gs['sharpe']:.2f}, blk_pf_p={n_gs['block']['pf_p']:.3f})")

    return {
        "name": name,
        "timeframe": timeframe,
        "bars": len(df),
        "start": str(df["timestamp"].iloc[0]),
        "end": str(df["timestamp"].iloc[-1]),
        "entries_captured": len(records),
        "random_error": round(rand["aurc"], 4),
        "random_auec": round(rand["auec"], 2),
        "oracle_aurc": round(oracle["aurc"], 4),
        "oracle_auec": round(oracle["auec"], 2),
        "aurc_summary": aurc_summary,
        "chain_coverage": {"covered": covered, "settled": settled, "rate": cov_rate},
        "chain_refusals_all_bars": refusals_all,
        "refusal_reasons_all_bars": refusal_reasons_all,
        "full_arms": full_arms,
        "oos_2020_arms": oos_arms,
    }


def main() -> int:
    print("=" * 92)
    print("E20 - EURUSD CROSS-ASSET PREDICTIVE RISK & CALIBRATION VALIDATION")
    print("=" * 92)

    df_1h = pd.read_csv(DATA_1H)
    df_1h = df_1h[df_1h["timestamp"] >= "2012-01-01"].reset_index(drop=True)
    df_1h = compute_indicators(df_1h)

    t_piv_1h = simulate_pivot_fx(df_1h, min_sl=0.0010, max_sl=0.0060)
    res_piv_1h = evaluate_strategy_arm("EURUSD_1H_PivotFX", df_1h, t_piv_1h, "1H")

    t_tb_1h = simulate_top_bottom_fx(df_1h)
    res_tb_1h = evaluate_strategy_arm("EURUSD_1H_TopBottomEA", df_1h, t_tb_1h, "1H")

    df_4h = pd.read_csv(DATA_4H)
    df_4h = compute_indicators(df_4h)
    t_piv_4h = simulate_pivot_fx(df_4h, min_sl=0.0015, max_sl=0.0120)
    res_piv_4h = evaluate_strategy_arm("EURUSD_4H_PivotFX", df_4h, t_piv_4h, "4H")

    report = {
        "protocol": {
            "spread": FX_SPREAD,
            "point_value_010_lots": FX_POINT_VALUE,
            "oos_cutoff": OOS_CUTOFF,
            "seed": SEED,
        },
        "studies": {
            "eurusd_1h_pivot_fx": res_piv_1h,
            "eurusd_1h_top_bottom_ea": res_tb_1h,
            "eurusd_4h_pivot_fx": res_piv_4h,
        },
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2))
    print(f"\nReport written to {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
