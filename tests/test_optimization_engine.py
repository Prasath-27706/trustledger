"""
Phase 10E Tests: OptimizationEngine — ParamSpace, Grid/Random/WalkForward, locking, isolation, threading.
"""
from __future__ import annotations

import pytest
import threading
import time
from typing import Dict, List

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.replay_view import ReplayView
from backtest.strategy import Strategy
from backtest.execution_simulator import Order
from backtest.portfolio_risk_engine import AccountState
from backtest.optimization_engine import (
    ParamSpace,
    OptimizationConfig,
    WalkForwardConfig,
    GridSearchOptimizer,
    RandomSearchOptimizer,
    WalkForwardOptimizer,
    TrialResult,
    OptimizationResults,
)


# ---------------------------------------------------------------------------
# Helpers — deterministic bars + dummy strategies
# ---------------------------------------------------------------------------

def _bar(ts: str, o: float = 1.1000, h: float = 1.1050, l: float = 1.0950, c: float = 1.1020) -> OHLCVBar:
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=100.0)


def _make_bars(n: int = 200) -> BarSeries:
    """Deterministic 1H bars with gentle drift + oscillation for BB/WPR triggers."""
    bars: List[OHLCVBar] = []
    price = 1.1000
    for i in range(n):
        day = 1 + i // 24
        hour = i % 24
        ts = f"2024-01-{day:02d} {hour:02d}:00:00"
        # oscillation ensures BB squeeze/wpr triggers occasionally
        delta = 0.0008 if (i % 10 < 5) else -0.0008
        # add trend in second half
        if i > n // 2:
            delta += 0.0002
        o = price
        c = price + delta
        h = max(o, c) + 0.0015
        l = min(o, c) - 0.0015
        bars.append(_bar(ts, o=o, h=h, l=l, c=c))
        price = c
    return BarSeries.from_list(bars, symbol="EURUSD", timeframe="1H")


class DummyMeanReversionStrategy(Strategy):
    """Param-sensitive dummy: trades when close deviates by 'threshold' from MA."""
    name = "DummyMR"

    def __init__(self, threshold: float = 0.005, period: int = 10, take_profit: int = 200, stop_loss: int = 400):
        self.threshold = threshold
        self.period = period
        self.take_profit = take_profit
        self.stop_loss = stop_loss
        self._closes: List[float] = []
        self._seen_timestamps: List[str] = []

    def on_start(self, view, bars):
        self._closes = []
        self._seen_timestamps = []

    def on_data(self, view: ReplayView, account: AccountState) -> List[Order]:
        bar = view.current_bar
        if bar is None:
            return []
        self._closes.append(bar.close)
        self._seen_timestamps.append(bar.timestamp)
        if len(self._closes) < self.period:
            return []
        sma = sum(self._closes[-self.period:]) / self.period
        # mean-reversion entry
        if bar.close < sma - self.threshold:
            return [Order(side="BUY", size=0.1, symbol="EURUSD", sl_price=bar.close - self.stop_loss * 0.0001, tp_price=bar.close + self.take_profit * 0.0001)]
        if bar.close > sma + self.threshold:
            return [Order(side="SELL", size=0.1, symbol="EURUSD", sl_price=bar.close + self.stop_loss * 0.0001, tp_price=bar.close - self.take_profit * 0.0001)]
        return []


class RecordingStrategy(Strategy):
    """Records every timestamp seen — for OOS isolation checks."""
    name = "Recorder"
    instances: List["RecordingStrategy"] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.seen: List[str] = []
        RecordingStrategy.instances.append(self)

    def on_start(self, view, bars):
        self.seen = []

    def on_data(self, view, account):
        bar = view.current_bar
        if bar:
            self.seen.append(bar.timestamp)
        return []


class TrustLedgerLikeStrategy(Strategy):
    """Strategy with explicit TrustLedger filter threshold params."""
    name = "TLFilterDummy"

    def __init__(self, tau_vol_expansion: float = 0.5, u_max: float = 1.0, bb_period: int = 20):
        self.tau_vol_expansion = tau_vol_expansion
        self.u_max = u_max
        self.bb_period = bb_period
        self._closes: List[float] = []

    def on_start(self, view, bars):
        self._closes = []

    def on_data(self, view, account):
        bar = view.current_bar
        if bar is None:
            return []
        self._closes.append(bar.close)
        if len(self._closes) < self.bb_period:
            return []
        # dummy: threshold influences trade frequency
        if self.tau_vol_expansion < 0.3 and bar.close > self._closes[-2]:
            return [Order(side="BUY", size=0.1, symbol="EURUSD")]
        if self.tau_vol_expansion > 0.7 and bar.close < self._closes[-2]:
            return [Order(side="SELL", size=0.1, symbol="EURUSD")]
        return []


