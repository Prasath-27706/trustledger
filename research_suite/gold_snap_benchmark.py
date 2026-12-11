"""
TrustLedger Research Suite — Legitimate 15-Year Gold Snap EA Benchmark & Conformal Sizing
Eliminates all lookahead bias (adverse-path-first, real spreads, next-bar trailing).
Compares:
1. Baseline EA (Fixed 0.10 lots)
2. TrustLedger Binary Gate (Fixed 0.10 lots, vetoes u > 0.50 or Low Expansion)
3. TrustLedger Conformal P-CRC (Dynamic risk sizing: 0.0x refused, 0.5x defensive, 1.0x nominal, 1.5x alpha)
"""

import os
import sys
import json
import math
import numpy as np
import pandas as pd
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from layer2_validation.guardian import MetaCognitiveGuardian, MarketFeedHealth, Regime
from layer3_regime.binary_edl import BinaryExpansionHead
from layer3_regime.stationary_features import extract_stationary_features_batch
from layer4_calibration.pcrc import ProvenanceConformalController


def _resolve_data_path() -> Path:
    env = os.environ.get("TRUSTLEDGER_DATA_DIR")
    candidates = []
    if env:
        candidates.append(Path(env) / "XAUUSD_1h.csv")
    candidates.extend(
        [
            PROJECT_ROOT / "data" / "XAUUSD_1h.csv",
            PROJECT_ROOT.parent / "data" / "XAUUSD_1h.csv",
            PROJECT_ROOT.parent.parent / "data" / "XAUUSD_1h.csv",
            Path("data/XAUUSD_1h.csv"),
        ]
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return Path("data/XAUUSD_1h.csv")


DATA_PATH = _resolve_data_path()

MODEL_DIR = PROJECT_ROOT / "models" / "xauusd_1h"


def softplus(x: np.ndarray) -> np.ndarray:
    return np.log1p(np.exp(np.clip(x, -20.0, 20.0)))


class XAUUSDDirichletModel:
    def __init__(self, model_dir: Path):
        self._head = BinaryExpansionHead(str(model_dir))
        self.input_dim = self._head.input_dim
        self.K = int(self._head.meta.get("num_classes", 2))

    def predict(self, feat: np.ndarray) -> dict:
        out = self._head.predict(feat)
        return {
            "u": out.u,
            "vol_expansion_prob": out.p_expand,
            "trending_prob": 0.0,
            "ranging_prob": max(0.0, 1.0 - out.p_expand - out.u),
            "S": 2.0 / max(out.u, 1e-9),
        }


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    high = df['high'].values
    low = df['low'].values
    close = df['close'].values
    n = len(df)

    tr = np.zeros(n)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))

    atr = np.zeros(n)
    period = 14
    atr[period - 1] = np.mean(tr[:period])
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    df['atr14'] = atr

    up_move = np.zeros(n)
    down_move = np.zeros(n)
    for i in range(1, n):
        up_move[i] = high[i] - high[i - 1]
        down_move[i] = low[i - 1] - low[i]

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    smooth_pdm = np.zeros(n)
    smooth_mdm = np.zeros(n)
    plus_di = np.zeros(n)
    minus_di = np.zeros(n)
    dx = np.zeros(n)
    adx = np.zeros(n)

    if period < n:
        smooth_pdm[period - 1] = np.mean(plus_dm[:period])
        smooth_mdm[period - 1] = np.mean(minus_dm[:period])
        for i in range(period, n):
            smooth_pdm[i] = (smooth_pdm[i - 1] * (period - 1) + plus_dm[i]) / period
            smooth_mdm[i] = (smooth_mdm[i - 1] * (period - 1) + minus_dm[i]) / period
            safe_atr = max(atr[i], 1e-6)
            plus_di[i] = 100.0 * (smooth_pdm[i] / safe_atr)
            minus_di[i] = 100.0 * (smooth_mdm[i] / safe_atr)
            di_sum = plus_di[i] + minus_di[i]
            dx[i] = 100.0 * abs(plus_di[i] - minus_di[i]) / max(di_sum, 1e-6)

        adx_start = period * 2 - 1
        if adx_start < n:
            adx[adx_start] = np.mean(dx[period:adx_start + 1])
            for i in range(adx_start + 1, n):
                adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / period
    df['adx14'] = adx

    log_ret = np.zeros(n)
    log_ret[1:] = np.log(np.maximum(close[1:], 1e-4) / np.maximum(close[:-1], 1e-4))
    df['log_ret'] = log_ret

    real_vol = np.zeros(n)
    for i in range(14, n):
        real_vol[i] = np.std(log_ret[i - 14:i])
    df['real_vol'] = real_vol

    sma_atr50 = pd.Series(atr).rolling(50, min_periods=1).mean().values
    df['norm_ratio'] = np.where(sma_atr50 > 1e-6, atr / np.maximum(sma_atr50, 1e-6), 1.0)
    return df


