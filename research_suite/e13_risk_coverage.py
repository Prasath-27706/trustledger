#!/usr/bin/env python3
"""
E13 - Risk-coverage harness for the TrustLedger refusal stack.

Purpose
-------
Every refusal rule in the chain answers the same question: "which trades should
I decline?"  A rule can only be judged by *what it keeps*.  This harness turns
each rule into a ranking and measures the two things selective prediction cares
about:

    coverage        fraction of the 1,895 baseline entries that are kept
    selective risk  loss rate (pnl <= 0) among the kept entries
    selective edge  mean pnl among the kept entries

and summarises the whole curve as AURC (lower is better).  Two controls bracket
the result:

    random   expected risk at every coverage = population risk (flat curve)
    oracle   keeps the best trades first; the lowest AURC any rule can reach

A rule that sits on the random line at every coverage carries no information
about loss, whatever its threshold does.  That is the test the individual
threshold sweeps in E6/E7/E9 never applied.

Scores (higher = refused first)
-------------------------------
    refusal_mass    fused R-EECR refusal mass (chain gate uses >= 0.6)
    vol_expansion   -p_expand           (chain gate uses p_expand < 0.43)
    conformal_q     quantile_q / price  (chain gate used > 0.02, now 0.05)
    epistemic_u     EDL epistemic uncertainty (sizing rung uses u > 0.38)
    m_t             -composite score    (the only live gate: m_t < 0.65)
    isotonic        walk-forward isotonic P(loss) fitted on u, strictly past
                    outcomes only (the unwired WalkForwardIsotonicSizer)
    meta_risk       causal OnlineBayesMeta risk_ucb (p_loss + 0.25*u_epi) from
                    19-D stationary features + BarEDL outputs

Run
---
    cd trustledger_repo_skeleton/trustledger
    python3 research_suite/e13_risk_coverage.py

Writes reports/e13_risk_coverage.json and prints the tables.  In addition to
the risk-coverage audit it re-derives the deployed-chain equity arms (gate,
sizing, gate+sizing, isotonic ladder) from the same snapshots, so every
Part-3 number that describes the deployed system is produced by this file.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from engine.mechanism_pipeline import MechanismChain          # noqa: E402
from layer2_validation.guardian import MetaCognitiveGuardian  # noqa: E402
from layer4_calibration.isotonic_sizing import WalkForwardIsotonicSizer  # noqa: E402
from research_suite.gold_snap_benchmark import (              # noqa: E402
    DATA_PATH,
    compute_indicators,
    run_simulation,
)
from state.replay_state import OHLCVBar                       # noqa: E402

COVERAGE_GRID = [round(0.05 * k, 2) for k in range(1, 21)]    # 0.05 .. 1.00
RANDOM_DRAWS = 200
SEED = 20261204
SPREAD = 0.35
REPORT_PATH = PROJECT_ROOT / "reports" / "e13_risk_coverage.json"

# Chain-wide gate refusals counted while stepping every bar (benign data).
REFUSAL_COUNTER = {"n": 0}

# Conformal marginal coverage of the live chain, tracked from each settled
# forecast (snap["settled_covered"]) while stepping the full series.
CHAIN_COVERAGE = {"covered": 0, "settled": 0, "by_year": {}}

# Operating points actually deployed / measured in E6, E7, E9, E12 and the
# isotonic sweep.  Thresholds are expressed in SCORE space (higher = refused
# first), so the two negated signals carry negated cuts.  Semantics per kind:
#   ge  keep score <  thr     gt  keep score <= thr
#   topf keep the lowest-scoring `thr` fraction
OPERATING_POINTS = {
    "refusal_mass": ("ge", 0.6),          # chain refuses mass >= 0.6
    "vol_expansion": ("gt", -0.43),       # chain refuses p_expand < 0.43
    "conformal_q": ("gt", 0.02),          # the radius cut that failed in E9
    "epistemic_u": ("gt", 0.38),          # the shipped 0.5x sizing rung
    "m_t": ("gt", -0.65),                 # live chain gate: refuses m_t < 0.65
    "isotonic": ("topf", 0.65),           # refuse worst 35% by calibrated P(loss) on u
    "meta_risk": ("topf", 0.80),          # refuse worst 20% by OnlineBayesMeta risk_ucb
}


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def profit_factor(pnls) -> float:
    gross = float(sum(p for p in pnls if p > 0.0))
    loss = float(-sum(p for p in pnls if p <= 0.0))
    return gross / loss if loss > 0.0 else float("inf")


def kept_stats(pnls) -> dict:
    pnls = list(pnls)
    n = len(pnls)
    if n == 0:
        return {"n": 0, "error": None, "mean_pnl": None, "pf": None, "net": 0.0}
    errors = sum(1 for p in pnls if p <= 0.0)
    return {
        "n": n,
        "coverage": n / TOTAL,
        "error": errors / n,
        "mean_pnl": float(sum(pnls)) / n,
        "pf": profit_factor(pnls),
        "net": float(sum(pnls)),
    }


def rank_lowest_first(scores: np.ndarray) -> np.ndarray:
    """Indices ordered from least-suspicious to most-suspicious."""
    return np.argsort(np.asarray(scores, dtype=float), kind="mergesort")


def curve(scores, pnls, label: str) -> dict:
    order = rank_lowest_first(scores)
    rows = []
    for c in COVERAGE_GRID:
        k = max(1, int(round(c * len(order))))
        rows.append({"coverage": k / len(order), **kept_stats(pnls[i] for i in order[:k])})
    errors = [r["error"] for r in rows]
    means = [r["mean_pnl"] for r in rows]
    return {
        "label": label,
        "aurc": float(np.mean(errors)),
        "auec": float(np.mean(means)),
        "curve": rows,
    }


def random_curve(pnls) -> dict:
    rows = []
    pop = kept_stats(pnls)
    for c in COVERAGE_GRID:
        rows.append({"coverage": c, "n": int(round(c * len(pnls))),
                     "error": pop["error"], "mean_pnl": pop["mean_pnl"],
                     "pf": pop["pf"], "net": pop["mean_pnl"] * round(c * len(pnls))})
    return {"label": "random (flat = population risk)",
            "aurc": pop["error"], "auec": pop["mean_pnl"], "curve": rows}


def matched_coverage_pf(scores, pnls, operating_point, draws=RANDOM_DRAWS) -> dict:
    """PF of the rule's kept set vs same-size random kept sets."""
    scores = np.asarray(scores, dtype=float)
    kind, thr = operating_point
    if kind == "ge":
        keep_mask = scores < thr
    elif kind == "gt":
        keep_mask = scores <= thr
    elif kind == "topf":
        order = rank_lowest_first(scores)
        k = max(1, int(round(thr * len(order))))
        keep_mask = np.zeros(len(scores), dtype=bool)
        keep_mask[order[:k]] = True
    else:
        raise ValueError(f"unknown operating-point kind {kind!r}")
    kept = [p for p, k in zip(pnls, keep_mask) if k]
    rule = kept_stats(kept)
    refused_n = int((~keep_mask).sum())
    if not kept:
        return {"rule": rule, "refused_n": refused_n, "null_mean_pf": None,
                "null_p05": None, "null_p95": None, "p_value": None}

    rng = np.random.default_rng(SEED)
    k = len(kept)
    null_pfs = []
    pnls_arr = np.asarray(pnls, dtype=float)
    for _ in range(draws):
        idx = rng.choice(len(pnls_arr), size=k, replace=False)
        null_pfs.append(profit_factor(pnls_arr[idx]))
    null_pfs = np.asarray(null_pfs, dtype=float)
    # One-sided: how often does random keeping do at least as well?
    p_value = float(np.mean(null_pfs >= rule["pf"])) if math.isfinite(rule["pf"]) else 1.0
    return {
        "rule": rule,
        "refused_n": refused_n,
        "null_mean_pf": float(np.nanmean(null_pfs)),
        "null_p05": float(np.nanpercentile(null_pfs, 5)),
        "null_p95": float(np.nanpercentile(null_pfs, 95)),
        "p_value": p_value,
    }