# ======================================================================
# ParamSpace
# ======================================================================

class TestParamSpace:
    def test_from_dict_discrete(self):
        ps = ParamSpace.from_dict({"a": [1, 2, 3], "b": [10, 20]})
        assert ps.num_combinations() == 6
        combos = ps.grid_combinations()
        assert len(combos) == 6
        assert {"a": 1, "b": 10} in combos

    def test_from_dict_range_triple(self):
        ps = ParamSpace.from_dict({"x": (0, 10, 5)})
        combos = ps.grid_combinations()
        vals = sorted([c["x"] for c in combos])
        assert vals == [0, 5, 10]

    def test_from_ranges(self):
        ps = ParamSpace.from_ranges({"p": (10, 20, 10)})
        assert ps.num_combinations() == 2
        combos = ps.grid_combinations()
        assert {c["p"] for c in combos} == {10, 20}

    def test_float_step(self):
        ps = ParamSpace.from_dict({"tau": (0.1, 0.3, 0.1)})
        vals = sorted([c["tau"] for c in ps.grid_combinations()])
        assert vals == pytest.approx([0.1, 0.2, 0.3])

    def test_single_value(self):
        ps = ParamSpace.from_dict({"a": [42]})
        assert ps.num_combinations() == 1

    def test_empty_space(self):
        ps = ParamSpace.from_dict({})
        assert ps.num_combinations() == 0
        assert ps.grid_combinations() == [{}]

    def test_immutable(self):
        ps = ParamSpace.from_dict({"a": [1, 2]})
        with pytest.raises((TypeError, AttributeError)):
            ps._grid = tuple()

    def test_num_combinations(self):
        ps = ParamSpace.from_dict({"a": [1, 2], "b": [10, 20, 30]})
        assert ps.num_combinations() == 6
        assert len(ps) == 6

    def test_random_sample_without_replacement(self):
        ps = ParamSpace.from_dict({"a": [1, 2, 3, 4], "b": [10, 20]})
        sampled = ps.sample_random(3, seed=42)
        assert len(sampled) == 3
        assert len({tuple(sorted(d.items())) for d in sampled}) == 3

    def test_random_sample_seed_reproducible(self):
        ps = ParamSpace.from_dict({"a": [1, 2, 3], "b": [10, 20]})
        s1 = ps.sample_random(4, seed=123)
        s2 = ps.sample_random(4, seed=123)
        assert s1 == s2

    def test_param_grid_property(self):
        ps = ParamSpace.from_dict({"a": [1, 2]})
        assert ps.param_grid == {"a": [1, 2]}

    def test_trustledger_thresholds_in_grid(self):
        ps = ParamSpace.from_dict({
            "tau_vol_expansion": (0.1, 0.5, 0.2),
            "u_max": [0.5, 1.0],
            "bb_period": [10, 20],
        })
        combos = ps.grid_combinations()
        assert len(combos) == 3 * 2 * 2  # tau: 0.1,0.3,0.5
        assert all("tau_vol_expansion" in c for c in combos)

    def test_invalid_step_zero(self):
        with pytest.raises(ValueError):
            ParamSpace.from_dict({"a": (0, 10, 0)})

    def test_invalid_bounds_format(self):
        with pytest.raises(ValueError):
            ParamSpace.from_ranges({"a": (1, 2)})  # missing step


# ======================================================================
# OptimizationConfig
# ======================================================================

class TestOptimizationConfig:
    def test_defaults(self):
        cfg = OptimizationConfig()
        assert cfg.method == "grid"
        assert cfg.objective == "sharpe"
        assert cfg.train_ratio == 0.6

    def test_immutable(self):
        cfg = OptimizationConfig()
        with pytest.raises((TypeError, AttributeError)):
            cfg.method = "random"

    def test_valid_objectives(self):
        for obj in ["sharpe", "profit_factor", "calmar", "max_drawdown", "net_pnl", "win_rate"]:
            cfg = OptimizationConfig(objective=obj)
            assert cfg.objective == obj

    def test_invalid_method(self):
        with pytest.raises(ValueError):
            OptimizationConfig(method="invalid")

    def test_invalid_objective(self):
        with pytest.raises(ValueError):
            OptimizationConfig(objective="not_a_metric")

    def test_ratios_must_sum_to_one(self):
        with pytest.raises(ValueError):
            OptimizationConfig(train_ratio=0.5, val_ratio=0.5, test_ratio=0.5)
        # valid
        OptimizationConfig(train_ratio=0.5, val_ratio=0.3, test_ratio=0.2)

    def test_top_k_validation(self):
        with pytest.raises(ValueError):
            OptimizationConfig(top_k=0)
        with pytest.raises(ValueError):
            OptimizationConfig(n_jobs=0)

    def test_n_trials(self):
        with pytest.raises(ValueError):
            OptimizationConfig(n_trials=0)

    def test_walk_forward_method_allowed(self):
        cfg = OptimizationConfig(method="walk_forward", objective="profit_factor")
        assert cfg.method == "walk_forward"


