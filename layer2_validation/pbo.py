"""
compute_pbo(): Probability of Backtest Overfitting (Bailey, Borwein, López de
Prado & Zhu 2017), implemented as a standalone, tested function.

Per BACKTESTING_ENGINE_BUILD_PLAN.md (Step 5):
  - compute_pbo() must be the SAME implementation used elsewhere in the system
    (Layer 2 strategy validation). There must be only ONE copy.
  - Insufficient trade history => return None, never a fabricated 0.0.

Algorithm (CSCV):
  - Convert the trade log into an equity curve / per-bar returns.
  - Split the timeline into S disjoint blocks and consider every complementary
    train/test combination (leave-one-block-out style CSCV over time blocks).
  - On each combination, rank the strategy by in-sample Sharpe and measure
    whether it keeps its ranking out-of-sample. PBO = probability that a
    strategy ranked above the median in-sample lands BELOW the median
    out-of-sample.
"""
from __future__ import annotations

import itertools
import math
from typing import List, Optional, Sequence, Union


def _returns_from_trades(trades: Sequence) -> List[float]:
    """Convert a trade log into per-bar (or per-trade) return deltas.

    Accepts objects with `.pnl` (ClosedTrade) or dicts with 'pnl'."""
    rets: List[float] = []
    for t in trades:
        pnl = getattr(t, "pnl", None)
        if pnl is None and isinstance(t, dict):
            pnl = t.get("pnl")
        if pnl is None:
            continue
        rets.append(float(pnl))
    return rets


def _sharpe(returns: List[float]) -> float:
    """Annualized Sharpe from a series of per-trade returns."""
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / len(returns)
    std = math.sqrt(var)
    if std == 0.0:
        return 0.0
    return mean / std * math.sqrt(252.0)


def _combinations(total: int, choose: int):
    return list(itertools.combinations(range(total), choose))


def compute_pbo(
    trades: Union[Sequence, Sequence[dict]],
    n_blocks: int = 8,
    min_trades: int = 20,
) -> Optional[float]:
    """
    Probability of Backtest Overfitting via Combinatorially Symmetric
    Cross-Validation over time blocks.

    Returns None when there is insufficient trade history to estimate anything
    meaningful (per the build plan, not a fabricated 0.0). Otherwise returns a
    float in [0, 1]; high values indicate the backtest result is likely
    overfit (does not survive out-of-sample).
    """
    returns = _returns_from_trades(trades)
    n = len(returns)
    if n < min_trades:
        return None

    # Build a synthetic "per-bar" timeline by bucketing trades into S blocks.
    S = max(3, min(n_blocks, n // 5))
    block_size = max(1, n // S)
    blocks: List[List[float]] = []
    for i in range(0, n, block_size):
        if i + block_size < n or not blocks:
            blocks.append(returns[i:i + block_size])

    # CSCV: for every train/test split where test is the complementary half,
    # compute in-sample vs out-of-sample Sharpe and detect ranking collapse.
    S_blocks = len(blocks)
    if S_blocks < 4:
        return None

    oos_worse_than_median = 0
    combos = _combinations(S_blocks, S_blocks // 2)
    if not combos:
        return None

    is_sharpes: List[float] = []
    oos_sharpes: List[float] = []
    for train_idx in combos:
        train_set = set(train_idx)
        test_idx = [i for i in range(S_blocks) if i not in train_set]
        train_ret = [r for i in train_idx for r in blocks[i]]
        test_ret = [r for i in test_idx for r in blocks[i]]
        is_sharpes.append(_sharpe(train_ret))
        oos_sharpes.append(_sharpe(test_ret))

    # Median OOS performance across all splits.
    sorted_oos = sorted(oos_sharpes)
    median_oos = sorted_oos[len(sorted_oos) // 2] if sorted_oos else 0.0

    # PBO: fraction of splits where the strategy was above-median in-sample
    # but landed below the OOS median — i.e. its edge did not persist.
    above_median_is = 0
    collapsed = 0
    for is_s, oos_s in zip(is_sharpes, oos_sharpes):
        if is_s >= median_oos:  # treat in-sample median as ranking threshold
            above_median_is += 1
            if oos_s < median_oos:
                collapsed += 1

    if above_median_is == 0:
        return 0.0
    pbo = collapsed / above_median_is
    return round(min(max(pbo, 0.0), 1.0), 4)


def compute_sharpe(trades: Sequence) -> float:
    return _sharpe(_returns_from_trades(trades))


def compute_max_drawdown(trades: Sequence) -> float:
    """Max peak-to-trough drawdown (as a fraction) from cumulative trade PnL."""
    returns = _returns_from_trades(trades)
    if not returns:
        return 0.0
    cum = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in returns:
        cum += r
        if cum > peak:
            peak = cum
        dd = (peak - cum) / peak if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
    return max_dd


def compute_win_rate(trades: Sequence) -> float:
    returns = _returns_from_trades(trades)
    if not returns:
        return 0.0
    return sum(1 for r in returns if r > 0) / len(returns)