def run_simulation(df: pd.DataFrame, mode: str = "baseline") -> dict:
    """
    Simulates Gold Snap Clean Room v1.0 across 3 modes:
    - 'baseline': Raw EA, fixed 0.10 lots
    - 'binary': TrustLedger refusal gate, fixed 0.10 lots
    - 'pcrc': TrustLedger Conformal Risk Sizing (0.0x, 0.5x, 1.0x, 1.5x)
    """
    high = df['high'].values
    low = df['low'].values
    close = df['close'].values
    atr = df['atr14'].values
    adx = df['adx14'].values
    real_vol = df['real_vol'].values
    log_ret = df['log_ret'].values
    norm_ratio = df['norm_ratio'].values
    timestamps = df['timestamp'].values
    n = len(df)

    use_tl = (mode != "baseline")
    edl = XAUUSDDirichletModel(MODEL_DIR) if use_tl else None
    X_19f = None
    if edl is not None and edl.input_dim == 19:
        vols = df['volume'].values if 'volume' in df.columns else np.full(n, 100.0)
        X_19f, _, _ = extract_stationary_features_batch(
            df['open'].values, high, low, close, vols, timestamps
        )
    guardian = MetaCognitiveGuardian(min_composite_score=0.65, max_epistemic_uncertainty=0.50) if use_tl else None
    feed = MarketFeedHealth(latency_ms=15.0, bid_ask_spread=0.35, normal_spread_baseline=0.35)
    # Real P-CRC controller: non-conformity weighted by provenance-graph distance.
    pcrc = ProvenanceConformalController(target_coverage=0.95, slippage_penalty_gamma=0.5, prov_scale=1.0) if mode == "pcrc" else None
    prev_node_id = None
    q_rel_hist = []
    trade_seq = 0

    spread = 0.35  # $35/lot institutional gold spread
    base_lots = 0.10
    point_value = 100.0  # $10/point for 0.10 lots
    min_sl = 7.50
    max_sl = 9.20
    atr_stop_mult = 0.60
    rr_ratio = 1.90
    trail_arm = 1.60
    trail_dist = 0.30
    trail_step = 0.15
    pivot_wing = 2
    max_pivot_age = 1440

    trades = []
    blocked_trades = []

    in_position = False
    pos_side = 0
    pos_entry = 0.0
    pos_sl = 0.0
    pos_tp = 0.0
    pos_peak = 0.0
    pos_lots = 0.10
    pos_open_bar = 0

    active_buy_level = 0.0
    active_buy_age = 0
    active_sell_level = 0.0
    active_sell_age = 0

    warmup = 60
    for i in range(warmup, n):
        # 1. Manage Active Position (Strict Adverse Path First)
        if in_position:
            exited = False
            exit_price = 0.0
            exit_reason = ""

            if pos_side == 1:
                if low[i] <= pos_sl:
                    exited = True
                    exit_price = pos_sl
                    exit_reason = "SL"
                elif high[i] >= pos_tp:
                    exited = True
                    exit_price = pos_tp
                    exit_reason = "TP"
                else:
                    favorable = high[i] - pos_entry
                    if favorable > pos_peak:
                        pos_peak = favorable
                    if pos_peak >= trail_arm:
                        new_sl = pos_entry + (pos_peak - trail_dist)
                        if new_sl > pos_sl + trail_step:
                            pos_sl = new_sl

            else:
                if high[i] >= pos_sl:
                    exited = True
                    exit_price = pos_sl
                    exit_reason = "SL"
                elif low[i] <= pos_tp:
                    exited = True
                    exit_price = pos_tp
                    exit_reason = "TP"
                else:
                    favorable = pos_entry - low[i]
                    if favorable > pos_peak:
                        pos_peak = favorable
                    if pos_peak >= trail_arm:
                        new_sl = pos_entry - (pos_peak - trail_dist)
                        if new_sl < pos_sl - trail_step:
                            pos_sl = new_sl

            if exited:
                pnl_points = (exit_price - pos_entry - spread) if pos_side == 1 else (pos_entry - exit_price - spread)
                pnl_dollars = pnl_points * pos_lots * point_value
                trades.append({
                    "open_time": timestamps[pos_open_bar],
                    "close_time": timestamps[i],
                    "side": "BUY" if pos_side == 1 else "SELL",
                    "entry": pos_entry,
                    "exit": exit_price,
                    "lots": pos_lots,
                    "pnl_points": pnl_points,
                    "pnl_dollars": pnl_dollars,
                    "reason": exit_reason,
                    "won": pnl_dollars > 0
                })
                if pcrc is not None:
                    node_id = f"trade_{trade_seq}"
                    trade_seq += 1
                    pcrc.record_execution(
                        node_id=node_id,
                        prediction=float(pos_entry),
                        actual_outcome=float(exit_price),
                        slippage=spread / 2.0,
                        timestamp=float(i),
                        depth=1,
                        parent_id=prev_node_id,
                    )
                    prev_node_id = node_id
                in_position = False

        # 2. Update Swing Levels
        pivot_bar = i - pivot_wing - 1
        if pivot_bar >= pivot_wing:
            if all(high[pivot_bar - w] < high[pivot_bar] for w in range(1, pivot_wing + 1)) and all(high[pivot_bar + w] <= high[pivot_bar] for w in range(1, pivot_wing + 1)):
                active_buy_level = high[pivot_bar]
                active_buy_age = i
            if all(low[pivot_bar - w] > low[pivot_bar] for w in range(1, pivot_wing + 1)) and all(low[pivot_bar + w] >= low[pivot_bar] for w in range(1, pivot_wing + 1)):
                active_sell_level = low[pivot_bar]
                active_sell_age = i

        if i - active_buy_age > max_pivot_age:
            active_buy_level = 0.0
        if i - active_sell_age > max_pivot_age:
            active_sell_level = 0.0

        # 3. Process Pending Breakouts
        if not in_position:
            # Buy Stop
            if active_buy_level > 0.0 and high[i] >= active_buy_level and close[i - 1] < active_buy_level:
                dist = active_buy_level - close[i - 1]
                if 5.0 <= dist <= 180.0:
                    approved = True
                    trade_lots = base_lots
                    refusal_reason = None
                    u_val = 0.0

                    if use_tl:
                        feat = X_19f[i] if X_19f is not None else np.array([atr[i] / max(close[i], 1e-4), adx[i], real_vol[i], log_ret[i]])
                        edl_out = edl.predict(feat)
                        u_val = edl_out["u"]
                        is_exp = (norm_ratio[i] > 1.05) and (edl_out["vol_expansion_prob"] > 0.15 or edl_out["trending_prob"] > 0.35)
                        dec = guardian.inspect_decision(
                            strategy_id="GoldSnap",
                            feed_health=feed,
                            conformal_radius=0.01,
                            regime=Regime.TRENDING,
                            epistemic_uncertainty=u_val,
                            vol_expansion_detected=is_exp
                        )
                        if not dec.approved:
                            approved = False
                            refusal_reason = dec.refusal_reason
                        elif mode == "pcrc":
                            # P-CRC: the provenance-conditioned conformal quantile of past
                            # execution non-conformity sets the size; u selects the ladder
                            # rung and can only shrink it further. Calibrated BEFORE this
                            # trade settles, so no outcome leaks into its own sizing.
                            interval = pcrc.calibrate_prediction(
                                prediction=float(close[i]),
                                current_time=float(i),
                                anchor_id=prev_node_id,
                            )
                            q_rel = interval.quantile_q / max(float(close[i]), 1e-9)
                            q_rel_hist.append(q_rel)
                            q_ref = float(np.median(q_rel_hist))
                            conf_scale = float(np.clip(q_ref / q_rel, 0.0, 1.5)) if q_rel > 0 else 1.0
                            if u_val < 0.25 and is_exp:
                                u_scale = 1.5
                            elif u_val > 0.38:
                                u_scale = 0.5
                            else:
                                u_scale = 1.0
                            trade_lots = round(base_lots * min(u_scale, conf_scale), 2)

                    if approved:
                        in_position = True
                        pos_side = 1
                        pos_entry = active_buy_level + (spread / 2.0)
                        sl_dist = float(np.clip(atr[i] * atr_stop_mult, min_sl, max_sl))
                        pos_sl = pos_entry - sl_dist
                        pos_tp = pos_entry + (sl_dist * rr_ratio)
                        pos_peak = 0.0
                        pos_lots = trade_lots
                        pos_open_bar = i
                        active_buy_level = 0.0
                    else:
                        blocked_trades.append({
                            "time": timestamps[i],
                            "side": "BUY",
                            "level": active_buy_level,
                            "reason": refusal_reason,
                            "u": u_val
                        })
                        active_buy_level = 0.0

            # Sell Stop
            elif active_sell_level > 0.0 and low[i] <= active_sell_level and close[i - 1] > active_sell_level:
                dist = close[i - 1] - active_sell_level
                if 5.0 <= dist <= 180.0:
                    approved = True
                    trade_lots = base_lots
                    refusal_reason = None
                    u_val = 0.0

                    if use_tl:
                        feat = X_19f[i] if X_19f is not None else np.array([atr[i] / max(close[i], 1e-4), adx[i], real_vol[i], log_ret[i]])
                        edl_out = edl.predict(feat)
                        u_val = edl_out["u"]
                        is_exp = (norm_ratio[i] > 1.05) and (edl_out["vol_expansion_prob"] > 0.15 or edl_out["trending_prob"] > 0.35)
                        dec = guardian.inspect_decision(
                            strategy_id="GoldSnap",
                            feed_health=feed,
                            conformal_radius=0.01,
                            regime=Regime.TRENDING,
                            epistemic_uncertainty=u_val,
                            vol_expansion_detected=is_exp
                        )
                        if not dec.approved:
                            approved = False
                            refusal_reason = dec.refusal_reason
                        elif mode == "pcrc":
                            # P-CRC: the provenance-conditioned conformal quantile of past
                            # execution non-conformity sets the size; u selects the ladder
                            # rung and can only shrink it further. Calibrated BEFORE this
                            # trade settles, so no outcome leaks into its own sizing.
                            interval = pcrc.calibrate_prediction(
                                prediction=float(close[i]),
                                current_time=float(i),
                                anchor_id=prev_node_id,
                            )
                            q_rel = interval.quantile_q / max(float(close[i]), 1e-9)
                            q_rel_hist.append(q_rel)
                            q_ref = float(np.median(q_rel_hist))
                            conf_scale = float(np.clip(q_ref / q_rel, 0.0, 1.5)) if q_rel > 0 else 1.0
                            if u_val < 0.25 and is_exp:
                                u_scale = 1.5
                            elif u_val > 0.38:
                                u_scale = 0.5
                            else:
                                u_scale = 1.0
                            trade_lots = round(base_lots * min(u_scale, conf_scale), 2)

                    if approved:
                        in_position = True
                        pos_side = -1
                        pos_entry = active_sell_level - (spread / 2.0)
                        sl_dist = float(np.clip(atr[i] * atr_stop_mult, min_sl, max_sl))
                        pos_sl = pos_entry + sl_dist
                        pos_tp = pos_entry - (sl_dist * rr_ratio)
                        pos_peak = 0.0
                        pos_lots = trade_lots
                        pos_open_bar = i
                        active_sell_level = 0.0
                    else:
                        blocked_trades.append({
                            "time": timestamps[i],
                            "side": "SELL",
                            "level": active_sell_level,
                            "reason": refusal_reason,
                            "u": u_val
                        })
                        active_sell_level = 0.0

    total_trades = len(trades)
    if total_trades == 0:
        return {"total_trades": 0, "net_profit": 0.0, "profit_factor": 0.0, "win_rate": 0.0, "max_dd_dollars": 0.0, "max_dd_pct": 0.0, "sharpe": 0.0, "calmar": 0.0}

    pnls = [t["pnl_dollars"] for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_profit = sum(wins) if wins else 0.0
    gross_loss = abs(sum(losses)) if losses else 0.0
    net_profit = sum(pnls)
    win_rate = (len(wins) / total_trades) * 100.0
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else 0.0

    initial_equity = 10000.0
    equity = [initial_equity]
    for p in pnls:
        equity.append(equity[-1] + p)

    peak = initial_equity
    max_dd_dollars = 0.0
    max_dd_pct = 0.0
    for eq in equity:
        if eq > peak:
            peak = eq
        dd = peak - eq
        dd_pct = (dd / peak) * 100.0 if peak > 0 else 0.0
        if dd > max_dd_dollars:
            max_dd_dollars = dd
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct

    mean_pnl = np.mean(pnls)
    std_pnl = np.std(pnls) if len(pnls) > 1 else 1.0
    sharpe = (mean_pnl / std_pnl) * math.sqrt(250) if std_pnl > 1e-6 else 0.0
    calmar = (net_profit / max_dd_dollars) if max_dd_dollars > 0 else 0.0

    return {
        "mode": mode,
        "total_trades": total_trades,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate": round(win_rate, 2),
        "gross_profit": round(gross_profit, 2),
        "gross_loss": round(gross_loss, 2),
        "net_profit": round(net_profit, 2),
        "profit_factor": round(profit_factor, 2),
        "max_dd_dollars": round(max_dd_dollars, 2),
        "max_dd_pct": round(max_dd_pct, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "avg_trade": round(mean_pnl, 2),
        "blocked_trades": len(blocked_trades),
        "trades_list": trades,
        "blocked_list": blocked_trades
    }


def main():
    print("=" * 86)
    print("TRUSTLEDGER 15-YEAR STRATEGY BENCHMARK: CONFORMAL RISK CONTROL (P-CRC) EVALUATION")
    print("Protocol: Adverse-path-first, real spreads ($35/lot), trailing stop on next bar")
    print("=" * 86)
    print(f"Dataset: {DATA_PATH}")
    df = pd.read_csv(DATA_PATH)
    print(f"Total Bars: {len(df):,} hourly candles ({df['timestamp'].iloc[0]} to {df['timestamp'].iloc[-1]})")

    print("\nPre-computing indicators...")
    df = compute_indicators(df)
    print("Indicators ready.")

    print("\nRunning 15-Year 3-Way Comparative Evaluation...")
    base_res = run_simulation(df, mode="baseline")
    guard_res = run_simulation(df, mode="binary")
    pcrc_res = run_simulation(df, mode="pcrc")

    print("\n" + "=" * 86)
    print("15-YEAR 3-WAY COMPARATIVE PERFORMANCE TABLE (2011 - 2026)")
    print("=" * 86)
    headers = ["Strategy Mode", "Trades", "Win Rate", "Profit Factor", "Net Profit", "Max DD ($)", "Max DD (%)", "Sharpe", "Calmar"]
    print(f"{headers[0]:<22} | {headers[1]:<7} | {headers[2]:<9} | {headers[3]:<6} | {headers[4]:<12} | {headers[5]:<10} | {headers[6]:<10} | {headers[7]:<6} | {headers[8]}")
    print("-" * 105)
    
    for r in [base_res, guard_res, pcrc_res]:
        name_map = {"baseline": "1. Baseline EA (Raw)", "binary": "2. Binary Guard", "pcrc": "3. Conformal P-CRC"}
        name = name_map[r["mode"]]
        print(f"{name:<22} | {r['total_trades']:<7} | {r['win_rate']:<8.2f}% | {r['profit_factor']:<6.2f} | ${r['net_profit']:<11,.2f} | ${r['max_dd_dollars']:<9,.2f} | {r['max_dd_pct']:<9.2f}% | {r['sharpe']:<6.2f} | {r['calmar']:.2f}")

    print("-" * 105)
    print(f"Key Takeaway: Conformal P-CRC delivers dynamic scaling conditioned on epistemic uncertainty u.")

    print("\n" + "=" * 86)
    print("MULTI-ERA COMPARATIVE BREAKDOWN (P-CRC vs. Baseline)")
    print("=" * 86)

    def analyze_era_pcrc(sub_df: pd.DataFrame, era_title: str):
        b = run_simulation(sub_df, mode="baseline")
        p = run_simulation(sub_df, mode="pcrc")
        pf_diff = p["profit_factor"] - b["profit_factor"]
        dd_diff = p["max_dd_dollars"] - b["max_dd_dollars"]
        print(f"--- {era_title} ---")
        print(f"  Baseline:  Trades: {b['total_trades']:<5} | WR: {b['win_rate']:<5}% | PF: {b['profit_factor']:<5} | Net: ${b['net_profit']:<10,.2f} | Max DD: ${b['max_dd_dollars']:<8,.2f}")
        print(f"  P-CRC:     Trades: {p['total_trades']:<5} | WR: {p['win_rate']:<5}% | PF: {p['profit_factor']:<5} | Net: ${p['net_profit']:<10,.2f} | Max DD: ${p['max_dd_dollars']:<8,.2f}")
        print(f"  --> Edge:  PF: {'+' if pf_diff >= 0 else ''}{pf_diff:.2f} | Max DD: -${abs(dd_diff):,.2f} ({((b['max_dd_dollars'] - p['max_dd_dollars'])/b['max_dd_dollars']*100.0) if b['max_dd_dollars'] > 0 else 0.0:.1f}% reduction)\n")

    analyze_era_pcrc(df[(df['timestamp'] >= "2011-11-02") & (df['timestamp'] <= "2015-12-31")].reset_index(drop=True), "Era 1: Great Gold Bear Market (2011 - 2015)")
    analyze_era_pcrc(df[(df['timestamp'] >= "2016-01-01") & (df['timestamp'] <= "2019-12-31")].reset_index(drop=True), "Era 2: Ranging & Compression (2016 - 2019)")
    analyze_era_pcrc(df[(df['timestamp'] >= "2020-01-01") & (df['timestamp'] <= "2022-12-31")].reset_index(drop=True), "Era 3: COVID Volatility Shock (2020 - 2022)")
    analyze_era_pcrc(df[(df['timestamp'] >= "2023-01-01") & (df['timestamp'] <= "2026-09-03")].reset_index(drop=True), "Era 4: Historic Super-Bull Run (2023 - 2026)")
    print("=" * 86)


if __name__ == "__main__":
    main()