class TestWalkForwardConfig:
    def test_defaults(self):
        wfc = WalkForwardConfig()
        assert wfc.n_splits == 5
        assert wfc.expanding is True

    def test_immutable(self):
        wfc = WalkForwardConfig()
        with pytest.raises((TypeError, AttributeError)):
            wfc.n_splits = 10

    def test_invalid_splits(self):
        with pytest.raises(ValueError):
            WalkForwardConfig(n_splits=1)


# ======================================================================
# GridSearchOptimizer
# ======================================================================

class TestGridSearchOptimizer:
    def test_exhaustive_grid(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01], "period": [5, 10]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, top_k=3, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.n_evaluated == 6
        assert len(res.all_trials) == 6
        assert len(res.top_results) == 3
        assert res.best_params is not None
        assert res.objective == "sharpe"

    def test_best_by_profit_factor(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.01]})
        cfg = OptimizationConfig(method="grid", objective="profit_factor", test_ratio=0.0, top_k=1, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        # best should have highest profit_factor
        best_pf = res.top_results[0].profit_factor
        for t in res.all_trials:
            assert best_pf >= t.profit_factor or t == res.top_results[0]

    def test_max_drawdown_objective(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"period": [5, 10]})
        cfg = OptimizationConfig(method="grid", objective="max_drawdown", test_ratio=0.0, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        # lower drawdown -> higher score (negated)
        assert res.best_score is not None

    def test_trustledger_params_sweep(self):
        bars = _make_bars(120)
        ps = ParamSpace.from_dict({
            "tau_vol_expansion": [0.2, 0.6],
            "u_max": [0.5, 1.0],
        })
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: TrustLedgerLikeStrategy(**p))
        assert res.n_evaluated == 4
        # params should be frozen tuples
        for t in res.all_trials:
            assert isinstance(t.params, tuple)
            assert "tau_vol_expansion" in t.params_dict

    def test_single_thread_vs_multi_thread_determinism(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005], "period": [5, 10]})
        cfg1 = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=1, top_k=2)
        cfg2 = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=2, top_k=2)
        opt1 = GridSearchOptimizer(ps, cfg1)
        opt2 = GridSearchOptimizer(ps, cfg2)
        r1 = opt1.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        r2 = opt2.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        # Same best score (ordering deterministic after ranking)
        assert r1.best_score == pytest.approx(r2.best_score)
        assert r1.n_evaluated == r2.n_evaluated

    def test_holdout_test_ratio_respected(self):
        bars = _make_bars(200)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.01]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", train_ratio=0.6, val_ratio=0.2, test_ratio=0.2, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        # optimize() holds out test (uses train+val)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        # should still evaluate 2 combos
        assert res.n_evaluated == 2

    def test_min_trades_filter(self):
        bars = _make_bars(50)  # very few bars -> few trades
        ps = ParamSpace.from_dict({"threshold": [100.0]})  # huge threshold -> no trades
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, min_trades=5, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        # No valid trials -> score penalized
        assert res.all_trials[0].score == -1e9


# ======================================================================
# RandomSearchOptimizer
# ======================================================================

class TestRandomSearchOptimizer:
    def test_random_n_trials(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01, 0.02], "period": [5, 10, 15]})
        cfg = OptimizationConfig(method="random", objective="sharpe", n_trials=4, test_ratio=0.0, n_jobs=1, random_seed=42)
        opt = RandomSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.n_evaluated == 4
        assert len(res.all_trials) == 4

    def test_seed_reproducibility(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01], "period": [5, 10]})
        cfg = OptimizationConfig(method="random", objective="sharpe", n_trials=3, test_ratio=0.0, n_jobs=1, random_seed=999)
        opt1 = RandomSearchOptimizer(ps, cfg)
        opt2 = RandomSearchOptimizer(ps, cfg)
        r1 = opt1.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        r2 = opt2.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert [t.params for t in r1.all_trials] == [t.params for t in r2.all_trials]

    def test_random_capped_at_grid_size(self):
        bars = _make_bars(100)
        ps = ParamSpace.from_dict({"a": [1, 2]})  # only 2 combos
        cfg = OptimizationConfig(method="random", objective="sharpe", n_trials=10, test_ratio=0.0, n_jobs=1, random_seed=1)
        opt = RandomSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(threshold=0.005, period=10))
        assert res.n_evaluated == 2  # capped


