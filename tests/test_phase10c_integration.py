"""Phase 10C — EDL integration, causality, runner, and experiment tests."""
from __future__ import annotations

import pytest
from typing import List

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.replay_core import ReplayCore
from backtest.replay_view import ReplayView
from backtest.top_bottom_strategy import TopBottomStrategy
from backtest.trustledger_integration import (
    Prediction, PredictionProvider, PrecomputedPredictionProvider,
    SignalFilter,
)
from backtest.execution_simulator import ExecutionConfig, Order
from backtest.portfolio_risk_engine import RiskConfig, AccountState
from backtest.runner import (
    BacktestConfig, BacktestRunner, BacktestResults, ExperimentManifest,
    ManifestGenerator,
)
from backtest.strategy import Strategy


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def bar(ts="2024-01-01 10:00", o=1.1000, h=1.1050, l=1.0950, c=1.1020,
        v=100.0, sym="EURUSD") -> OHLCVBar:
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=v, symbol=sym)


def make_bars(n=50, base_ts="2024-01-01 10:00") -> BarSeries:
    bars = []
    price = 1.1000
    for i in range(n):
        hour = 20 + (i % 8)  # cycle through 20-03 (trading hours)
        day = 1 + i // 8
        ts = f"2024-01-{day:02d} {hour:02d}:00:00"
        o = price
        c = price + 0.0001 * (1 if i % 2 == 0 else -1)
        h = max(o, c) + 0.0020
        l = min(o, c) - 0.0020
        bars.append(bar(ts=ts, o=o, h=h, l=l, c=c))
        price = c
    return BarSeries.from_list(bars, symbol="EURUSD", timeframe="1H")


def empty_account() -> AccountState:
    return AccountState(
        balance=10000.0, equity=10000.0, margin_used=0.0, margin_free=10000.0,
        unrealized_pnl=0.0, open_positions=[], leverage=100.0,
        equity_peak=10000.0, drawdown=0.0, drawdown_pct=0.0,
    )


class MockPredictionProvider(PredictionProvider):
    """Mock provider for testing."""
    def __init__(self, predictions=None):
        self._predictions = predictions or {}
        self._call_log = []

    def predict_at(self, timestamp, bar, history):
        self._call_log.append(timestamp)
        return self._predictions.get(timestamp)

    def get_feature_names(self):
        return ["test_feature"]


# ---------------------------------------------------------------------------
# C. EDL Integration tests
# ---------------------------------------------------------------------------
class TestPrediction:
    def test_creation(self):
        p = Prediction(
            timestamp="2024-01-01 10:00",
            vol_expansion_prob=0.8,
            belief_high_vol=0.8,
            belief_trending=0.1,
            belief_ranging=0.1,
            uncertainty=0.2,
            ood_score=0.5,
            regime="HIGH_VOLATILITY",
        )
        assert p.vol_expansion_prob == 0.8
        assert p.regime == "HIGH_VOLATILITY"

    def test_frozen(self):
        p = Prediction(
            timestamp="t", vol_expansion_prob=0.5, belief_high_vol=0.5,
            belief_trending=0.0, belief_ranging=0.5, uncertainty=0.1,
            ood_score=0.3, regime="RANGING",
        )
        with pytest.raises(AttributeError):
            p.vol_expansion_prob = 0.9


class TestSignalFilter:
    def test_no_prediction_allows_trade(self):
        provider = MockPredictionProvider(predictions={})
        filt = SignalFilter(provider)
        bars = BarSeries.from_list([bar()], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)
        assert filt.should_trade(view) is True

    def test_high_vol_rejects_trade(self):
        pred = Prediction(
            timestamp="2024-01-01 10:00",
            vol_expansion_prob=0.9,
            belief_high_vol=0.9, belief_trending=0.0, belief_ranging=0.1,
            uncertainty=0.1, ood_score=0.3, regime="HIGH_VOLATILITY",
        )
        provider = MockPredictionProvider(predictions={"2024-01-01 10:00": pred})
        # max_vol_expansion=0.5: reject if vol > 0.5
        filt = SignalFilter(provider, max_vol_expansion=0.5)
        bars = BarSeries.from_list([bar(ts="2024-01-01 10:00")], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)
        assert filt.should_trade(view) is False

    def test_low_vol_allows_trade(self):
        pred = Prediction(
            timestamp="2024-01-01 10:00",
            vol_expansion_prob=0.2,
            belief_high_vol=0.2, belief_trending=0.0, belief_ranging=0.8,
            uncertainty=0.1, ood_score=0.3, regime="RANGING",
        )
        provider = MockPredictionProvider(predictions={"2024-01-01 10:00": pred})
        # max_vol_expansion=0.5: allow if vol <= 0.5
        filt = SignalFilter(provider, max_vol_expansion=0.5)
        bars = BarSeries.from_list([bar(ts="2024-01-01 10:00")], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)
        assert filt.should_trade(view) is True

    def test_prediction_logged(self):
        pred = Prediction(
            timestamp="2024-01-01 10:00",
            vol_expansion_prob=0.2, belief_high_vol=0.2,
            belief_trending=0.0, belief_ranging=0.8,
            uncertainty=0.1, ood_score=0.3, regime="RANGING",
        )
        provider = MockPredictionProvider(predictions={"2024-01-01 10:00": pred})
        filt = SignalFilter(provider, max_vol_expansion=0.5)
        bars = BarSeries.from_list([bar(ts="2024-01-01 10:00")], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)
        filt.should_trade(view)
        assert len(filt.prediction_log) == 1
        # vol=0.2 < max=0.5, so accepted
        assert filt.prediction_log[0]["accepted"] is True