# ---------------------------------------------------------------------------
# Data assembly
# ---------------------------------------------------------------------------
def build_entry_table(df: pd.DataFrame,
                      max_radius_atr: float | None = None) -> tuple[list[dict], dict]:
    """Run the baseline EA for its trade list, then the full chain over every
    bar, keeping the snapshot at each baseline entry bar.

    `max_radius_atr` switches the chain's radius test to ATR units for this run,
    which is how the two units are compared on identical bars.
    """
    print("Running baseline EA for the 1,895-entry ground truth...", flush=True)
    baseline = run_simulation(df, mode="baseline")
    trades = baseline["trades_list"]
    print(f"  baseline: {len(trades)} trades / ${baseline['net_profit']:,.2f} / "
          f"PF {baseline['profit_factor']:.3f}", flush=True)

    by_time: dict[str, dict] = {}
    for t in trades:
        by_time[str(t["open_time"])] = t
    # Trades grouped by the bar they CLOSE on: that is the bar the ReplayEngine
    # calls record_trade_outcome() on, so feeding the deployed meta/sizing stack
    # here reproduces production's observation order exactly.
    by_close: dict[str, list[dict]] = {}
    for t in trades:
        by_close.setdefault(str(t["close_time"]), []).append(t)
    # Decision-bar metadata for each captured entry, keyed by entry timestamp
    entry_meta: dict[str, tuple[float | None, list[float] | None, float | None]] = {}

    guardian = None
    if max_radius_atr is not None:
        guardian = MetaCognitiveGuardian(
            max_epistemic_uncertainty=0.60,
            max_conformal_radius_atr=float(max_radius_atr))
    print("Stepping the full chain over every bar...", flush=True)
    print(f"  radius unit: {guardian.radius_unit if guardian else 'relative'}",
          flush=True)
    chain = MechanismChain(symbol="XAUUSD.m", timeframe="1H", guardian=guardian)
    records: list[dict] = []
    missing: list[str] = []
    for i, row in enumerate(df.itertuples(index=False)):
        ts = str(row.timestamp)
        bar = OHLCVBar(timestamp=ts, open=float(row.open), high=float(row.high),
                       low=float(row.low), close=float(row.close),
                       volume=float(getattr(row, "volume", 100.0)), symbol="XAUUSD.m")
        snap = chain.evaluate(bar, spread=SPREAD)
        if not snap.get("gate_approved", True):
            REFUSAL_COUNTER["n"] += 1
        cov = snap.get("settled_covered")
        if cov is not None:
            CHAIN_COVERAGE["settled"] += 1
            CHAIN_COVERAGE["covered"] += int(cov)
            yk = ts[:4]
            b = CHAIN_COVERAGE["by_year"].setdefault(yk, [0, 0])
            b[1] += 1
            b[0] += int(cov)
        # Realised outcomes -> the chain's causal meta & isotonic sizing stack,
        # at the exit bar and keyed strictly on the entry bar's u / features / risk.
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
        if i == 100 and snap.get("edl_mode") != "binary":
            raise RuntimeError(
                "EDL head did not resolve (edl_mode=%r) - the harness needs "
                "models/xauusd_1h/edl_weights_meta.json" % (snap.get("edl_mode"),))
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
            "meta_p_loss": snap.get("meta_p_loss"),
            "meta_u_epi": snap.get("meta_u_epi"),
            "meta_risk_ucb": snap.get("meta_risk_ucb"),
            "meta_samples": snap.get("meta_samples"),
            "size_scale": float(snap.get("size_scale", 1.0)),
            # Sizing telemetry the deployed chain reports alongside size_scale:
            # the isotonic ladder actually used for size, and the two heuristic
            # rungs (u cut, conformal-width ratio) it replaced. Keeping them
            # lets the arms below test each candidate instead of assuming one.
            "isotonic_scale": float(snap.get("isotonic_scale", 1.0)),
            "conf_scale": float(snap.get("conf_scale", 1.0)),
            "u_scale": float(snap.get("u_scale", 1.0)),
            "size_scale_source": snap.get("size_scale_source"),
            # Radius-unit + calibration-audit telemetry. atr_radius is measured
            # even in relative mode, so an ATR ceiling can be chosen from the
            # observed distribution instead of guessed.
            "regime": snap.get("regime"),
            "atr_radius": snap.get("atr_radius"),
            "radius_unit": snap.get("radius_unit"),
            "brier_score": snap.get("brier_score"),
            "regime_entropy": snap.get("entropy"),
            "conflict_k": snap.get("conflict_k"),
        })
        u_val = float(snap["epistemic_u"]) if snap.get("epistemic_u") is not None else None
        mf_val = snap.get("meta_features")
        rk_val = float(snap["meta_risk_ucb"]) if snap.get("meta_risk_ucb") is not None else None
        if u_val is not None or mf_val is not None or rk_val is not None:
            entry_meta[ts] = (u_val, mf_val, rk_val)
        if i % 5000 == 0:
            print(f"  bar {i:,} -> {len(records)} entries captured", flush=True)

    captured = {r["timestamp"] for r in records}
    missing = sorted(t for t in by_time if t not in captured)
    print(f"Captured {len(records)} of {len(by_time)} entry bars "
          f"({len(missing)} missing)", flush=True)
    return records, {"baseline": baseline, "missing": missing}


