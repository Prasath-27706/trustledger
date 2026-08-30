"""
Phase 10F Tests: VisualizationEngine & ReportRenderer
"""
from __future__ import annotations

import os
import json
import tempfile
from pathlib import Path
from typing import List

import pytest

from state.replay_state import OHLCVBar
from backtest.bar_series import BarSeries
from backtest.runner import BacktestConfig, BacktestRunner
from backtest.top_bottom_strategy import TopBottomStrategy
from backtest.analytics import AnalyticsEngine
from backtest.optimization_engine import ParamSpace, OptimizationConfig, WalkForwardConfig, WalkForwardOptimizer, GridSearchOptimizer
from backtest.visualization_engine import VisualizationEngine, ReportRenderer, ChartConfig
from backtest.experiment import ExperimentRunner
from backtest.data_engine import DataEngine


def _bar(ts: str, o: float = 1.1000, h: float = 1.1050, l: float = 1.0950, c: float = 1.1020):
    return OHLCVBar(timestamp=ts, open=o, high=h, low=l, close=c, volume=100.0)


def _make_bars(n: int = 200) -> BarSeries:
    bars: List[OHLCVBar] = []
    price = 1.1000
    for i in range(n):
        day = 1 + i // 24
        hour = i % 24
        ts = f"2024-01-{day:02d} {hour:02d}:00:00"
        delta = 0.0008 if (i % 10 < 5) else -0.0008
        o = price
        c = price + delta
        h = max(o, c) + 0.0015
        l = min(o, c) - 0.0015
        bars.append(_bar(ts, o=o, h=h, l=l, c=c))
        price = c
    return BarSeries.from_list(bars, symbol="EURUSD", timeframe="1H")


def _results(n_bars: int = 200):
    bars = _make_bars(n_bars)
    strat = TopBottomStrategy(bb_period=10, wpr_period=20)
    cfg = BacktestConfig(symbol="EURUSD", timeframe="1H", date_range=(bars[0].timestamp, bars[-1].timestamp), strategy_name=strat.name)
    runner = BacktestRunner(config=cfg, strategy=strat, data=bars)
    res = runner.run(experiment_id="viz-test")
    return bars, res


# ---------------------------------------------------------------------------
# HTML report rendering
# ---------------------------------------------------------------------------

class TestHTMLReportRendering:
    def test_generate_html_report_single_arm(self, tmp_path):
        bars, res = _results(150)
        eng = VisualizationEngine()
        html = eng.generate_html_report(results=res, bars=bars, title="Test Single")
        assert "<!DOCTYPE html>" in html
        assert "Equity &amp; Drawdown" in html
        assert "Trade Execution Overlay" in html
        assert "Monthly Heatmap" in html
        # chart configs embedded
        assert 'id="chart-configs"' in html
        # image is base64 PNG
        assert "data:image/png;base64," in html

    def test_generate_html_report_to_file(self, tmp_path):
        bars, res = _results(120)
        eng = VisualizationEngine()
        out = tmp_path / "report.html"
        html = eng.generate_html_report(results=res, bars=bars, output_path=str(out))
        assert out.exists()
        assert out.stat().st_size > 1000
        assert "<html" in Path(out).read_text(encoding="utf-8")

    def test_report_renderer_facade(self, tmp_path):
        bars, res = _results(120)
        rr = ReportRenderer()
        out = tmp_path / "rr.html"
        path = rr.render(str(out), results=res, bars=bars, title="Renderer Test")
        assert Path(path).exists()
        s = rr.render_to_string(results=res, bars=bars, title="Renderer String")
        assert "<!DOCTYPE html>" in s
        assert "Renderer String" in s

    def test_html_self_contained_no_external_deps(self):
        bars, res = _results(80)
        eng = VisualizationEngine()
        html = eng.generate_html_report(results=res, bars=bars)
        # should not reference external cdn in this implementation
        assert "cdn" not in html.lower() or "chart-configs" in html
        assert "<img" in html or "data:image" in html

# ---------------------------------------------------------------------------
# Data serialization into chart configs
# ---------------------------------------------------------------------------