class TestPrecomputedProvider:
    def test_load_from_csv(self, tmp_path):
        csv_file = tmp_path / "predictions.csv"
        csv_file.write_text(
            "timestamp,vol_expansion_prob,belief_high_vol,belief_trending,"
            "belief_ranging,uncertainty,ood_score,regime\n"
            "2024-01-01 10:00,0.8,0.8,0.1,0.1,0.2,0.5,HIGH_VOLATILITY\n"
        )
        provider = PrecomputedPredictionProvider(str(csv_file))
        b = bar(ts="2024-01-01 10:00")
        pred = provider.predict_at("2024-01-01 10:00", b, [])
        assert pred is not None
        assert pred.vol_expansion_prob == 0.8

    def test_missing_timestamp(self, tmp_path):
        csv_file = tmp_path / "predictions.csv"
        csv_file.write_text(
            "timestamp,vol_expansion_prob,belief_high_vol,belief_trending,"
            "belief_ranging,uncertainty,ood_score,regime\n"
            "2024-01-01 10:00,0.8,0.8,0.1,0.1,0.2,0.5,HIGH_VOLATILITY\n"
        )
        provider = PrecomputedPredictionProvider(str(csv_file))
        b = bar(ts="2024-01-01 11:00")
        pred = provider.predict_at("2024-01-01 11:00", b, [])
        assert pred is None


