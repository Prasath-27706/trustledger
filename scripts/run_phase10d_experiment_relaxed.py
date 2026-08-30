#!/usr/bin/env python3
"""Run three-arm experiment with relaxed EA parameters for meaningful signal count."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backtest.data_engine import DataEngine
from backtest.top_bottom_strategy import TopBottomStrategy
from backtest.experiment import ExperimentRunner, ArmConfig, RFPredictionProvider
from backtest.report import ReportGenerator
from backtest.analytics import AnalyticsEngine

def main():
    # Load 1H data
    data_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "data", "multi_tf", "EURUSD_1H.csv")
    print(f"Loading data from {data_path}...")
    engine = DataEngine()
    bars = engine.load_csv(data_path, symbol="EURUSD", timeframe="1H")
    print(f"Loaded {len(bars)} bars")

    # Experiment config
    config = {
        "initial_balance": 10000.0,
        "spread_points": 0,
        "commission_per_lot": 0,
    }

    # Run with default EA (strict conditions)
    print("\n--- Default EA (strict conditions) ---")
    runner = ExperimentRunner(bars, config, rf_threshold=0.75, edl_threshold=0.75)
    results = runner.run(verbose=False)
    print(f"Trades: A={results.arm_a.financial.total_trades}, B={results.arm_b.financial.total_trades}, C={results.arm_c.financial.total_trades}")

    # Run with relaxed EA parameters
    print("\n--- Relaxed EA (wider WPR thresholds for more signals) ---")
    # Create custom experiment with relaxed EA
    from backtest.replay_core import ReplayCore
    from backtest.replay_view import ReplayView
    from backtest.execution_simulator import ExecutionSimulator, ExecutionConfig, Order
    from backtest.portfolio_risk_engine import PortfolioRiskEngine, RiskConfig, AccountState
    from backtest.trustledger_integration import SignalFilter

    exec_config = ExecutionConfig(spread_points=0, commission_per_lot=0)
    risk_config = RiskConfig(initial_balance=10000.0)

    def run_arm(strategy, filter_config=None, name=""):
        exec_sim = ExecutionSimulator(exec_config)
        portfolio = PortfolioRiskEngine(risk_config, exec_config)
        signal_filter = None
        if filter_config:
            signal_filter = SignalFilter(**filter_config)

        core = ReplayCore(bars)
        view = ReplayView(core)
        equity_curve = []
        signal_log = []
        rejected_signals = []

        strategy.on_start(view, bars)

        for i in range(len(bars)):
            bar = core.step_forward()
            if bar is None:
                break
            view = ReplayView(core)
            account = portfolio.get_account_state(price=bar.close)

            for pos in list(portfolio.positions):
                result = exec_sim.resolve_sl_tp(pos, bar)
                if result is not None:
                    reason, price = result
                    portfolio.close_position(pos.ticket, price, bar.timestamp, reason)

            try:
                orders = strategy.on_data(view, account)
            except Exception:
                orders = []

            for order in orders:
                if signal_filter:
                    accepted = signal_filter.should_trade(view)
                    pred = signal_filter.get_prediction(view)
                    prob = pred.vol_expansion_prob if pred else None
                    sig = {"timestamp": bar.timestamp, "side": order.side, "accepted": accepted, "probability": prob}
                    if not accepted:
                        rejected_signals.append(sig)
                    signal_log.append(sig)
                    if not accepted:
                        continue

                next_bar = core.peek_next()
                if next_bar is None:
                    continue
                fill = exec_sim.fill_market(order, bar, next_bar)
                portfolio.apply_fill(fill)

            eq = portfolio.get_account_state(price=bar.close)
            equity_curve.append(eq.equity)

        last_bar = bars[-1]
        for pos in list(portfolio.positions):
            portfolio.close_position(pos.ticket, last_bar.close, last_bar.timestamp, "END")
        final = portfolio.get_account_state(price=last_bar.close)
        equity_curve.append(final.equity)

        analytics = AnalyticsEngine()
        financial = analytics.compute_financial(
            portfolio.closed_trades, equity_curve,
            10000.0, final.equity,
        )
        return financial, signal_log, rejected_signals

    # Relaxed EA: wider WPR range, skip time filter
    strategy_a = TopBottomStrategy(wpr_oversold=85, wpr_overbought=15)
    # Override time filter to always allow
    strategy_a._check_time = lambda bar: True

    strategy_b = TopBottomStrategy(wpr_oversold=85, wpr_overbought=15)
    strategy_b._check_time = lambda bar: True

    strategy_c = TopBottomStrategy(wpr_oversold=85, wpr_overbought=15)
    strategy_c._check_time = lambda bar: True

    # RF provider
    rf_provider = RFPredictionProvider(threshold=0.75)

    fin_a, sig_a, rej_a = run_arm(strategy_a, name="A")
    fin_b, sig_b, rej_b = run_arm(strategy_b, {
        "provider": rf_provider,
        "max_vol_expansion": 0.75,
    }, name="B")

    # For EDL, use the same RF provider (since we don't have EDL model loaded)
    # This tests the filtering mechanism; EDL model would be plugged in separately
    fin_c, sig_c, rej_c = run_arm(strategy_c, {
        "provider": rf_provider,
        "max_vol_expansion": 0.75,
    }, name="C")

    print(f"\n{'Metric':<20} {'A Baseline':>12} {'B RF':>12} {'C EDL':>12}")
    print("-"*60)
    print(f"{'Trades':<20} {fin_a.total_trades:>12} {fin_b.total_trades:>12} {fin_c.total_trades:>12}")
    print(f"{'Net P&L':<20} {'${:,.2f}'.format(fin_a.net_pnl):>12} {'${:,.2f}'.format(fin_b.net_pnl):>12} {'${:,.2f}'.format(fin_c.net_pnl):>12}")
    print(f"{'Win Rate':<20} {fin_a.win_rate:>11.1%} {fin_b.win_rate:>11.1%} {fin_c.win_rate:>11.1%}")
    print(f"{'Profit Factor':<20} {fin_a.profit_factor:>12.2f} {fin_b.profit_factor:>12.2f} {fin_c.profit_factor:>12.2f}")
    print(f"{'Max Drawdown':<20} {'${:,.2f}'.format(fin_a.max_drawdown):>12} {'${:,.2f}'.format(fin_b.max_drawdown):>12} {'${:,.2f}'.format(fin_c.max_drawdown):>12}")
    print(f"{'Sharpe':<20} {fin_a.sharpe_ratio:>12.2f} {fin_b.sharpe_ratio:>12.2f} {fin_c.sharpe_ratio:>12.2f}")
    print(f"{'Sortino':<20} {fin_a.sortino_ratio:>12.2f} {fin_b.sortino_ratio:>12.2f} {fin_c.sortino_ratio:>12.2f}")

    # Signal analysis
    print(f"\nRF signals: {len(sig_b)} total, {len(rej_b)} rejected")
    if sig_b:
        accepted = [s for s in sig_b if s.get("accepted", True)]
        print(f"  Accepted: {len(accepted)}, Rejected: {len(rej_b)}")
        if rej_b:
            rej_pnls = [s.get("pnl", 0) for s in rej_b if "pnl" in s]
            if rej_pnls:
                rej_wr = len([p for p in rej_pnls if p > 0]) / len(rej_pnls)
                print(f"  Rejected win rate: {rej_wr:.1%}")

    print(f"\nEA signals: A={len(sig_a)}, B={len(sig_b)}, C={len(sig_c)}")
    print(f"Rejected: A={len(rej_a)}, B={len(rej_b)}, C={len(rej_c)}")

if __name__ == "__main__":
    main()