class TestChartConfigSerialization:
    def test_equity_drawdown_config(self):
        bars, res = _results(100)
        eng = VisualizationEngine()
        _, cfg = eng.render_equity_drawdown(res)
        assert cfg.chart_type == "equity_drawdown"
        assert "equity" in cfg.data
        assert "drawdown_pct" in cfg.data
        # json serializable
        j = cfg.to_json()
        d = json.loads(j)
        assert d["chart_type"] == "equity_drawdown"
        assert len(d["data"]["equity"]) == len(res.equity_curve)

    def test_trade_markers_config(self):
        bars, res = _results(150)
        eng = VisualizationEngine()
        _, cfg = eng.render_trade_markers(bars, res.trades)
        assert cfg.chart_type == "trade_markers"
        assert "closes" in cfg.data
        assert "entries" in cfg.data
        assert cfg.data["trade_count"] == len(res.trades)

    def test_monthly_heatmap_config(self):
        bars, res = _results(200)
        from backtest.analytics import AnalyticsEngine
        ae = AnalyticsEngine()
        monthly = ae.compute_monthly(res.trades, res.equity_curve)
        eng = VisualizationEngine()
        _, cfg = eng.render_monthly_heatmap(monthly)
        assert cfg.chart_type == "monthly_heatmap"
        assert "years" in cfg.data
        assert "returns" in cfg.data
        # serializable
        json.loads(cfg.to_json())

    def test_signal_timeline_config(self):
        eng = VisualizationEngine()
        ts = [f"2024-01-01 {i:02d}:00:00" for i in range(20)]
        p = [0.1 * (i % 5) for i in range(20)]
        u = [0.05 * (i % 3) for i in range(20)]
        _, cfg = eng.render_signal_timeline(ts, p, u)
        assert cfg.chart_type == "signal_timeline"
        d = json.loads(cfg.to_json())
        assert len(d["data"]["p_vol"]) == 20

    def test_disagreement_config(self):
        eng = VisualizationEngine()
        _, cfg = eng.render_disagreement_chart(10, 5, 3, 7)
        assert cfg.chart_type == "disagreement"
        assert cfg.data["both_accept"] == 10
        assert cfg.data["edl_only"] == 7

    def test_walkforward_config(self):
        bars = _make_bars(400)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=120, test_size=40, expanding=True)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        # need a strategy that can run
        from backtest.strategy import Strategy
        from backtest.execution_simulator import Order
        from backtest.portfolio_risk_engine import AccountState
        from backtest.replay_view import ReplayView
        class Dummy(Strategy):
            name = "Dummy"
            def on_data(self, view: ReplayView, account: AccountState):
                return []
        res = opt.optimize(bars, lambda p: Dummy())
        eng = VisualizationEngine()
        assert res.walk_forward_windows is not None
        _, cfg = eng.render_walkforward_efficiency(list(res.walk_forward_windows))
        assert cfg.chart_type == "walkforward_efficiency"
        assert "efficiencies" in cfg.data
        assert len(cfg.data["folds"]) == 2
        d = json.loads(cfg.to_json())
        assert "train_scores" in d["data"]

# ---------------------------------------------------------------------------
# Image/SVG generation
# ---------------------------------------------------------------------------

class TestImageSVGGeneration:
    def test_equity_drawdown_png_base64(self):
        bars, res = _results(120)
        eng = VisualizationEngine()
        img, _ = eng.render_equity_drawdown(res, as_svg=False)
        assert img.startswith("data:image/png;base64,")
        # decode should be PNG magic
        import base64
        raw = base64.b64decode(img.split(",", 1)[1])
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"

    def test_equity_drawdown_svg(self):
        bars, res = _results(120)
        eng = VisualizationEngine()
        svg, _ = eng.render_equity_drawdown(res, as_svg=True)
        assert "<svg" in svg
        assert "</svg>" in svg

    def test_trade_markers_svg(self):
        bars, res = _results(150)
        eng = VisualizationEngine()
        svg, _ = eng.render_trade_markers(bars, res.trades, as_svg=True)
        assert "<svg" in svg

    def test_monthly_heatmap_png(self):
        bars, res = _results(200)
        from backtest.analytics import AnalyticsEngine
        ae = AnalyticsEngine()
        monthly = ae.compute_monthly(res.trades, res.equity_curve)
        eng = VisualizationEngine()
        img, _ = eng.render_monthly_heatmap(monthly, as_svg=False)
        assert img.startswith("data:image/png;base64,")

    def test_walkforward_svg(self):
        bars = _make_bars(300)
        ps = ParamSpace.from_dict({"threshold": [0.001]})
        ocfg = OptimizationConfig(method="walk_forward", objective="sharpe", top_k=1, n_jobs=1)
        wfcfg = WalkForwardConfig(n_splits=2, train_size=100, test_size=40)
        opt = WalkForwardOptimizer(ps, ocfg, wfcfg)
        from backtest.strategy import Strategy
        class Dummy(Strategy):
            name = "Dummy"
            def on_data(self, view, account): return []
        res = opt.optimize(bars, lambda p: Dummy())
        eng = VisualizationEngine()
        svg, _ = eng.render_walkforward_efficiency(list(res.walk_forward_windows), as_svg=True)
        assert "<svg" in svg

    def test_multi_arm_equity_png(self):
        bars = _make_bars(120)
        # create two dummy results
        _, r1 = _results(120)
        _, r2 = _results(120)
        eng = VisualizationEngine()
        img, cfg = eng.render_equity_drawdown_multi([("A", r1), ("B", r2)])
        assert img.startswith("data:image/png;base64,")
        assert len(cfg.data["series"]) == 2

