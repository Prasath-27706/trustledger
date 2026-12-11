#!/usr/bin/env python3
"""
E15 - Corruption-injection arm for the refusal stack.

Question this answers
---------------------
E13/E14 originally measured feed-guard behaviour on benign XAUUSD. This script
injects feed corruption over fixed, deterministic episodes and asks which rule
actually reduces the loss:

    stale    -> feed_stale = True           (Guardian hard rule)
    latency  -> latency_ms = 2500           (> MAX_LATENCY_MS -> stale)
    spread   -> spread_mult = 5.0           (S_feed collapse)
    conflict -> evidence_conflict = True    (rule/momentum forced apart)

A trade whose ENTRY bar falls inside an episode is charged `severity` dollars
of extra adverse fill (wider spread, worse price on a stale quote). Severity is
swept over 0 / 25 / 50 / 100 dollars because the true cost of a corrupted fill
is not knowable from this sample; a conclusion that only holds at one severity
is not a conclusion. Severity 0 therefore measures the PREMIUM (profit forgone
by refusing during episodes) and the high severities measure the BENEFIT.

Arms compared on identical bars and identical trades
----------------------------------------------------
    baseline      take every trade
    hard_feed     refuse only on STALE_MARKET_FEED (stale / latency)
    score_guard   refuse whenever m_t < 0.65 (the deployed hard score rule)
    feed_gate     non-predictive Guardian/feed verdict (ignores PREDICTIVE_RISK_EXCEEDED)
    k_breaker@T   refuse whenever conflict_k >= T   (T = 0.70 .. 0.90)
    deployed      the chain's full verdict (gate_approved: Guardian + PREDICTIVE_RISK_EXCEEDED)
    sizing_only   no refusals, walk-forward isotonic multipliers (OnlineBayesMeta -> meta_sizer)
    risk_budget@B refuse only when the conformal half-width (ATR) TIMES the size
                  we would take exceeds B ATR -- bookkeeping on a calibrated
                  quantity instead of a forecast of the outcome (E17)
    feed_sized@p  never refuse; when the Guardian/feed gate would refuse, take
                  the trade at p x ladder size -- continuous feed-corruption attenuation

Every arm also reports `break_even`: the corruption severity above which it
beats the reference arm (take-all, and the isotonic ladder). A rule that never
crosses within the swept range is reported as None, not as a win.

Run
---
    cd trustledger_repo_skeleton/trustledger
    python3 research_suite/e15_corruption_arm.py

Writes reports/e15_corruption_arm.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine.mechanism_pipeline import MechanismChain                  # noqa: E402
from research_suite.e13_risk_coverage import equity_stats             # noqa: E402
from research_suite.gold_snap_benchmark import (                      # noqa: E402
    DATA_PATH,
    compute_indicators,
    run_simulation,
)
from state.replay_state import OHLCVBar                               # noqa: E402

SPREAD = 0.35                 # same institutional gold spread as E13
SEED = 20261208
CORRUPTION_FRACTION = 0.08    # share of all bars covered by episodes
EPISODE_BARS = 24             # one trading day per episode
SEVERITIES = (0.0, 25.0, 50.0, 100.0)
K_THRESHOLDS = (0.70, 0.80, 0.85, 0.90)
# E17 candidates. The budget is in ATR units (measured `atr_radius`: p50 1.72,
# p90 2.38, max 4.30), so 1.5 / 2.5 / 3.5 bracket the observed distribution
# instead of inventing an absolute dollar number.
RISK_BUDGETS = (1.5, 2.5, 3.5)
FEED_PENALTIES = (0.25, 0.50, 0.75)
SCORE_GUARD = 0.65            # the deployed min_composite_score
REPORT_PATH = PROJECT_ROOT / "reports" / "e15_corruption_arm.json"

NOMINAL = {"feed_stale": False, "latency_ms": 0.0,
           "spread_mult": 1.0, "evidence_conflict": False}

CORRUPTIONS = {
    "stale":    {"feed_stale": True,  "latency_ms": 0.0,
                 "spread_mult": 1.0,   "evidence_conflict": False},
    "latency":  {"feed_stale": False, "latency_ms": 2500.0,
                 "spread_mult": 1.0,   "evidence_conflict": False},
    "spread":   {"feed_stale": False, "latency_ms": 0.0,
                 "spread_mult": 5.0,   "evidence_conflict": False},
    "conflict": {"feed_stale": False, "latency_ms": 0.0,
                 "spread_mult": 1.0,   "evidence_conflict": True},
}


# ---------------------------------------------------------------------------
# Episode construction
# ---------------------------------------------------------------------------
def build_episodes(n_bars: int, warmup: int = 60) -> set[int]:
    """Deterministic contiguous episodes covering CORRUPTION_FRACTION of bars.

    Fixed seed and a fixed count, so every corruption type and every arm sees
    exactly the same bar indices -- the comparison is paired, not two samples.
    """
    span = n_bars - warmup
    n_episodes = max(1, int(round(span * CORRUPTION_FRACTION / EPISODE_BARS)))
    rng = np.random.default_rng(SEED)
    starts = rng.choice(span - EPISODE_BARS, size=n_episodes, replace=False)
    idx: set[int] = set()
    for s in starts:
        base = warmup + int(s)
        idx.update(range(base, min(n_bars, base + EPISODE_BARS)))
    return idx


# ---------------------------------------------------------------------------
# One chain pass under one corruption type
# ---------------------------------------------------------------------------
def run_pass(df: pd.DataFrame, trades: list[dict], corrupted: set[int],
             knob: dict) -> list[dict]:
    """Step the full chain bar-by-bar, toggling the scenario per bar.

    Records one row per baseline entry bar carrying both the chain's verdict
    under corruption and the trade outcome the chain cannot see.
    """
    by_time = {str(t["open_time"]): t for t in trades}
    by_close: dict[str, list[dict]] = {}
    for t in trades:
        by_close.setdefault(str(t["close_time"]), []).append(t)
    entry_meta: dict[str, tuple[float | None, list[float] | None, float | None]] = {}

    chain = MechanismChain(symbol="XAUUSD.m", timeframe="1H")
    records: list[dict] = []
    for i, row in enumerate(df.itertuples(index=False)):
        ts = str(row.timestamp)
        active = i in corrupted
        chain.set_scenario(**(knob if active else NOMINAL))
        bar = OHLCVBar(timestamp=ts, open=float(row.open), high=float(row.high),
                       low=float(row.low), close=float(row.close),
                       volume=float(getattr(row, "volume", 100.0)),
                       symbol="XAUUSD.m")
        snap = chain.evaluate(bar, spread=SPREAD)
        for closed in by_close.get(ts, ()):
            meta_rec = entry_meta.get(str(closed["open_time"]))
            if meta_rec is not None:
                u_entry, feat_entry, risk_entry = meta_rec
                chain.record_trade_outcome(
                    u_entry,
                    float(closed["pnl_dollars"]) <= 0.0,
                    entry_features=feat_entry,
                    risk_score=risk_entry,
                )
        trade = by_time.get(ts)
        if trade is None:
            continue
        u_val = float(snap["epistemic_u"]) if snap.get("epistemic_u") is not None else None
        mf_val = snap.get("meta_features")
        rk_val = float(snap["meta_risk_ucb"]) if snap.get("meta_risk_ucb") is not None else None
        if u_val is not None or mf_val is not None or rk_val is not None:
            entry_meta[ts] = (u_val, mf_val, rk_val)
        records.append({
            "timestamp": ts,
            "pnl": float(trade["pnl_dollars"]),
            "won": bool(trade["won"]),
            "affected": bool(active),
            "gate_approved": bool(snap.get("gate_approved", True)),
            "feed_gate_approved": bool(
                snap.get("gate_approved", True)
                or snap.get("refusal_reason") == "PREDICTIVE_RISK_EXCEEDED"
            ),
            "predictive_risk_refused": bool(snap.get("predictive_risk_refused", False)),
            "refusal_reason": snap.get("refusal_reason"),
            "m_t": float(snap.get("m_t") or 0.0),
            "conflict_k": float(snap.get("conflict_k") or 0.0),
            "refusal_mass": float(snap.get("refusal_mass") or 0.0),
            "epistemic_u": float(snap.get("epistemic_u") or 0.0),
            "size_scale": float(snap.get("size_scale", 1.0)),
            # Calibrated error bar, both units. `quantile_q` is in price units,
            # `atr_radius` is the same half-width measured in ATR -- the unit
            # E14 added so a ceiling can be chosen from data per instrument.
            "q_rel": float(snap.get("quantile_q") or 0.0) / max(float(row.close), 1e-12),
            "atr_radius": float(snap.get("atr_radius") or 0.0),
        })
        if i % 10000 == 0:
            print(f"    bar {i:,} -> {len(records)} entries", flush=True)
    return records


# ---------------------------------------------------------------------------
# Arms
# ---------------------------------------------------------------------------
def arm_keeps(records: list[dict], arm: str, kthr: float | None = None) -> list[bool]:
    """True = the arm takes this entry."""
    if arm in ("baseline", "sizing_only", "feed_sized"):
        return [True] * len(records)
    if arm == "hard_feed":
        return [not (not r["gate_approved"] and r["refusal_reason"] == "STALE_MARKET_FEED")
                for r in records]
    if arm == "score_guard":
        return [r["m_t"] >= SCORE_GUARD for r in records]
    if arm == "feed_gate":
        return [r["feed_gate_approved"] for r in records]
    if arm == "deployed":
        return [r["gate_approved"] for r in records]
    if arm == "k_breaker":
        assert kthr is not None
        return [r["conflict_k"] < kthr for r in records]
    if arm == "risk_budget":
        assert kthr is not None
        # Keep when the guaranteed error bar at the size we would actually take
        # fits inside the budget. Note this is a function of size_scale, so a
        # wide interval only refuses when the book would be large -- which is
        # the difference between this and the inert absolute radius cut.
        return [(r["atr_radius"] * max(r["size_scale"], 0.0)) <= kthr
                for r in records]
    raise ValueError(arm)


def arm_scale(records: list[dict], arm: str, param: float = 1.0) -> list[float]:
    """Per-entry size multiplier for an arm (1.0 = full size)."""
    if arm == "sizing_only":
        return [r["size_scale"] for r in records]
    if arm == "feed_sized":
        # Continuous form of the feed/Guardian refusal: instead of dropping the
        # trade when the Guardian/feed gate says no, take it at `param` of
        # ladder size.
        return [r["size_scale"] * (param if not r["feed_gate_approved"] else 1.0)
                for r in records]
    return [1.0] * len(records)


def evaluate_arm(records: list[dict], keeps: list[bool], severity: float,
                 mults: list[float] | None = None) -> dict:
    """Net P&L for one arm at one corruption severity.

    A refused entry is not taken at all (no fill, no corruption cost). A taken
    entry pays `severity` if its decision bar is inside an episode.
    """
    pnls: list[float] = []
    taken_affected = refused_affected = taken_benign = refused_benign = 0
    for i, (r, keep) in enumerate(zip(records, keeps)):
        if not keep:
            if r["affected"]:
                refused_affected += 1
            else:
                refused_benign += 1
            continue
        mult = mults[i] if mults is not None else 1.0
        cost = severity if r["affected"] else 0.0
        pnls.append((r["pnl"] - cost) * mult)
        if r["affected"]:
            taken_affected += 1
        else:
            taken_benign += 1
    stats = equity_stats(pnls)
    stats.update({
        "taken_affected": taken_affected,
        "refused_affected": refused_affected,
        "taken_benign": taken_benign,
        "refused_benign": refused_benign,
    })
    return stats


def break_even(arm_row: dict, ref_row: dict, severities=SEVERITIES) -> float | None:
    """Severity at which an arm's net equals the reference arm's net.

    Linear interpolation between swept severities. `0.0` means the arm is
    ALREADY ahead of the reference at zero severity (no premium to repay at
    all); None means it never catches the reference inside the swept range --
    i.e. the rule is a pure premium on this corruption model.
    """
    prev: tuple[float, float] | None = None
    for sev in severities:
        key = f"{sev:.0f}"
        d = arm_row["severity"][key]["net"] - ref_row["severity"][key]["net"]
        if prev is None:
            if d > 0.0:
                return 0.0
        else:
            s0, d0 = prev
            if d0 == 0.0:
                return round(s0, 2)
            if (d0 < 0.0 <= d) or (d0 > 0.0 >= d):
                return round(s0 + (d0 / (d0 - d)) * (sev - s0), 2)
        prev = (sev, d)
    return None


def affected_quality(records: list[dict], keeps: list[bool]) -> dict:
    """Mean realised P&L of the affected entries an arm refuses vs takes.

    This is the selectivity check: a rule that helps should refuse the WORSE
    affected trades. If refused < taken, the rule is anti-selective.
    """
    ref = [r["pnl"] for r, k in zip(records, keeps) if r["affected"] and not k]
    take = [r["pnl"] for r, k in zip(records, keeps) if r["affected"] and k]
    def m(v):
        return round(float(sum(v)) / len(v), 2) if v else None
    return {"refused_n": len(ref), "refused_mean": m(ref),
            "taken_n": len(take), "taken_mean": m(take)}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="E15 corruption-injection arm")
    ap.add_argument("--types", nargs="*", default=list(CORRUPTIONS),
                    choices=list(CORRUPTIONS), help="corruption types to run")
    args = ap.parse_args()

    print("=" * 92)
    print("E15 - CORRUPTION-INJECTION ARM (does the refusal stack reduce loss?)")
    print("=" * 92)
    df = pd.read_csv(DATA_PATH)
    df = compute_indicators(df)
    print(f"Data: {DATA_PATH}  ({len(df):,} bars)", flush=True)

    print("Running baseline EA for the trade ground truth...", flush=True)
    baseline = run_simulation(df, mode="baseline")
    trades = baseline["trades_list"]
    pnls = [float(t["pnl_dollars"]) for t in trades]
    clean = equity_stats(pnls)
    print(f"  {len(trades)} trades / ${baseline['net_profit']:,.2f} / "
          f"PF {baseline['profit_factor']:.3f}", flush=True)

    corrupted = build_episodes(len(df))
    print(f"Episodes: {CORRUPTION_FRACTION:.0%} of bars ({len(corrupted):,} bars, "
          f"{EPISODE_BARS}-bar blocks, seed {SEED})", flush=True)

    report: dict = {
        "data": str(DATA_PATH),
        "bars": int(len(df)),
        "episodes": {"fraction": CORRUPTION_FRACTION, "bars": len(corrupted),
                     "block": EPISODE_BARS, "seed": SEED},
        "severities": list(SEVERITIES),
        "k_thresholds": list(K_THRESHOLDS),
        "risk_budgets_atr": list(RISK_BUDGETS),
        "feed_penalties": list(FEED_PENALTIES),
        "clean_baseline": clean,
        "types": {},
    }

    for ctype in args.types:
        knob = CORRUPTIONS[ctype]
        print(f"\n--- corruption type: {ctype} {knob}", flush=True)
        records = run_pass(df, trades, corrupted, knob)
        n_aff_entry = sum(1 for r in records if r["affected"])
        print(f"  entries: {len(records)} total, {n_aff_entry} inside episodes",
              flush=True)

        arms = ["baseline", "hard_feed", "score_guard", "feed_gate", "deployed", "sizing_only"]
        keeps = {a: arm_keeps(records, a) for a in arms}
        mults: dict[str, list[float] | None] = {a: None for a in arms}
        mults["sizing_only"] = arm_scale(records, "sizing_only")
        for kt in K_THRESHOLDS:
            keeps[f"k_breaker_{kt:.2f}"] = arm_keeps(records, "k_breaker", kt)
            mults[f"k_breaker_{kt:.2f}"] = None
        for b in RISK_BUDGETS:
            name = f"risk_budget_{b:.1f}atr"
            keeps[name] = arm_keeps(records, "risk_budget", b)
            mults[name] = None
        for p in FEED_PENALTIES:
            name = f"feed_sized_{p:.2f}"
            keeps[name] = arm_keeps(records, "feed_sized")
            mults[name] = arm_scale(records, "feed_sized", p)

        table: dict = {}
        for name, keep in keeps.items():
            row = {"severity": {}}
            for sev in SEVERITIES:
                st = evaluate_arm(records, keep, sev, mults[name])
                row["severity"][f"{sev:.0f}"] = {
                    "net": st["net"], "pf": st["pf"],
                    "max_dd_dollars": st["max_dd_dollars"], "n": st["n"],
                    "taken_affected": st["taken_affected"],
                    "refused_affected": st["refused_affected"],
                    "refused_benign": st["refused_benign"],
                }
            row["selectivity"] = affected_quality(records, keep)
            table[name] = row

        print(f"  {'arm':<18} " + " ".join(f"{'$'+format(s, '.0f'):>12}" for s in SEVERITIES))
        print("  " + "-" * 78)
        for name, row in table.items():
            cells = " ".join(f"{row['severity'][f'{s:.0f}']['net']:>12,.0f}"
                             for s in SEVERITIES)
            print(f"  {name:<18} {cells}")
        print(f"  {'arm':<18} {'ref/aff':>9} {'mean refused':>13} {'mean taken':>11} "
              f"{'refused benign':>15}")
        print("  " + "-" * 68)
        for name, row in table.items():
            sel = row["selectivity"]
            print(f"  {name:<18} {sel['refused_n']:>9} "
                  f"{str(sel['refused_mean']):>13} {str(sel['taken_mean']):>11} "
                  f"{row['severity']['0']['refused_benign']:>15}")

        # Break-even is the honest summary: money is only made above it.
        for name, row in table.items():
            row["break_even_vs_take_all"] = break_even(row, table["baseline"])
            row["break_even_vs_sizing"] = break_even(row, table["sizing_only"])
        print(f"\n  {'arm':<18} {'vs take-all':>12} {'vs sizing':>12} "
              f"{'benign refused':>15}")
        print("  " + "-" * 62)
        for name, row in table.items():
            def fmt(v: float | None) -> str:
                if v is None:
                    return "never"
                if v == 0.0:
                    return "ahead at $0"
                return "$" + format(v, ".2f")
            print(f"  {name:<18} {fmt(row['break_even_vs_take_all']):>12} "
                  f"{fmt(row['break_even_vs_sizing']):>12} "
                  f"{row['severity']['0']['refused_benign']:>15}")

        report["types"][ctype] = {
            "entries": len(records),
            "entries_in_episodes": n_aff_entry,
            "arms": table,
        }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT_PATH, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nWrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