def attach_isotonic(records: list[dict]) -> list[float]:
    """Walk-forward P(loss): the score at trade t uses only outcomes before t."""
    sizer = WalkForwardIsotonicSizer()
    probs: list[float] = []
    seen: list[float] = []
    for r in records:
        p = sizer.probability(r["epistemic_u"])
        if p is None:
            p = float(np.median(seen)) if seen else 0.5
        probs.append(p)
        seen.append(p)
        sizer.observe(r["epistemic_u"], not r["won"])
    return probs


def attach_meta_risk(records: list[dict]) -> list[float]:
    """Extract causal OnlineBayesMeta risk_ucb (cold-start filled with 0.5)."""
    return [
        float(r["meta_risk_ucb"]) if r.get("meta_risk_ucb") is not None else 0.5
        for r in records
    ]


def equity_stats(pnls, start: float = 10000.0) -> dict:
    """Trade-sequence equity statistics, same conventions as the packaged
    benchmark: per-trade Sharpe scaled by sqrt(250), Calmar = full-period net
    profit divided by the maximum dollar drawdown."""
    arr = np.asarray(list(pnls), dtype=float)
    if arr.size == 0:
        return {"n": 0}
    eq = start + np.cumsum(arr)
    peaks = np.maximum.accumulate(np.concatenate([[start], eq]))[1:]
    dd_d = float(np.max(peaks - eq))
    dd_p = float(np.max((peaks - eq) / peaks)) * 100.0
    gross = float(arr[arr > 0].sum())
    loss = float(-arr[arr <= 0].sum())
    pf = gross / loss if loss > 0 else float("inf")
    sharpe = float(arr.mean() / arr.std() * math.sqrt(250.0)) if arr.std() > 1e-6 else 0.0
    return {
        "n": int(arr.size),
        "net": round(float(arr.sum()), 2),
        "pf": round(pf, 3),
        "win_rate": round(100.0 * float((arr > 0).mean()), 2),
        "max_dd_dollars": round(dd_d, 2),
        "max_dd_pct": round(dd_p, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(float(arr.sum()) / dd_d, 2) if dd_d > 0 else 0.0,
    }


# ---------------------------------------------------------------------------
# Arm nulls
#
# Every equity arm is "take these trades at these per-trade multipliers".  The
# realised net/PF is therefore one assignment of a fixed multiset of multipliers
# to a fixed multiset of trade outcomes; the null is that the assignment carries
# no information.  Permuting the multipliers keeps the arm's gross exposure and
# trade count exactly and asks the only question that matters: could random
# placement of this sizing/selection have produced the same equity?
#
# Two shuffles are reported because trade P&L is serially dependent:
#   i.i.d.  independent permutation (destroys short-lag structure).
#   block   circular block shuffle, PRIMARY: keeps runs of multipliers intact,
#           so clustered sizing (e.g. a de-leveraged stretch) stays clustered
#           and the null does not inherit artificially low variance.
# NULL_BLOCK_LENGTH=10 trades is the primary block size (~10 hours of 1H
# entries); 5 and 20 are reported as a sensitivity band.
# ---------------------------------------------------------------------------
NULL_DRAWS = 400
NULL_BLOCK_LENGTH = 10
NULL_BLOCK_SENSITIVITY = (5, 20)


def _circular_block_indices(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """One circular block-shuffle index vector of length n."""
    starts = rng.integers(0, n, size=int(math.ceil(n / block)))
    idx = np.concatenate([(int(s) + np.arange(block)) % n for s in starts])
    return idx[:n]


def _p_at_least(null, observed) -> float:
    """Fraction of null statistics >= the observed one (None if degenerate)."""
    arr = np.asarray(list(null), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return None
    if observed is None or math.isinf(observed):
        return 1.0 if math.isinf(observed) and arr.size else None
    return float(np.mean(arr >= float(observed)))


def _null_band(null) -> dict:
    arr = np.asarray(list(null), dtype=float)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return {"mean": None, "p05": None, "p95": None}
    return {
        "mean": round(float(arr.mean()), 2),
        "p05": round(float(np.percentile(arr, 5)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
    }


def arm_null(mults, pnls, draws: int = NULL_DRAWS, seed: int = SEED,
             blocks=((NULL_BLOCK_LENGTH, "block"),) + tuple(
                 (b, f"block_{b}") for b in NULL_BLOCK_SENSITIVITY)) -> dict:
    """i.i.d. permutation + circular block-shuffle nulls for one arm."""
    mults = np.asarray(mults, dtype=float)
    pnls = np.asarray(pnls, dtype=float)
    if len(mults) != len(pnls) or len(mults) == 0:
        return {}
    obs = pnls * mults
    obs_net = float(obs.sum())
    obs_pf = profit_factor(obs)

    rng = np.random.default_rng(seed)
    iid_net, iid_pf = [], []
    blk_net = {name: [] for _, name in blocks}
    blk_pf = {name: [] for _, name in blocks}
    for _ in range(draws):
        v = pnls * rng.permutation(mults)
        iid_net.append(float(v.sum()))
        iid_pf.append(profit_factor(v))
        for block, name in blocks:
            w = pnls * mults[_circular_block_indices(len(mults), int(block), rng)]
            blk_net[name].append(float(w.sum()))
            blk_pf[name].append(profit_factor(w))

    out = {
        "observed_net": round(obs_net, 2),
        "observed_pf": round(obs_pf, 3) if math.isfinite(obs_pf) else None,
        "draws": draws,
        "iid": {"net_p": _p_at_least(iid_net, obs_net),
                "pf_p": _p_at_least(iid_pf, obs_pf),
                "net": _null_band(iid_net)},
    }
    primary = blocks[0][1]
    out["block_length"] = int(blocks[0][0])
    out["block"] = {"net_p": _p_at_least(blk_net[primary], obs_net),
                    "pf_p": _p_at_least(blk_pf[primary], obs_pf),
                    "net": _null_band(blk_net[primary])}
    out["block_sensitivity"] = {
        name: {"block_length": int(block), "net_p": _p_at_least(blk_net[name], obs_net),
               "pf_p": _p_at_least(blk_pf[name], obs_pf)}
        for block, name in blocks[1:]
    }
    return out


def arm_multipliers(records: list[dict]) -> dict:
    """Per-trade multipliers for every arm, so each can be null-tested.

    `isotonic_ladder` is refitted walk-forward on raw u (score before observe)
    as the ablation reference. `sizing_only` and `gate_only` / `gate_plus_sizing`
    are the chain's live OnlineBayesMeta -> WalkForwardIsotonicSizer verdicts.
    """
    gate = [1.0 if r["gate_approved"] else 0.0 for r in records]
    sizer = WalkForwardIsotonicSizer()
    iso: list[float] = []
    for r in records:
        iso.append(sizer.size_scale(r["epistemic_u"]))
        sizer.observe(r["epistemic_u"], not r["won"])
    conf = [float(r.get("conf_scale", 1.0)) for r in records]
    return {
        "gate_only": gate,
        "sizing_only": [float(r["size_scale"]) for r in records],
        "conf_only": conf,
        "gate_plus_sizing": [g * float(r["size_scale"]) for g, r in zip(gate, records)],
        "isotonic_ladder": iso,
        "gate_plus_isotonic": [g * s for g, s in zip(gate, iso)],
        "min_isotonic_conf": [min(s, c) for s, c in zip(iso, conf)],
    }


def compute_equity_arms(records: list[dict]) -> dict:
    """Deployed-chain arms measured on the chain's own snapshots, each with an
    i.i.d. permutation and a primary circular-block-shuffle null."""
    pnls = [r["pnl"] for r in records]
    mults = arm_multipliers(records)
    arms: dict = {"baseline": equity_stats(pnls)}
    nulls: dict = {}
    for name, m in mults.items():
        arms[name] = equity_stats([p * x for p, x in zip(pnls, m)])
        nulls[name] = arm_null(m, pnls)
    arms["nulls"] = nulls
    arms["chain_refusals_all_bars"] = REFUSAL_COUNTER["n"]
    arms["refused_entry_bars"] = sum(1 for r in records if not r["gate_approved"])
    return arms


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def fmt(v, spec=".3f"):
    return "n/a" if v is None else format(v, spec)


def main() -> int:
    global TOTAL
    import argparse
    ap = argparse.ArgumentParser(description="E13 risk-coverage harness")
    ap.add_argument("--radius-atr", type=float, default=None,
                    help="judge the P-CRC radius in ATR units with this ceiling "
                         "(default: price-relative, the deployed configuration)")
    args = ap.parse_args()
    print("=" * 92)
    print("E13 - RISK-COVERAGE EVALUATION OF THE REFUSAL STACK")
    print("=" * 92)
    df = pd.read_csv(DATA_PATH)
    print(f"Data: {DATA_PATH}  ({len(df):,} bars, "
          f"{df['timestamp'].iloc[0]} .. {df['timestamp'].iloc[-1]})")
    df = compute_indicators(df)

    records, meta = build_entry_table(df, max_radius_atr=args.radius_atr)
    if not records:
        print("FATAL: no entry bars captured", file=sys.stderr)
        return 1
    TOTAL = len(records)
    pnls = [r["pnl"] for r in records]
    pop = kept_stats(pnls)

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

    print("\nPopulation: %d entries, error rate %.4f, mean pnl $%.2f, PF %.3f"
          % (TOTAL, pop["error"], pop["mean_pnl"], pop["pf"]))

    results = {}
    for name, s in scores.items():
        results[name] = curve(s, pnls, name)
    rand = random_curve(pnls)
    oracle = curve([-p for p in pnls], pnls, "oracle (best-first)")

    # ---- AURC table ------------------------------------------------------
    print("\n" + "-" * 92)
    print("AURC / AUEC (coverage 0.05..1.00, 20 points; lower AURC is better,")
    print("higher AUEC is better; random sits exactly on population risk)")
    print("-" * 92)
    lo = oracle["aurc"]
    hi = rand["aurc"]
    print(f"{'mechanism':<18} {'AURC':>8} {'norm':>7} {'AUEC $':>10} "
          f"{'vs random':>10}")
    for name in scores:
        a = results[name]["aurc"]
        norm = (a - lo) / (hi - lo) if hi > lo else float("nan")
        verdict = "better" if a < hi - 1e-9 else ("worse" if a > hi + 1e-9 else "=")
        print(f"{name:<18} {a:>8.4f} {norm:>7.3f} {results[name]['auec']:>10.2f} "
              f"{verdict:>10}")
    print(f"{'random':<18} {rand['aurc']:>8.4f} {1.0:>7.3f} {rand['auec']:>10.2f}")
    print(f"{'oracle':<18} {oracle['aurc']:>8.4f} {0.0:>7.3f} {oracle['auec']:>10.2f}")
    print("\nnormalised AURC: 0 = oracle, 1 = random, >1 = worse than random.")

    # ---- curves ----------------------------------------------------------
    print("\n" + "-" * 92)
    print("SELECTIVE RISK (error rate) BY COVERAGE")
    print("-" * 92)
    header = "coverage  " + "".join(f"{n[:11]:>12}" for n in scores)
    print(header)
    for j, c in enumerate(COVERAGE_GRID):
        row = f"{c:>7.2f}   "
        for n in scores:
            row += f"{results[n]['curve'][j]['error']:>12.4f}"
        print(row)
    print(f"{'random':>7}   " + "".join(f"{pop['error']:>12.4f}" for _ in scores))

    print("\n" + "-" * 92)
    print("SELECTIVE EDGE (mean pnl $) BY COVERAGE")
    print("-" * 92)
    print(header.replace("coverage", "coverage"))
    for j, c in enumerate(COVERAGE_GRID):
        row = f"{c:>7.2f}   "
        for n in scores:
            row += f"{results[n]['curve'][j]['mean_pnl']:>12.2f}"
        print(row)
    print(f"{'random':>7}   " + "".join(f"{pop['mean_pnl']:>12.2f}" for _ in scores))

    # ---- deployed operating points ---------------------------------------
    print("\n" + "-" * 92)
    print("DEPLOYED OPERATING POINTS vs MATCHED-COVERAGE RANDOM KEEPING")
    print("-" * 92)
    print(f"{'mechanism':<16} {'kept':>5} {'ref':>5} {'err':>7} {'PF':>6} "
          f"{'null PF':>8} {'null 5-95':>13} {'p':>6} {'net $':>11}")
    op_results = {}
    for name, op in OPERATING_POINTS.items():
        m = matched_coverage_pf(scores[name], pnls, op)
        op_results[name] = m
        r = m["rule"]
        band = "--" if m["null_p05"] is None else \
            f"{m['null_p05']:.2f}-{m['null_p95']:.2f}"
        print(f"{name:<16} {r['n']:>5} {m['refused_n']:>5} {r['error']:>7.4f} "
              f"{fmt(r['pf']):>6} {fmt(m['null_mean_pf']):>8} {band:>13} "
              f"{fmt(m['p_value']):>6} {r['net']:>11,.0f}")
    print("\np = fraction of same-size random kept sets with PF >= the rule's PF.")
    print("A rule that matters needs p well below 0.10 AND PF above the null band.")

    # ---- significance summary -------------------------------------------
    print("\n" + "-" * 92)
    print("VERDICT PER MECHANISM")
    print("-" * 92)
    for name in scores:
        a = results[name]["aurc"]
        e = results[name]["auec"]
        risk_tag = "RANKS RISK" if a < hi - 0.005 else "NO RISK SIGNAL"
        edge_tag = "RANKS EDGE" if e > pop["mean_pnl"] * 1.02 else "NO EDGE"
        print(f"  {name:<16} AURC {a:.4f} ({hi - a:+.4f})  "
              f"AUEC ${e:>7.2f} ({e - pop['mean_pnl']:+.2f})  "
              f"{risk_tag:<14} {edge_tag}")

    # ---- deployed-chain equity arms --------------------------------------
    print("\n" + "-" * 92)
    print("DEPLOYED-CHAIN EQUITY ARMS (chain snapshots at the 1,895 entry bars)")
    print("-" * 92)
    arms = compute_equity_arms(records)
    arm_names = ["baseline", "gate_only", "gate_plus_sizing", "sizing_only",
                 "conf_only", "isotonic_ladder", "gate_plus_isotonic",
                 "min_isotonic_conf"]
    for name in arm_names:
        a = arms[name]
        print(f"{name:<18} n={a['n']:<5} net ${a['net']:>10,.2f} PF {a['pf']:.3f} "
              f"WR {a['win_rate']:.2f}% DD ${a['max_dd_dollars']:>9,.2f} "
              f"({a['max_dd_pct']:.2f}%) Sharpe {a['sharpe']:.2f} Calmar {a['calmar']:.2f}")
    print(f"chain refusals over all bars: {arms['chain_refusals_all_bars']}; "
          f"refused entry bars: {arms['refused_entry_bars']}")

    # ---- strict post-2023 out-of-sample equity arms ----------------------
    oos_records = [r for r in records if r["timestamp"] >= "2023-01-01"]
    oos_arms = compute_equity_arms(oos_records) if oos_records else {}
    if oos_arms:
        print("\n" + "-" * 92)
        print(f"STRICT POST-2023 OOS ARMS ({len(oos_records)} entries >= 2023-01-01)")
        print("-" * 92)
        for name in ("baseline", "gate_only", "gate_plus_sizing", "sizing_only"):
            a = oos_arms[name]
            blk_p = oos_arms["nulls"][name]["block"]["net_p"] if name != "baseline" else None
            print(f"{name:<18} n={a['n']:<5} net ${a['net']:>10,.2f} PF {a['pf']:.3f} "
                  f"WR {a['win_rate']:.2f}% DD ${a['max_dd_dollars']:>9,.2f} "
                  f"Calmar {a['calmar']:.2f} blk_p={fmt(blk_p)}")
        print(f"OOS refused entry bars: {oos_arms['refused_entry_bars']}")

    # ---- arm nulls --------------------------------------------------------
    print("\n" + "-" * 92)
    print("ARM NULLS - could random placement of the same multipliers produce this?")
    print(f"(i.i.d. permutation and circular block shuffle, {NULL_DRAWS} draws; "
          f"primary block = {NULL_BLOCK_LENGTH} trades)")
    print("-" * 92)
    print(f"{'arm':<18} {'net $':>11} {'net p':>7} {'PF':>6} {'PF p':>7} "
          f"{'blk p':>7} {'blk net 5-95':>19}")
    for name in arm_names[1:]:
        n = arms["nulls"][name]
        iid, blk = n["iid"], n["block"]
        band = "--" if blk["net"]["p05"] is None else \
            f"{blk['net']['p05']:,.0f} .. {blk['net']['p95']:,.0f}"
        print(f"{name:<18} {n['observed_net']:>11,.0f} {fmt(iid['net_p']):>7} "
              f"{fmt(n['observed_pf']):>6} {fmt(blk['pf_p']):>7} "
              f"{fmt(blk['net_p']):>7} {band:>19}")
    print("\np = fraction of shuffles with net/PF >= observed. The block-shuffle "
          "p is PRIMARY:")
    print("it keeps the arm's runs of sizing intact, so it asks whether the "
          "TIMING of the")
    print("multiplier assignment matters, not just its multiset. A ladder that "
          "only shows")
    print("i.i.d. significance is a ladder whose edge is serial structure, not "
          "prediction.")

    # ---- radius-unit telemetry -------------------------------------------
    atr_vals = sorted(float(r["atr_radius"]) for r in records
                      if r.get("atr_radius") is not None)
    atr_pct = {}
    if atr_vals:
        arr = np.asarray(atr_vals, dtype=float)
        atr_pct = {f"p{p}": round(float(np.percentile(arr, p)), 3)
                   for p in (5, 25, 50, 75, 90, 95, 99)}
        atr_pct["max"] = round(float(arr.max()), 3)
        print(f"\nP-CRC half-width in ATR units over {len(atr_vals)} entries: "
              + ", ".join(f"{k} {v:.2f}" for k, v in atr_pct.items()))
        print(f"radius unit this run: {records[0].get('radius_unit')}")

    def _pct(vals):
        vals = [float(v) for v in vals if v is not None]
        if not vals:
            return {}
        arr = np.asarray(vals, dtype=float)
        out = {f"p{p}": round(float(np.percentile(arr, p)), 4)
               for p in (5, 25, 50, 75, 90, 95, 99)}
        out["max"] = round(float(arr.max()), 4)
        return out

    fusion_pct = {
        "refusal_mass": _pct(r["refusal_mass"] for r in records),
        "conflict_k": _pct(r["conflict_k"] for r in records),
        "regime_entropy": _pct(r["regime_entropy"] for r in records),
    }
    print("\nR-EECR telemetry at entry bars:")
    for k, v in fusion_pct.items():
        print(f"  {k:<15} " + ", ".join(f"{kk} {vv:.3f}" for kk, vv in v.items()))

    cc = CHAIN_COVERAGE
    overall = cc["covered"] / cc["settled"] if cc["settled"] else None
    by_year = {k: round(v[0] / v[1], 4) for k, v in sorted(cc["by_year"].items())}
    print(f"\nconformal marginal coverage over {cc['settled']:,} settled forecasts: "
          f"{overall:.4f} (target 0.95); by year min {min(by_year.values()):.3f} "
          f"max {max(by_year.values()):.3f}")

    payload = {
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d"),
        "data": str(DATA_PATH),
        "entries": TOTAL,
        "population": {k: pop[k] for k in ("error", "mean_pnl", "pf", "net")},
        "coverage_grid": COVERAGE_GRID,
        "aurc": {n: results[n]["aurc"] for n in scores},
        "auec": {n: results[n]["auec"] for n in scores},
        "random_aurc": rand["aurc"],
        "oracle_aurc": oracle["aurc"],
        "curves": {n: results[n]["curve"] for n in scores},
        "operating_points": op_results,
        "equity_arms": arms,
        "oos_post_2023_arms": oos_arms,
        "chain_coverage": {"settled": cc["settled"], "overall": overall,
                           "by_year": by_year},
        "radius_telemetry": {
            "unit": records[0].get("radius_unit") if records else None,
            "atr_radius_percentiles": atr_pct,
        },
        "fusion_telemetry": fusion_pct,
        "missing_entries": meta["missing"],
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(payload, indent=2))
    print(f"\nWrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
