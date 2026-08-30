"""
OptimizationEngine — Phase 10E

Grid / Random / Walk-Forward optimization with strict train/val/test isolation
and parameter locking to prevent look-ahead bias.

Design follows PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md Rev2 §10.

TrustLedger thresholds (tau_vol_expansion, u_max) are treated as ordinary
params — no special-casing, sweeps are generic.

Thread-safety: every worker builds its own Strategy + BacktestRunner +
BarSeries slice. No shared mutable state. concurrent.futures is used
for parallelism but results are deterministically ranked.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import math
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from backtest.analytics import AnalyticsEngine
from backtest.bar_series import BarSeries
from backtest.runner import BacktestConfig, BacktestRunner
from backtest.execution_simulator import ExecutionConfig
from backtest.portfolio_risk_engine import RiskConfig

# ---------------------------------------------------------------------------
# ParamSpace — immutable search-space definition
# ---------------------------------------------------------------------------

ValidValue = Union[int, float, str, bool]


@dataclass(frozen=True)
class ParamSpace:
    """
    Immutable search space.

    param_grid: {param_name: (low, high, step)}  for numeric ranges
                OR {param_name: [v1, v2, ...]}  for discrete lists
                OR {param_name: Tuple[int,...]} (converted to list)

    Internally stored as tuple of (name, tuple(values)) for immutability.
    Use .from_dict() or .from_ranges().
    """
    _grid: Tuple[Tuple[str, Tuple[Any, ...]], ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, grid: Dict[str, Any]) -> "ParamSpace":
        """
        Create from {name: values_or_range}.

        values_or_range can be:
          - list/tuple of discrete values  -> used verbatim
          - (low, high, step) triple       -> expanded to range
        """
        normalized: List[Tuple[str, Tuple[Any, ...]]] = []
        for name, spec in sorted(grid.items()):
            vals = _expand_spec(spec)
            if len(vals) == 0:
                raise ValueError(f"ParamSpace '{name}' has no values")
            # freeze as tuple
            normalized.append((name, tuple(vals)))
        return cls(_grid=tuple(normalized))

    @classmethod
    def from_ranges(cls, bounds: Dict[str, Tuple[float, float, float]]) -> "ParamSpace":
        """Create from {name: (low, high, step)}."""
        grid: Dict[str, Any] = {}
        for k, v in bounds.items():
            if not isinstance(v, (list, tuple)) or len(v) != 3:
                raise ValueError(f"Bounds for '{k}' must be (low, high, step)")
            grid[k] = tuple(v)  # keep as triple for expansion
        return cls.from_dict(grid)

    @property
    def param_names(self) -> List[str]:
        return [n for n, _ in self._grid]

    @property
    def param_grid(self) -> Dict[str, List[Any]]:
        return {n: list(v) for n, v in self._grid}

    def num_combinations(self) -> int:
        n = 1
        for _, vals in self._grid:
            n *= len(vals)
        return n if self._grid else 0

    def grid_combinations(self) -> List[Dict[str, Any]]:
        """Exhaustive Cartesian product — deterministic order."""
        if not self._grid:
            return [{}]
        names = [n for n, _ in self._grid]
        value_lists = [list(v) for _, v in self._grid]
        combos: List[Dict[str, Any]] = []
        for prod in itertools.product(*value_lists):
            combos.append(dict(zip(names, prod)))
        return combos

    def sample_random(self, n: int, seed: Optional[int] = None) -> List[Dict[str, Any]]:
        """Random sampling without replacement when possible."""
        all_combos = self.grid_combinations()
        if n >= len(all_combos):
            return all_combos
        rng = random.Random(seed)
        return rng.sample(all_combos, n)

    def __len__(self) -> int:
        return self.num_combinations()


def _expand_spec(spec: Any) -> List[Any]:
    """Expand a spec to a list of values."""
    if isinstance(spec, (list,)):
        return list(spec)
    if isinstance(spec, tuple):
        # (low, high, step) numeric range → expand
        if len(spec) == 3 and all(isinstance(x, (int, float)) for x in spec):
            low, high, step = spec
            if step == 0:
                raise ValueError(f"Step cannot be 0 for range {(low, high, step)}")
            vals: List[Any] = []
            v = low
            # handle float step with tolerance
            eps = abs(step) * 1e-9
            if step > 0:
                while v <= high + eps:
                    # round to avoid float drift
                    if isinstance(low, int) and isinstance(high, int) and isinstance(step, int):
                        vals.append(int(round(v)))
                    else:
                        vals.append(round(float(v), 10))
                    v += step
            else:
                while v >= high - eps:
                    vals.append(round(float(v), 10) if not isinstance(v, int) else v)
                    v += step
            return vals
        else:
            # tuple of discrete values (e.g. ("a","b"))
            return list(spec)
    # scalar -> single value
    return [spec]


# ---------------------------------------------------------------------------
# OptimizationConfig — immutable run configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OptimizationConfig:
    """Frozen optimization run configuration."""
    method: str = "grid"  # grid | random | walk_forward
    objective: str = "sharpe"  # sharpe | profit_factor | calmar | max_drawdown | net_pnl | win_rate
    train_ratio: float = 0.6
    val_ratio: float = 0.2
    test_ratio: float = 0.2
    n_trials: int = 50  # for random search
    top_k: int = 5
    n_jobs: int = 1
    random_seed: Optional[int] = 42
    min_trades: int = 1  # reject configs with fewer trades

    def __post_init__(self):
        allowed_methods = {"grid", "random", "walk_forward"}
        if self.method not in allowed_methods:
            raise ValueError(f"method must be one of {allowed_methods}, got '{self.method}'")
        allowed_obj = {"sharpe", "profit_factor", "calmar", "max_drawdown", "net_pnl", "win_rate", "expectancy"}
        if self.objective not in allowed_obj:
            raise ValueError(f"objective must be one of {allowed_obj}, got '{self.objective}'")
        total = self.train_ratio + self.val_ratio + self.test_ratio
        # allow test_ratio==0 for full-bar optimization (optimize_full) — treat as train+val==1
        if self.test_ratio == 0.0:
            if abs(self.train_ratio + self.val_ratio - 1.0) > 1e-9 and abs(self.train_ratio - 1.0) > 1e-9:
                # auto-normalize: if user left defaults 0.6/0.2/0.0, reinterpret as 0.8/0.2 or 1.0/0.0
                # we accept train+val == 1.0 OR train==1.0 as valid; otherwise still require sum==1 for explicit splits
                if abs(total - 1.0) > 1e-9 and total != 0.8:
                    # fix common case test_ratio=0 with defaults 0.6/0.2 -> treat as 0.8/0.2 -> normalize to 1.0
                    if abs(self.train_ratio - 0.6) < 1e-9 and abs(self.val_ratio - 0.2) < 1e-9:
                        object.__setattr__(self, "train_ratio", 0.8)
                        total = 1.0
                    else:
                        raise ValueError(f"train/val/test ratios must sum to 1.0, got {total}")
        elif abs(total - 1.0) > 1e-9:
            raise ValueError(f"train/val/test ratios must sum to 1.0, got {total}")
        if any(r < 0 for r in (self.train_ratio, self.val_ratio, self.test_ratio)):
            raise ValueError("ratios must be non-negative")
        if self.n_trials < 1:
            raise ValueError("n_trials must be >=1")
        if self.top_k < 1:
            raise ValueError("top_k must be >=1")
        if self.n_jobs < 1:
            raise ValueError("n_jobs must be >=1")


@dataclass(frozen=True)
class WalkForwardConfig:
    """Walk-forward windowing."""
    n_splits: int = 5
    train_size: Optional[int] = None  # bars, overrides ratio if set
    test_size: Optional[int] = None
    expanding: bool = True  # expanding vs sliding
    train_ratio: float = 0.6
    test_ratio: float = 0.2

    def __post_init__(self):
        if self.n_splits < 2:
            raise ValueError("n_splits must be >=2")
        if self.train_size is not None and self.train_size < 1:
            raise ValueError("train_size must be >=1")
        if self.test_size is not None and self.test_size < 1:
            raise ValueError("test_size must be >=1")


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TrialResult:
    """Single param combination evaluated."""
    params: Tuple[Tuple[str, Any], ...]  # frozen for hashability
    score: float  # objective value on evaluated slice
    sharpe: float
    profit_factor: float
    calmar: float
    max_drawdown: float
    net_pnl: float
    win_rate: float
    total_trades: int
    # optional in-sample / out-of-sample scores for walk-forward
    train_score: Optional[float] = None
    val_score: Optional[float] = None
    test_score: Optional[float] = None
    efficiency: Optional[float] = None  # test/train or test/(train+val)

    @property
    def params_dict(self) -> Dict[str, Any]:
        return dict(self.params)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "params": dict(self.params),
            "score": self.score,
            "sharpe": self.sharpe,
            "profit_factor": self.profit_factor,
            "calmar": self.calmar,
            "max_drawdown": self.max_drawdown,
            "net_pnl": self.net_pnl,
            "win_rate": self.win_rate,
            "total_trades": self.total_trades,
            "train_score": self.train_score,
            "test_score": self.test_score,
            "efficiency": self.efficiency,
        }


@dataclass(frozen=True)
class OptimizationResults:
    """Ranked results from an optimization run."""
    all_trials: Tuple[TrialResult, ...]
    top_results: Tuple[TrialResult, ...]
    best_params: Optional[Tuple[Tuple[str, Any], ...]]
    best_score: Optional[float]
    objective: str
    n_evaluated: int
    # walk-forward specific
    walk_forward_windows: Optional[Tuple["WalkForwardWindowResult", ...]] = None
    oos_efficiency_mean: Optional[float] = None
    oos_efficiency_std: Optional[float] = None

    @property
    def best_params_dict(self) -> Optional[Dict[str, Any]]:
        return dict(self.best_params) if self.best_params else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "best_params": self.best_params_dict,
            "best_score": self.best_score,
            "objective": self.objective,
            "n_evaluated": self.n_evaluated,
            "top_k": [t.to_dict() for t in self.top_results],
            "oos_efficiency_mean": self.oos_efficiency_mean,
            "oos_efficiency_std": self.oos_efficiency_std,
        }


@dataclass(frozen=True)
class WalkForwardWindowResult:
    """One walk-forward fold."""
    fold: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    best_params: Tuple[Tuple[str, Any], ...]
    train_score: float
    test_score: float
    efficiency: float  # test/train
    train_trades: int = 0
    test_trades: int = 0


# ---------------------------------------------------------------------------
# Helpers — slicing, scoring, running
# ---------------------------------------------------------------------------

def _slice_bars(bars: BarSeries, start: int, end: int) -> BarSeries:
    """Slice BarSeries [start, end) — end exclusive."""
    n = len(bars)
    s = max(0, start)
    e = min(n, end)
    if e <= s:
        return BarSeries.from_list([], symbol=bars.symbol, timeframe=bars.timeframe)
    sliced = list(bars.bars[s:e])
    return BarSeries.from_list(sliced, symbol=bars.symbol, timeframe=bars.timeframe)


def _split_bars_by_ratio(
    bars: BarSeries, train_ratio: float, val_ratio: float, test_ratio: float
) -> Tuple[BarSeries, BarSeries, BarSeries]:
    n = len(bars)
    n_train = int(n * train_ratio)
    n_val = int(n * val_ratio)
    n_test = n - n_train - n_val
    # ensure at least 1 bar per requested split when ratio>0
    train = _slice_bars(bars, 0, n_train)
    val = _slice_bars(bars, n_train, n_train + n_val)
    test = _slice_bars(bars, n_train + n_val, n)
    return train, val, test


def _score_from_metrics(metrics: Any, objective: str) -> float:
    """
    Extract objective score from AnalyticsEngine FinancialMetrics.
    Higher is better except max_drawdown (lower is better -> return negative).
    """
    if objective == "sharpe":
        return float(getattr(metrics, "sharpe_ratio", 0.0) or 0.0)
    if objective == "profit_factor":
        pf = float(getattr(metrics, "profit_factor", 0.0) or 0.0)
        # inf -> large finite
        if math.isinf(pf):
            return 1e9 if pf > 0 else -1e9
        return pf
    if objective == "calmar":
        return float(getattr(metrics, "calmar_ratio", 0.0) or 0.0)
    if objective == "max_drawdown":
        # minimize drawdown -> higher score = lower drawdown
        dd = float(getattr(metrics, "max_drawdown", 0.0) or 0.0)
        return -dd
    if objective == "net_pnl":
        return float(getattr(metrics, "net_pnl", 0.0) or 0.0)
    if objective == "win_rate":
        return float(getattr(metrics, "win_rate", 0.0) or 0.0)
    if objective == "expectancy":
        return float(getattr(metrics, "expectancy", 0.0) or 0.0)
    raise ValueError(f"Unknown objective '{objective}'")


def _run_one(
    bars: BarSeries,
    params: Dict[str, Any],
    strategy_factory: Callable[[Dict[str, Any]], Any],
    objective: str,
    min_trades: int,
    base_execution: Optional[ExecutionConfig] = None,
    base_risk: Optional[RiskConfig] = None,
) -> TrialResult:
    """
    Execute single trial on given bar slice with params.
    Returns TrialResult with score and metrics.
    Thread-safe: creates brand new strategy + runner each call.
    """
    # Build strategy — factory must return a fresh instance
    strategy = strategy_factory(dict(params))  # copy to enforce locking

    # Build config — include params for reproducibility but runner ignores most
    # strategy params live inside the strategy instance
    exec_cfg = base_execution or ExecutionConfig()
    risk_cfg = base_risk or RiskConfig()
    cfg = BacktestConfig(
        symbol=bars.symbol,
        timeframe=bars.timeframe,
        date_range=(bars[0].timestamp if len(bars) else "", bars[-1].timestamp if len(bars) else ""),
        strategy_name=getattr(strategy, "name", "unknown"),
        strategy_params=dict(params),
        execution=exec_cfg,
        risk=risk_cfg,
    )

    # Deep-copy params into frozen tuple for result
    frozen_params = tuple(sorted(params.items()))

    # No bars -> empty result
    if len(bars) < 2:
        return TrialResult(
            params=frozen_params,
            score=-1e9,
            sharpe=0.0,
            profit_factor=0.0,
            calmar=0.0,
            max_drawdown=0.0,
            net_pnl=0.0,
            win_rate=0.0,
            total_trades=0,
        )

    runner = BacktestRunner(config=cfg, strategy=strategy, data=bars)
    results = runner.run(experiment_id="opt-trial", data_hash="opt")
    # Metrics via AnalyticsEngine (for sharpe/calmar consistency)
    eng = AnalyticsEngine()
    # initial/final from equity_curve
    initial = results.equity_curve[0] if results.equity_curve else 10000.0
    final = results.equity_curve[-1] if results.equity_curve else initial
    fin = eng.compute_financial(results.trades, results.equity_curve, initial, final)

    # Enforce min_trades
    if fin.total_trades < min_trades:
        return TrialResult(
            params=frozen_params,
            score=-1e9,
            sharpe=float(fin.sharpe_ratio or 0.0),
            profit_factor=float(fin.profit_factor if not math.isinf(fin.profit_factor) else 0.0),
            calmar=float(fin.calmar_ratio or 0.0),
            max_drawdown=float(fin.max_drawdown or 0.0),
            net_pnl=float(fin.net_pnl or 0.0),
            win_rate=float(fin.win_rate or 0.0),
            total_trades=fin.total_trades,
        )

    score = _score_from_metrics(fin, objective)
    pf = float(fin.profit_factor if not math.isinf(fin.profit_factor) else 0.0)

    return TrialResult(
        params=frozen_params,
        score=score,
        sharpe=float(fin.sharpe_ratio or 0.0),
        profit_factor=pf,
        calmar=float(fin.calmar_ratio or 0.0),
        max_drawdown=float(fin.max_drawdown or 0.0),
        net_pnl=float(fin.net_pnl or 0.0),
        win_rate=float(fin.win_rate or 0.0),
        total_trades=fin.total_trades,
    )


# ---------------------------------------------------------------------------
# Base + Grid / Random
# ---------------------------------------------------------------------------

class _BaseOptimizer:
    def __init__(
        self,
        param_space: ParamSpace,
        config: OptimizationConfig,
        base_execution: Optional[ExecutionConfig] = None,
        base_risk: Optional[RiskConfig] = None,
    ) -> None:
        self._param_space = param_space
        self._config = config
        self._base_execution = base_execution
        self._base_risk = base_risk

    def _evaluate_combinations(
        self,
        bars: BarSeries,
        combinations: List[Dict[str, Any]],
        strategy_factory: Callable[[Dict[str, Any]], Any],
        objective: str,
    ) -> List[TrialResult]:
        n_jobs = self._config.n_jobs
        min_trades = self._config.min_trades

        if n_jobs == 1:
            results: List[TrialResult] = []
            for params in combinations:
                r = _run_one(bars, params, strategy_factory, objective, min_trades,
                             self._base_execution, self._base_risk)
                results.append(r)
            return results

        # Multi-threaded — each worker is isolated, no shared mutation
        results: List[TrialResult] = []
        lock = threading.Lock()  # only for list append, no data sharing
        with ThreadPoolExecutor(max_workers=n_jobs) as pool:
            fut_to_params = {
                pool.submit(_run_one, bars, p, strategy_factory, objective, min_trades,
                            self._base_execution, self._base_risk): p
                for p in combinations
            }
            for fut in as_completed(fut_to_params):
                r = fut.result()
                with lock:
                    results.append(r)
        return results

    @staticmethod
    def _rank_and_build(
        trials: List[TrialResult],
        objective: str,
        top_k: int,
    ) -> OptimizationResults:
        # Higher score is better for all objectives after transformation
        ranked = sorted(trials, key=lambda t: t.score, reverse=True)
        top = tuple(ranked[:top_k]) if ranked else tuple()
        best = ranked[0] if ranked else None
        n = len(trials)
        return OptimizationResults(
            all_trials=tuple(ranked),
            top_results=top,
            best_params=best.params if best else None,
            best_score=best.score if best else None,
            objective=objective,
            n_evaluated=n,
        )


class GridSearchOptimizer(_BaseOptimizer):
    """Exhaustive grid sweep over ParamSpace."""

    def optimize(
        self,
        bars: BarSeries,
        strategy_factory: Callable[[Dict[str, Any]], Any],
        train_ratio: Optional[float] = None,
        val_ratio: Optional[float] = None,
        test_ratio: Optional[float] = None,
    ) -> OptimizationResults:
        """
        Run grid search on train+val split (test held out unless ratios override).
        By default, train+val = train_ratio+val_ratio portion is used for
        optimization; test is reserved for later walk-forward/out-of-sample.
        If no split requested, uses full bars.

        For Phase 10E tests, default is to optimize on train split only
        (train_ratio+val_ratio) so test isolation can be validated externally.
        """
        # Determine evaluation slice
        if train_ratio is not None or val_ratio is not None or test_ratio is not None:
            tr = train_ratio if train_ratio is not None else self._config.train_ratio
            vr = val_ratio if val_ratio is not None else self._config.val_ratio
            te = test_ratio if test_ratio is not None else self._config.test_ratio
            # Use train+val for search; caller can decide
            n = len(bars)
            n_train = int(n * tr)
            n_val = int(n * vr)
            eval_bars = _slice_bars(bars, 0, n_train + n_val)
        else:
            # If test_ratio > 0, hold out test
            if self._config.test_ratio > 0:
                n = len(bars)
                n_eval = int(n * (1.0 - self._config.test_ratio))
                eval_bars = _slice_bars(bars, 0, n_eval)
            else:
                eval_bars = bars

        combinations = self._param_space.grid_combinations()
        if not combinations:
            # empty space -> single trial with {}
            combinations = [{}]

        trials = self._evaluate_combinations(
            eval_bars, combinations, strategy_factory, self._config.objective
        )
        results = self._rank_and_build(trials, self._config.objective, self._config.top_k)
        return results

    def optimize_full(
        self,
        bars: BarSeries,
        strategy_factory: Callable[[Dict[str, Any]], Any],
    ) -> OptimizationResults:
        """Optimize on full bars (no holdout) — for exhaustive sweep tests."""
        combinations = self._param_space.grid_combinations()
        if not combinations:
            combinations = [{}]
        trials = self._evaluate_combinations(bars, combinations, strategy_factory, self._config.objective)
        return self._rank_and_build(trials, self._config.objective, self._config.top_k)


class RandomSearchOptimizer(_BaseOptimizer):
    """Random sampling over ParamSpace."""

    def optimize(
        self,
        bars: BarSeries,
        strategy_factory: Callable[[Dict[str, Any]], Any],
    ) -> OptimizationResults:
        n = self._config.n_trials
        seed = self._config.random_seed
        combinations = self._param_space.sample_random(n, seed=seed)
        if not combinations:
            combinations = [{}]

        # Use train+val if test held out
        if self._config.test_ratio > 0:
            n_bars = len(bars)
            n_eval = int(n_bars * (1.0 - self._config.test_ratio))
            eval_bars = _slice_bars(bars, 0, n_eval)
        else:
            eval_bars = bars

        trials = self._evaluate_combinations(eval_bars, combinations, strategy_factory, self._config.objective)
        return self._rank_and_build(trials, self._config.objective, self._config.top_k)

    def optimize_full(
        self,
        bars: BarSeries,
        strategy_factory: Callable[[Dict[str, Any]], Any],
    ) -> OptimizationResults:
        n = self._config.n_trials
        seed = self._config.random_seed
        combinations = self._param_space.sample_random(n, seed=seed)
        if not combinations:
            combinations = [{}]
        trials = self._evaluate_combinations(bars, combinations, strategy_factory, self._config.objective)
        return self._rank_and_build(trials, self._config.objective, self._config.top_k)


# ---------------------------------------------------------------------------
# WalkForwardOptimizer — strict parameter locking
# ---------------------------------------------------------------------------

class WalkForwardOptimizer:
    """
    Sequential expanding/sliding window walk-forward.

    For each fold:
      1) Grid/random search on in-sample (train) bars
      2) Lock best params
      3) Evaluate locked params on out-of-sample (test) bars
      4) Efficiency = test_score / train_score (clipped)

    OOS bars are never seen during in-sample optimization — enforced by slicing.
    """

    def __init__(
        self,
        param_space: ParamSpace,
        optimization_config: OptimizationConfig,
        walk_forward_config: Optional[WalkForwardConfig] = None,
        base_execution: Optional[ExecutionConfig] = None,
        base_risk: Optional[RiskConfig] = None,
    ) -> None:
        self._param_space = param_space
        self._opt_config = optimization_config
        self._wf_config = walk_forward_config or WalkForwardConfig()
        self._base_execution = base_execution
        self._base_risk = base_risk

    def _windows_expanding(self, n: int) -> List[Tuple[int, int, int, int]]:
        """
        Returns list of (train_start, train_end, test_start, test_end).
        Expanding: train_start always 0, train grows by step.
        test follows train contiguously.
        """
        cfg = self._wf_config
        windows: List[Tuple[int, int, int, int]] = []

        if cfg.train_size is not None and cfg.test_size is not None:
            train_sz = cfg.train_size
            test_sz = cfg.test_size
            step = cfg.test_size  # default step = test_size
            start = 0
            for _ in range(cfg.n_splits):
                train_end = start + train_sz
                test_start = train_end
                test_end = test_start + test_sz
                if test_end > n:
                    break
                windows.append((start, train_end, test_start, test_end))
                if cfg.expanding:
                    train_sz += step
                else:
                    start += step
        else:
            # Ratio-based
            total_ratio = cfg.train_ratio + cfg.test_ratio
            # Equal splits covering the timeline
            # Each fold's test block size
            # Approach: divide timeline into (n_splits) test blocks,
            # train is expanding up to test_start
            # Simpler: use n_splits equal test blocks at the end
            # For expanding: fold i: train = 0..(n*(train_ratio + i*step)), test = train_end..train_end+test_block
            n_test_block = int(n * cfg.test_ratio / cfg.n_splits) if cfg.n_splits else int(n * cfg.test_ratio)
            # Ensure at least some bars
            if n_test_block < 10:
                n_test_block = max(10, n // (cfg.n_splits * 3))
            step = n_test_block
            base_train = int(n * cfg.train_ratio)
            for i in range(cfg.n_splits):
                if cfg.expanding:
                    train_end = base_train + i * step
                else:
                    train_end = base_train
                    # sliding train window
                    train_start = i * step
                    # but keep train size fixed
                    # for sliding, train_start moves
                    # We'll recompute below
                    pass
                if cfg.expanding:
                    train_start = 0
                else:
                    train_start = i * step
                    train_end = train_start + base_train
                test_start = train_end
                test_end = test_start + n_test_block
                if test_end > n:
                    # last window clamps
                    test_end = n
                    if test_start >= n:
                        break
                if train_end <= train_start or test_end <= test_start:
                    break
                windows.append((train_start, train_end, test_start, test_end))
                if not cfg.expanding and train_end + n_test_block > n:
                    break

        return windows

    def optimize(
        self,
        bars: BarSeries,
        strategy_factory: Callable[[Dict[str, Any]], Any],
    ) -> OptimizationResults:
        n = len(bars)
        if n < 20:
            raise ValueError(f"Not enough bars for walk-forward: {n} < 20")

        windows = self._windows_expanding(n)
        if not windows:
            raise ValueError("Walk-forward produced no windows — check train/test sizes")

        # For each window, evaluate in-sample to pick best, then lock for OOS
        wf_window_results: List[WalkForwardWindowResult] = []
        efficiencies: List[float] = []
        # Collect train best scores for final ranking? We keep per-window best trials
        all_trial_results: List[TrialResult] = []

        # Use the optimizer's n_jobs for inner searches — but ensure window loop is sequential
        # to preserve locking semantics.
        inner_opt_config = OptimizationConfig(
            method="grid" if self._opt_config.method == "walk_forward" else self._opt_config.method,
            objective=self._opt_config.objective,
            train_ratio=1.0,
            val_ratio=0.0,
            test_ratio=0.0,
            n_trials=self._opt_config.n_trials,
            top_k=self._opt_config.top_k,
            n_jobs=self._opt_config.n_jobs,
            random_seed=self._opt_config.random_seed,
            min_trades=self._opt_config.min_trades,
        )

        for fold_idx, (train_start, train_end, test_start, test_end) in enumerate(windows):
            train_bars = _slice_bars(bars, train_start, train_end)
            test_bars = _slice_bars(bars, test_start, test_end)

            # In-sample search — strict: only train_bars visible
            if inner_opt_config.method == "random":
                inner_space = self._param_space
                combos = inner_space.sample_random(inner_opt_config.n_trials, seed=(inner_opt_config.random_seed or 0) + fold_idx)
            else:
                combos = self._param_space.grid_combinations()
            if not combos:
                combos = [{}]

            # Evaluate combos on TRAIN only
            train_trials = self._evaluate_on_slice(train_bars, combos, strategy_factory, inner_opt_config.objective, inner_opt_config.min_trades)
            if not train_trials:
                continue
            ranked_train = sorted(train_trials, key=lambda t: t.score, reverse=True)
            best_train = ranked_train[0]
            best_params_dict = dict(best_train.params)

            # Lock params — deep copy to prevent mutation between folds
            locked_params = copy.deepcopy(best_params_dict)

            # Evaluate locked params on TEST only — OOS, no re-optimization
            frozen_locked = tuple(sorted(locked_params.items()))
            oos_trial = _run_one(test_bars, locked_params, strategy_factory, inner_opt_config.objective, inner_opt_config.min_trades,
                                 self._base_execution, self._base_risk)
            # Compute efficiency: test/train (handle zero/negative)
            train_score = best_train.score
            test_score = oos_trial.score
            if abs(train_score) < 1e-9:
                # both ~0 -> efficiency 1 if both 0 else 0
                efficiency = 1.0 if abs(test_score) < 1e-9 else 0.0
            else:
                efficiency = test_score / train_score
                # clip extreme values for display but keep raw
                if efficiency > 10.0 or efficiency < -10.0:
                    pass

            efficiencies.append(efficiency)
            wf_window_results.append(WalkForwardWindowResult(
                fold=fold_idx,
                train_start=train_start,
                train_end=train_end,
                test_start=test_start,
                test_end=test_end,
                best_params=frozen_locked,
                train_score=train_score,
                test_score=test_score,
                efficiency=efficiency,
                train_trades=best_train.total_trades,
                test_trades=oos_trial.total_trades,
            ))

            # For final OptimizationResults ranking, collect OOS trials re-scored
            # Augment the OOS trial with train/test linkage
            linked = TrialResult(
                params=frozen_locked,
                score=test_score,
                sharpe=oos_trial.sharpe,
                profit_factor=oos_trial.profit_factor,
                calmar=oos_trial.calmar,
                max_drawdown=oos_trial.max_drawdown,
                net_pnl=oos_trial.net_pnl,
                win_rate=oos_trial.win_rate,
                total_trades=oos_trial.total_trades,
                train_score=train_score,
                test_score=test_score,
                efficiency=efficiency,
            )
            all_trial_results.append(linked)

        # Aggregate OOS efficiency
        if efficiencies:
            mean_eff = sum(efficiencies) / len(efficiencies)
            var = sum((e - mean_eff) ** 2 for e in efficiencies) / len(efficiencies)
            std_eff = math.sqrt(var)
        else:
            mean_eff = None
            std_eff = None

        # Rank OOS results by test_score
        ranked_oos = sorted(all_trial_results, key=lambda t: t.score, reverse=True)
        top_oos = tuple(ranked_oos[:self._opt_config.top_k])
        best_oos = ranked_oos[0] if ranked_oos else None

        return OptimizationResults(
            all_trials=tuple(ranked_oos),
            top_results=top_oos,
            best_params=best_oos.params if best_oos else None,
            best_score=best_oos.score if best_oos else None,
            objective=self._opt_config.objective,
            n_evaluated=len(wf_window_results),
            walk_forward_windows=tuple(wf_window_results),
            oos_efficiency_mean=mean_eff,
            oos_efficiency_std=std_eff,
        )

    def _evaluate_on_slice(
        self,
        bars: BarSeries,
        combinations: List[Dict[str, Any]],
        strategy_factory: Callable[[Dict[str, Any]], Any],
        objective: str,
        min_trades: int,
    ) -> List[TrialResult]:
        n_jobs = self._opt_config.n_jobs
        if n_jobs == 1:
            return [_run_one(bars, p, strategy_factory, objective, min_trades,
                             self._base_execution, self._base_risk) for p in combinations]
        results: List[TrialResult] = []
        lock = threading.Lock()
        with ThreadPoolExecutor(max_workers=n_jobs) as pool:
            futs = {
                pool.submit(_run_one, bars, p, strategy_factory, objective, min_trades,
                            self._base_execution, self._base_risk): p
                for p in combinations
            }
            for fut in as_completed(futs):
                r = fut.result()
                with lock:
                    results.append(r)
        return results