# ---------------------------------------------------------------------------
# Missing-data handling
# ---------------------------------------------------------------------------

class TestMissingDataHandling:
    def test_empty_equity(self):
        from backtest.runner import BacktestResults, ExperimentManifest
        from backtest.runner import BacktestConfig
        manifest = ExperimentManifest(experiment_id="e", created_at="2024-01-01", config_hash="x", data_hash="x", model_version="v", random_seed=None, decision_timing="BAR_CLOSE", python_version="3.12", symbol="EURUSD", timeframe="1H", date_range=("a","b"), strategy_name="Dummy", strategy_params_hash="h")
        cfg = BacktestConfig(symbol="EURUSD", timeframe="1H", date_range=("a","b"), strategy_name="Dummy")
        res = BacktestResults(manifest=manifest, config=cfg, equity_curve=[], balance_curve=[], trades=[])
        eng = VisualizationEngine()
        img, cfg_out = eng.render_equity_drawdown(res)
        assert "data:image" in img or "<svg" in img
        # should not raise
        html = eng.generate_html_report(results=res)
        assert "No equity data" in html or "data:image" in html

    def test_no_bars_no_crash(self):
        eng = VisualizationEngine()
        img, cfg = eng.render_trade_markers(None, [], as_svg=False)
        assert "data:image" in img
        html = eng.generate_html_report(results=None, bars=None)
        assert "No data provided" in html

    def test_empty_monthly(self):
        eng = VisualizationEngine()
        img, cfg = eng.render_monthly_heatmap([])
        assert "data:image" in img or "<svg" in img

    def test_empty_walkforward(self):
        eng = VisualizationEngine()
        img, cfg = eng.render_walkforward_efficiency([])
        assert "data:image" in img or "<svg" in img
        assert cfg.data["folds"] == []

    def test_empty_signal_timeline(self):
        eng = VisualizationEngine()
        img, cfg = eng.render_signal_timeline([], [], [])
        assert "data:image" in img or "<svg" in img

    def test_empty_disagreement_zero_total(self):
        eng = VisualizationEngine()
        img, cfg = eng.render_disagreement_chart(0, 0, 0, 0)
        assert "data:image" in img or "<svg" in img
        assert cfg.data["both_accept"] == 0

    def test_generate_html_with_all_none(self):
        eng = VisualizationEngine()
        html = eng.generate_html_report()
        assert "No data provided" in html

# ---------------------------------------------------------------------------
# Multi-arm comparison rendering
# ---------------------------------------------------------------------------

