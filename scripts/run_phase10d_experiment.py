#!/usr/bin/env python3
"""Run the three-arm controlled experiment on 1H EURUSD data."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backtest.data_engine import DataEngine
from backtest.experiment import ExperimentRunner
from backtest.report import ReportGenerator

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

    # Run three-arm experiment
    print("\nRunning three-arm experiment (A=baseline, B=RF filter, C=EDL filter)...")
    runner = ExperimentRunner(bars, config, rf_threshold=0.75, edl_threshold=0.75)
    results = runner.run(verbose=True)

    # Print summary
    print("\n" + "="*60)
    print("EXPERIMENT RESULTS SUMMARY")
    print("="*60)
    a = results.arm_a.financial
    b = results.arm_b.financial
    c = results.arm_c.financial
    print(f"\n{'Metric':<20} {'A Baseline':>12} {'B RF':>12} {'C EDL':>12}")
    print("-"*60)
    print(f"{'Trades':<20} {a.total_trades:>12} {b.total_trades:>12} {c.total_trades:>12}")
    print(f"{'Net P&L':<20} {'${:,.2f}'.format(a.net_pnl):>12} {'${:,.2f}'.format(b.net_pnl):>12} {'${:,.2f}'.format(c.net_pnl):>12}")
    print(f"{'Win Rate':<20} {a.win_rate:>11.1%} {b.win_rate:>11.1%} {c.win_rate:>11.1%}")
    print(f"{'Profit Factor':<20} {a.profit_factor:>12.2f} {b.profit_factor:>12.2f} {c.profit_factor:>12.2f}")
    print(f"{'Max Drawdown':<20} {'${:,.2f}'.format(a.max_drawdown):>12} {'${:,.2f}'.format(b.max_drawdown):>12} {'${:,.2f}'.format(c.max_drawdown):>12}")
    print(f"{'Sharpe':<20} {a.sharpe_ratio:>12.2f} {b.sharpe_ratio:>12.2f} {c.sharpe_ratio:>12.2f}")
    print(f"{'Sortino':<20} {a.sortino_ratio:>12.2f} {b.sortino_ratio:>12.2f} {c.sortino_ratio:>12.2f}")

    print(f"\nRetention: RF {results.comparison.retention_b:.0f}% | EDL {results.comparison.retention_c:.0f}%")

    # Disagreement
    dis = results.disagreement
    print(f"\nRF vs EDL Disagreement:")
    print(f"  Both accept: {dis.both_accept}")
    print(f"  Both reject: {dis.both_reject}")
    print(f"  RF accept / EDL reject: {dis.rf_accept_edl_reject}")
    print(f"  EDL accept / RF reject: {dis.edl_accept_rf_reject}")

    # Generate HTML report
    report_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "reports", "phase10d_experiment_report.html")
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    print(f"\nGenerating HTML report: {report_path}")
    generator = ReportGenerator()
    output = generator.generate(results, report_path)
    print(f"Report saved to: {output}")

    print("\n" + "="*60)
    print("EXPERIMENT COMPLETE")
    print("="*60)

if __name__ == "__main__":
    main()