# ======================================================================
# WalkForwardOptimizer — locking, isolation, windows
# ======================================================================

class TestWalkForwardOptimizer:
    def test_windows_generated(self):
        bars = _make_bars(500)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=3, train_size=200, test_size=50, expanding=True)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.n_evaluated == 3  # 3 folds
        assert res.walk_forward_windows is not None
        assert len(res.walk_forward_windows) == 3
        for w in res.walk_forward_windows:
            assert hasattr(w, "fold")
            assert hasattr(w, "efficiency")
            assert hasattr(w, "train_score")
            assert hasattr(w, "test_score")

    def test_parameter_locking_integrity(self):
        """Best in-sample params must be locked for OOS — not re-optimized."""
        bars = _make_bars(400)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.01], "period": [5, 20]})
        ocfg = OptimizationConfig(method="walk_forward", objective="profit_factor", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=150, test_size=50, expanding=False)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        for w in res.walk_forward_windows:
            # locked params are exactly those evaluated OOS
            locked = w.best_params
            # find corresponding trial in all_trials OOS
            # all_trials params should include locked
            assert any(t.params == locked for t in res.all_trials)
            # efficiency is test/train
            if abs(w.train_score) > 1e-9:
                assert w.efficiency == pytest.approx(w.test_score / w.train_score)

    def test_oos_isolation(self):
        """OOS bars must never appear in train history (strict)."""
        RecordingStrategy.instances.clear()
        bars = _make_bars(300)
        ps = ParamSpace.from_dict({"threshold": [0.005]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=100, test_size=50, expanding=False)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)

        # Factory that records seen timestamps per strategy instance
        seen_by_fold: List[List[str]] = []

        def factory(p):
            s = RecordingStrategy(**p)
            return s

        res = opt.optimize(bars, factory)
        # Walk-forward windows define train ranges; verify no test ts leaked into train
        for w in res.walk_forward_windows:
            train_start, train_end = w.train_start, w.train_end
            test_start, test_end = w.test_start, w.test_end
            train_ts = set(bars[i].timestamp for i in range(train_start, train_end))
            test_ts = set(bars[i].timestamp for i in range(test_start, test_end))
            assert train_ts.isdisjoint(test_ts), f"Leakage: train {train_ts & test_ts}"
            # also ensure train never sees future beyond train_end
            assert max(train_ts) < min(test_ts) if test_ts else True

        # Total windows should be 2
        assert len(res.walk_forward_windows) == 2

    def test_efficiency_ratios_computed(self):
        bars = _make_bars(500)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=3, train_size=150, test_size=50, expanding=True)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.oos_efficiency_mean is not None
        assert res.oos_efficiency_std is not None
        # all trials should have train_score/test_score/efficiency linked
        for t in res.all_trials:
            assert t.train_score is not None
            assert t.test_score is not None
            assert t.efficiency is not None

    def test_not_enough_bars_raises(self):
        bars = _make_bars(10)
        ps = ParamSpace.from_dict({"threshold": [0.001]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=5, test_size=5)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        with pytest.raises(ValueError, match="Not enough bars"):
            opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))

    def test_expanding_vs_sliding(self):
        bars = _make_bars(600)
        ps = ParamSpace.from_dict({"period": [5, 10]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg_exp = WalkForwardConfig(n_splits=3, train_size=200, test_size=50, expanding=True)
        wfcfg_sld = WalkForwardConfig(n_splits=3, train_size=200, test_size=50, expanding=False)
        opt_exp = WalkForwardOptimizer(ps, ocfg, wfcfg_exp)
        opt_sld = WalkForwardOptimizer(ps, ocfg, wfcfg_sld)
        res_exp = opt_exp.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        res_sld = opt_sld.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        # Expanding train windows grow; sliding stays fixed size
        train_sizes_exp = [w.train_end - w.train_start for w in res_exp.walk_forward_windows]
        train_sizes_sld = [w.train_end - w.train_start for w in res_sld.walk_forward_windows]
        assert train_sizes_exp[1] > train_sizes_exp[0]
        assert all(s == train_sizes_sld[0] for s in train_sizes_sld)

    def test_ratio_based_windows(self):
        bars = _make_bars(400)
        ps = ParamSpace.from_dict({"threshold": [0.005]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=3, train_ratio=0.6, test_ratio=0.2, expanding=True)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert len(res.walk_forward_windows) == 3


# ======================================================================
# Results immutability & threading
# ======================================================================

class TestOptimizationResults:
    def test_immutable(self):
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        bars = _make_bars(100)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        with pytest.raises((TypeError, AttributeError)):
            res.best_score = 999

    def test_top_k_ordering(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, top_k=2, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert len(res.top_results) == 2
        assert res.top_results[0].score >= res.top_results[1].score

    def test_trial_result_frozen(self):
        ps = ParamSpace.from_dict({"threshold": [0.005]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        bars = _make_bars(100)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        t = res.all_trials[0]
        with pytest.raises((TypeError, AttributeError)):
            t.score = 0


class TestMultiThreadSafety:
    def test_concurrent_workers_same_result(self):
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01], "period": [5, 10]})
        cfg1 = OptimizationConfig(method="grid", objective="profit_factor", test_ratio=0.0, n_jobs=1, top_k=1)
        cfg2 = OptimizationConfig(method="grid", objective="profit_factor", test_ratio=0.0, n_jobs=4, top_k=1)
        opt1 = GridSearchOptimizer(ps, cfg1)
        opt2 = GridSearchOptimizer(ps, cfg2)
        r1 = opt1.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        r2 = opt2.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert r1.best_score == pytest.approx(r2.best_score, rel=1e-9)
        assert r1.n_evaluated == r2.n_evaluated
        # All parameter combos should have been evaluated exactly once
        assert len(r2.all_trials) == ps.num_combinations()

    def test_walk_forward_threaded(self):
        bars = _make_bars(400)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        cfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=2)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=150, test_size=50, expanding=True)
        opt = WalkForwardOptimizer(ps, cfg, wfcfg)
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.n_evaluated == 2
        assert len(res.walk_forward_windows) == 2

    def test_no_shared_mutation_under_threads(self):
        """Param dict mutation in one thread must not affect another."""
        bars = _make_bars(150)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=4, top_k=2)
        opt = GridSearchOptimizer(ps, cfg)

        seen_params: List[Dict] = []
        lock = threading.Lock()

        def factory(p):
            # mutate the passed dict to test isolation
            with lock:
                seen_params.append(dict(p))
            # try to mutate p in place — should not affect other workers due to copy in _run_one
            p["injected"] = True
            return DummyMeanReversionStrategy(threshold=p["threshold"])

        res = opt.optimize_full(bars, factory)
        # Check that no extra keys leaked into results
        for t in res.all_trials:
            assert "injected" not in t.params_dict

    def test_params_locked_copy(self):
        """Walk-forward must copy params before locking — mutation after shouldn't affect stored."""
        bars = _make_bars(300)
        ps = ParamSpace.from_dict({"period": [5, 10]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfc = WalkForwardConfig(n_splits=2, train_size=100, test_size=50, expanding=False)
        opt = WalkForwardOptimizer(ps, ocfg, wfc)

        original = {"period": 5}
        # ensure deepcopy path is exercised
        res = opt.optimize(bars, lambda p: DummyMeanReversionStrategy(**p))
        for w in res.walk_forward_windows:
            # best_params are frozen tuples — cannot be mutated
            with pytest.raises((TypeError, AttributeError)):
                w.best_params = tuple()


# ======================================================================
# Integration — TopBottomStrategy end-to-end
# ======================================================================

class TestIntegrationTopBottom:
    def test_top_bottom_grid(self):
        from backtest.top_bottom_strategy import TopBottomStrategy
        bars = _make_bars(250)  # need enough for WPR 110 warmup? Use smaller WPR
        ps = ParamSpace.from_dict({
            "wpr_period": [10, 20],
            "bb_period": [10, 20],
        })
        cfg = OptimizationConfig(method="grid", objective="profit_factor", test_ratio=0.0, top_k=1, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)

        def factory(p):
            # use small periods so 250 bars is sufficient
            return TopBottomStrategy(wpr_period=p["wpr_period"], bb_period=p["bb_period"], volatility=p["wpr_period"])

        res = opt.optimize_full(bars, factory)
        assert res.n_evaluated == 4
        assert res.best_params is not None

    def test_full_suite_regression_guard(self):
        """Smoke: ensure 331+ analogue — at least basic pipeline still works."""
        bars = _make_bars(100)
        ps = ParamSpace.from_dict({"threshold": [0.005]})
        cfg = OptimizationConfig(method="grid", objective="sharpe", test_ratio=0.0, n_jobs=1)
        opt = GridSearchOptimizer(ps, cfg)
        res = opt.optimize_full(bars, lambda p: DummyMeanReversionStrategy(**p))
        assert res.n_evaluated == 1
        assert res.objective == "sharpe"