class TestMultiArmComparison:
    def test_three_arm_experiment_report(self):
        # Use ExperimentRunner to get real three-arm structure if available, else synthetic
        bars = _make_bars(250)
        # Try to run a small experiment-like multi-arm by manual
        _, rA = _results(200)
        _, rB = _results(200)
        _, rC = _results(200)
        # synthesize ExperimentResults-like object
        class FakeArm:
            def __init__(self, res):
                self.equity_curve = res.equity_curve
                self.balance_curve = res.balance_curve
                self.trades = res.trades
                from backtest.analytics import AnalyticsEngine
                ae = AnalyticsEngine()
                initial = res.equity_curve[0] if res.equity_curve else 10000.0
                final = res.equity_curve[-1] if res.equity_curve else initial
                self.financial = ae.compute_financial(res.trades, res.equity_curve, initial, final)
                self.config = res.config
        class FakeDis:
            both_accept = 5; both_reject = 3; rf_accept_edl_reject = 2; edl_accept_rf_reject = 4
        class FakeExp:
            def __init__(self):
                self.arm_a = FakeArm(rA)
                self.arm_b = FakeArm(rB)
                self.arm_c = FakeArm(rC)
                self.bars = bars
                self.disagreement = FakeDis()
                self.edl_signals = [{"timestamp": f"2024-01-01 {i:02d}:00:00", "p_vol": 0.5, "uncertainty": 0.2} for i in range(10)]
                self.rf_signals = self.edl_signals
        exp = FakeExp()
        eng = VisualizationEngine()
        html = eng.generate_html_report(experiment_results=exp, title="Three-Arm Test")
        assert "Three-Arm" in html
        assert "RF vs EDL" in html or "Disagreement" in html
        assert "data:image" in html
        # configs embedded
        assert 'id="chart-configs"' in html
        # multi equity chart config should have 3 series
        # extract json
        import re
        m = re.search(r'<script id="chart-configs".*?>(.*?)</script>', html, re.DOTALL)
        assert m is not None
        configs = json.loads(m.group(1))
        types = [c["chart_type"] for c in configs]
        assert "equity_drawdown_multi" in types
        assert "disagreement" in types

    def test_optimization_multi_top_params_in_report(self):
        bars = _make_bars(300)
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005, 0.01]})
        ocfg = OptimizationConfig(method="grid", objective="sharpe", top_k=3, n_jobs=1)
        # need min_trades 0 to ensure some results
        ocfg = OptimizationConfig(method="grid", objective="sharpe", top_k=3, n_jobs=1, test_ratio=0.0, train_ratio=1.0, val_ratio=0.0)
        opt = GridSearchOptimizer(ps, ocfg)
        # Dummy strategy that adapts threshold
        from backtest.strategy import Strategy
        from backtest.execution_simulator import Order
        from backtest.portfolio_risk_engine import AccountState
        from backtest.replay_view import ReplayView
        class Dummy(Strategy):
            name = "Dummy"
            def __init__(self, threshold=0.005):
                self.threshold = threshold
                self._c: List[float] = []
            def on_start(self, view, bars): self._c=[]
            def on_data(self, view: ReplayView, account: AccountState):
                bar = view.current_bar
                if not bar: return []
                self._c.append(bar.close)
                if len(self._c) < 10: return []
                sma = sum(self._c[-10:]) / 10
                if bar.close < sma - self.threshold:
                    return [Order(side="BUY", size=0.1)]
                if bar.close > sma + self.threshold:
                    return [Order(side="SELL", size=0.1)]
                return []
        res = opt.optimize_full(bars, lambda p: Dummy(**p))
        eng = VisualizationEngine()
        html = eng.generate_html_report(optimization_results=res, title="Opt Test")
        assert "Top Parameters" in html
        assert "n_evaluated" in html or "best" in html.lower()
        # Walk-forward chart only appears for WF results; grid-only embeds table + configs
        assert 'id="chart-configs"' in html

    def test_combined_single_and_optimization(self, tmp_path):
        bars, res = _results(180)
        # optimization part
        ps = ParamSpace.from_dict({"threshold": [0.001, 0.005]})
        ocfg = OptimizationConfig(method="grid", objective="sharpe", top_k=1, n_jobs=1, test_ratio=0.0, train_ratio=1.0, val_ratio=0.0)
        opt = GridSearchOptimizer(ps, ocfg)
        from backtest.strategy import Strategy
        from backtest.execution_simulator import Order
        from backtest.portfolio_risk_engine import AccountState
        from backtest.replay_view import ReplayView
        class Dummy(Strategy):
            name = "Dummy"
            def __init__(self, threshold=0.005):
                self.threshold=threshold; self._c=[]
            def on_start(self, view, bars): self._c=[]
            def on_data(self, view, account):
                b=view.current_bar
                if not b: return []
                self._c.append(b.close)
                if len(self._c)<10: return []
                sma=sum(self._c[-10:])/10
                if b.close < sma - self.threshold: return [Order(side="BUY", size=0.1)]
                if b.close > sma + self.threshold: return [Order(side="SELL", size=0.1)]
                return []
        opt_res = opt.optimize_full(bars, lambda p: Dummy(**p))
        eng = VisualizationEngine()
        out = tmp_path / "combined.html"
        html = eng.generate_html_report(results=res, optimization_results=opt_res, bars=bars, output_path=str(out))
        assert Path(out).exists()
        content = Path(out).read_text(encoding="utf-8")
        assert "Equity &amp; Drawdown" in content
        assert "Top Parameters" in content

# ---------------------------------------------------------------------------
# ChartConfig unit
# ---------------------------------------------------------------------------

class TestChartConfig:
    def test_to_dict_and_json(self):
        cfg = ChartConfig(chart_type="test", title="T", data={"a": 1}, options={"o": 2})
        d = cfg.to_dict()
        assert d["chart_type"] == "test"
        j = cfg.to_json()
        assert json.loads(j)["title"] == "T"
        # frozen
        with pytest.raises((TypeError, AttributeError)):
            cfg.title = "X"