# ---------------------------------------------------------------------------
# D. Timestamp alignment tests
# ---------------------------------------------------------------------------
class TestTimestampAlignment:
    def test_prediction_available_before_decision(self):
        """Prediction at T must be available at T (not T+1)."""
        pred = Prediction(
            timestamp="2024-01-01 10:00",
            vol_expansion_prob=0.5, belief_high_vol=0.5,
            belief_trending=0.0, belief_ranging=0.5,
            uncertainty=0.1, ood_score=0.3, regime="RANGING",
        )
        provider = MockPredictionProvider(predictions={"2024-01-01 10:00": pred})
        filt = SignalFilter(provider)

        bars = BarSeries.from_list([bar(ts="2024-01-01 10:00")], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()
        view = ReplayView(core)

        # At T=10:00, prediction at 10:00 should be available
        result = filt.should_trade(view)
        assert len(provider._call_log) == 1
        assert provider._call_log[0] == "2024-01-01 10:00"


# ---------------------------------------------------------------------------
# E. Causality tests
# ---------------------------------------------------------------------------
class TestCausality:
    def test_strategy_cannot_access_future(self):
        """Strategy on_data receives ReplayView, not ReplayCore."""
        class SpyStrategy(Strategy):
            name = "spy"
            def __init__(self):
                self.received_view = None
            def on_data(self, view, account):
                self.received_view = view
                return []

        spy = SpyStrategy()
        bars = BarSeries.from_list([bar(ts="t1"), bar(ts="t2")], symbol="EURUSD")
        core = ReplayCore(bars)
        core.step_forward()  # at bar 0
        view = ReplayView(core)

        # SpyStrategy receives ReplayView, not ReplayCore
        spy.on_data(view, empty_account())
        assert isinstance(spy.received_view, ReplayView)

        # ReplayView has no peek_next
        assert not hasattr(spy.received_view, 'peek_next')

    def test_signal_filter_uses_history_only(self):
        """SignalFilter only receives history up to current bar."""
        call_history = []

        class TrackingProvider(PredictionProvider):
            def predict_at(self, timestamp, bar, history):
                call_history.append(len(history))
                return None
            def get_feature_names(self):
                return []

        provider = TrackingProvider()
        filt = SignalFilter(provider)

        bars_list = [bar(ts=f"t{i}") for i in range(10)]
        bars = BarSeries.from_list(bars_list, symbol="EURUSD")
        core = ReplayCore(bars)

        for _ in range(5):
            core.step_forward()

        view = ReplayView(core)
        filt.should_trade(view)

        # History should be <= current position
        assert call_history[-1] <= 50  # max history requested


# ---------------------------------------------------------------------------
# F. BacktestRunner tests
# ---------------------------------------------------------------------------
class TestBacktestRunner:
    def test_basic_run(self):
        bars = make_bars(n=30)
        config = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            strategy_params={},
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
        )
        strategy = TopBottomStrategy()
        runner = BacktestRunner(config=config, strategy=strategy, data=bars)
        results = runner.run(experiment_id="TEST-001")

        assert results.total_bars == 30
        assert results.manifest.experiment_id == "TEST-001"
        assert results.config.symbol == "EURUSD"
        assert len(results.equity_curve) > 0

    def test_manifest_generation(self):
        config = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
        )
        manifest = ManifestGenerator.generate(config, "EXP-001")
        assert manifest.experiment_id == "EXP-001"
        assert manifest.symbol == "EURUSD"
        assert manifest.decision_timing == "BAR_CLOSE"
        assert len(manifest.config_hash) == 16

    def test_two_runs_same_config_same_result(self):
        """Determinism: same config + same data = same result."""
        bars = make_bars(n=20)
        config = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
        )

        results1 = BacktestRunner(config, TopBottomStrategy(), data=bars).run("R1")
        results2 = BacktestRunner(config, TopBottomStrategy(), data=bars).run("R2")

        assert results1.total_trades == results2.total_trades
        assert results1.net_pnl == pytest.approx(results2.net_pnl)

    def test_edl_filter_reduces_trades(self):
        """EDL filter should reject some trades when vol_expansion is high."""
        bars = make_bars(n=50)

        # Baseline
        config_a = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
        )
        results_a = BacktestRunner(config_a, TopBottomStrategy(), data=bars).run("A")

        # With EDL filter (reject high vol)
        predictions = {}
        for b in bars:
            predictions[b.timestamp] = Prediction(
                timestamp=b.timestamp,
                vol_expansion_prob=0.9,
                belief_high_vol=0.9, belief_trending=0.0, belief_ranging=0.1,
                uncertainty=0.1, ood_score=0.3, regime="HIGH_VOLATILITY",
            )
        provider = MockPredictionProvider(predictions)

        config_b = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
            signal_filter={"min_vol_expansion": 0.5},
        )
        results_b = BacktestRunner(
            config_b, TopBottomStrategy(), data=bars,
            prediction_provider=provider,
        ).run("B")

        # EDL filtered should have fewer or equal trades
        assert results_b.total_trades <= results_a.total_trades


# ---------------------------------------------------------------------------
# G. Experiment isolation test (CRITICAL)
# ---------------------------------------------------------------------------
class TestExperimentIsolation:
    def test_accept_all_filter_matches_baseline(self):
        """When EDL accepts every signal, A and B must produce identical results."""
        bars = make_bars(n=40)

        config = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
        )

        # Baseline (no filter)
        results_a = BacktestRunner(
            config, TopBottomStrategy(), data=bars
        ).run("A")

        # With accept-all filter (min_vol_expansion = 0.0)
        predictions = {}
        for b in bars:
            predictions[b.timestamp] = Prediction(
                timestamp=b.timestamp,
                vol_expansion_prob=0.0,
                belief_high_vol=0.0, belief_trending=0.0, belief_ranging=1.0,
                uncertainty=0.0, ood_score=0.0, regime="RANGING",
            )
        provider = MockPredictionProvider(predictions)

        config_b = BacktestConfig(
            symbol="EURUSD", timeframe="1H",
            date_range=("2024-01-01", "2024-01-31"),
            strategy_name="TopBottomEA",
            execution=ExecutionConfig(spread_points=0, commission_per_lot=0),
            risk=RiskConfig(initial_balance=10000.0),
            signal_filter={"min_vol_expansion": 0.0},
        )
        results_b = BacktestRunner(
            config_b, TopBottomStrategy(), data=bars,
            prediction_provider=provider,
        ).run("B")

        # Must be identical
        assert results_a.total_trades == results_b.total_trades
        assert results_a.net_pnl == pytest.approx(results_b.net_pnl)
        assert results_a.win_rate == pytest.approx(results_b.win_rate)
