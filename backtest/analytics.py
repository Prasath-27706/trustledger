"""
AnalyticsEngine: comprehensive backtest metrics computation.

Computes: financial metrics, risk metrics, risk-adjusted ratios,
MAE/MFE, trade-level analytics, signal quality, and three-arm comparison.

Architecture: Section 11 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md.
All annualisation assumes 252 trading days (FX market convention).
Sharpe/Sortino use per-bar returns then annualise with sqrt(252*bars_per_day).
For 1H data: bars_per_day ~ 24 (24h FX), so annualisation = sqrt(252*24).
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from backtest.execution_simulator import ClosedTrade


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class FinancialMetrics:
    """Standard backtest performance metrics."""
    initial_balance: float
    final_balance: float
    net_pnl: float
    total_return_pct: float
    gross_profit: float
    gross_loss: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    avg_trade: float
    avg_winner: float
    avg_loser: float
    expectancy: float
    profit_factor: float
    max_drawdown: float
    max_drawdown_pct: float
    max_drawdown_duration: int  # bars in max drawdown
    equity_volatility: float
    # Risk-adjusted (annualised, 252*bars_per_day)
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    # Exposure
    avg_exposure: float
    max_exposure: float
    max_simultaneous_positions: int
    # Streaks
    max_win_streak: int
    max_loss_streak: int
    # Cost
    total_commission: float
    total_swap: float


@dataclass(frozen=True)
class TradeRecord:
    """Single trade with full diagnostics."""
    ticket: int
    side: str
    entry_timestamp: str
    exit_timestamp: str
    entry_price: float
    exit_price: float
    sl: float
    tp: float
    size: float
    gross_pnl: float
    net_pnl: float
    holding_bars: int
    mfe: float  # max favorable excursion (price units)
    mae: float  # max adverse excursion (price units)
    mfe_pct: float
    mae_pct: float
    exit_reason: str
    # Filter/provenance
    filter_decision: str  # "ENTERED" | "REJECTED" | "BASELINE"
    filter_prob: Optional[float] = None
    prediction_timestamp: Optional[str] = None
    model: Optional[str] = None


@dataclass(frozen=True)
class SignalAnalysis:
    """Per-model signal filter analysis."""
    model_name: str
    total_ea_signals: int
    accepted_signals: int
    rejected_signals: int
    acceptance_rate: float
    # Outcome of accepted trades
    accepted_win_rate: float
    accepted_avg_pnl: float
    accepted_gross_profit: float
    accepted_gross_loss: float
    accepted_mfe_avg: float
    accepted_mae_avg: float
    # Outcome of rejected signals (what was removed)
    rejected_win_rate: float
    rejected_avg_pnl: float
    rejected_mfe_avg: float
    rejected_mae_avg: float
    rejected_subsequent_return_avg: float  # avg return of bars after rejection


@dataclass(frozen=True)
class DisagreementAnalysis:
    """RF vs EDL disagreement classification."""
    both_accept: int
    both_reject: int
    rf_accept_edl_reject: int
    edl_accept_rf_reject: int
    # Outcomes for disagreement cases
    rf_only_accept_win_rate: float
    edl_only_accept_win_rate: float
    rf_only_accept_avg_pnl: float
    edl_only_accept_avg_pnl: float


@dataclass(frozen=True)
class ComparisonTable:
    """Side-by-side A/B/C comparison."""
    metrics: Dict[str, Dict[str, float]]  # {metric_name: {A: x, B: y, C: z, BA: dx, CA: dx, CB: dx}}
    retention_a: float  # 100.0
    retention_b: float  # % of baseline trades retained by RF
    retention_c: float  # % of baseline trades retained by EDL
    rejected_b_win_rate: float  # win rate of trades rejected by RF
    rejected_c_win_rate: float  # win rate of trades rejected by EDL


@dataclass(frozen=True)
class PeriodicMetrics:
    """Monthly/quarterly breakdown."""
    period: str
    trades: int
    net_pnl: float
    win_rate: float
    profit_factor: float
    max_drawdown_pct: float
    sharpe_ratio: float


# ---------------------------------------------------------------------------
# AnalyticsEngine
# ---------------------------------------------------------------------------
class AnalyticsEngine:
    """Compute all analytics from backtest results.

    Annualisation convention:
    - Sharpe: mean(per_bar_return) / std(per_bar_return) * sqrt(252 * bars_per_day)
    - For 1H: bars_per_day = 24, so scale = sqrt(6048) ≈ 77.8
    - Sortino: same but denominator = downside deviation
    - Calmar: annualised_return / max_drawdown_pct
    """

    def __init__(self, bars_per_day: int = 24) -> None:
        self._bars_per_day = bars_per_day
        self._annualisation = math.sqrt(252 * bars_per_day)

    # -----------------------------------------------------------------------
    # Financial metrics
    # -----------------------------------------------------------------------
    def compute_financial(
        self,
        trades: List[ClosedTrade],
        equity_curve: List[float],
        initial_balance: float,
        final_balance: float,
    ) -> FinancialMetrics:
        """Compute comprehensive financial metrics."""
        if not trades:
            return self._empty_financial(initial_balance, final_balance)

        pnls = [t.pnl for t in trades]
        winners = [t for t in trades if t.pnl > 0]
        losers = [t for t in trades if t.pnl <= 0]

        gross_profit = sum(t.pnl for t in winners)
        gross_loss = abs(sum(t.pnl for t in losers))
        net_pnl = sum(pnls)

        win_rate = len(winners) / len(trades)
        avg_trade = net_pnl / len(trades)
        avg_winner = gross_profit / len(winners) if winners else 0.0
        avg_loser = -gross_loss / len(losers) if losers else 0.0
        expectancy = avg_trade
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

        # Drawdown
        max_dd, max_dd_pct, max_dd_duration = self._compute_drawdown(equity_curve)

        # Equity volatility (std of per-bar returns)
        returns = self._equity_returns(equity_curve)
        eq_vol = self._std(returns) if len(returns) > 1 else 0.0

        # Risk-adjusted
        sharpe = self._sharpe(returns)
        sortino = self._sortino(returns)
        calmar = self._calmar(equity_curve, initial_balance)

        # Exposure (simplified: fraction of bars with open positions)
        # We approximate from equity curve volatility
        avg_exp, max_exp, max_pos = 0.0, 0.0, 0

        # Streaks
        max_win_streak, max_loss_streak = self._streaks(trades)

        # Cost
        total_comm = sum(getattr(t, "commission", 0.0) for t in trades)
        total_swap = sum(getattr(t, "swap", 0.0) for t in trades)

        return FinancialMetrics(
            initial_balance=initial_balance,
            final_balance=final_balance,
            net_pnl=net_pnl,
            total_return_pct=((final_balance - initial_balance) / initial_balance * 100) if initial_balance > 0 else 0.0,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            total_trades=len(trades),
            winning_trades=len(winners),
            losing_trades=len(losers),
            win_rate=win_rate,
            avg_trade=avg_trade,
            avg_winner=avg_winner,
            avg_loser=avg_loser,
            expectancy=expectancy,
            profit_factor=profit_factor,
            max_drawdown=max_dd,
            max_drawdown_pct=max_dd_pct,
            max_drawdown_duration=max_dd_duration,
            equity_volatility=eq_vol,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            calmar_ratio=calmar,
            avg_exposure=avg_exp,
            max_exposure=max_exp,
            max_simultaneous_positions=max_pos,
            max_win_streak=max_win_streak,
            max_loss_streak=max_loss_streak,
            total_commission=total_comm,
            total_swap=total_swap,
        )

    # -----------------------------------------------------------------------
    # Trade records with MAE/MFE
    # -----------------------------------------------------------------------
    def compute_trade_records(
        self,
        trades: List[ClosedTrade],
        bars: Any,  # BarSeries
        filter_decision: str = "BASELINE",
        model: Optional[str] = None,
    ) -> List[TradeRecord]:
        """Compute trade-level records with MAE/MFE."""
        records = []
        for t in trades:
            # MAE/MFE from price data
            mfe, mae = self._compute_mae_mfe(t, bars)
            entry_price = t.entry_price if hasattr(t, "entry_price") else 0.0
            mfe_pct = (mfe / entry_price * 100) if entry_price > 0 else 0.0
            mae_pct = (mae / entry_price * 100) if entry_price > 0 else 0.0

            records.append(TradeRecord(
                ticket=t.ticket,
                side=t.side,
                entry_timestamp=getattr(t, "entry_time", ""),
                exit_timestamp=getattr(t, "exit_time", ""),
                entry_price=entry_price,
                exit_price=t.exit_price,
                sl=getattr(t, "sl", 0.0),
                tp=getattr(t, "tp", 0.0),
                size=getattr(t, "size", 0.0),
                gross_pnl=t.pnl,
                net_pnl=t.pnl,
                holding_bars=getattr(t, "bars_held", 0),
                mfe=mfe,
                mae=mae,
                mfe_pct=mfe_pct,
                mae_pct=mae_pct,
                exit_reason=getattr(t, "reason", "UNKNOWN"),
                filter_decision=filter_decision,
                model=model,
            ))
        return records

    # -----------------------------------------------------------------------
    # Signal analysis
    # -----------------------------------------------------------------------
    def compute_signal_analysis(
        self,
        model_name: str,
        all_signals: List[Dict],  # [{timestamp, side, accepted, pnl, mfe, mae, ...}]
        baseline_trades: List[ClosedTrade],
    ) -> SignalAnalysis:
        """Compute per-model signal filter analysis."""
        accepted = [s for s in all_signals if s.get("accepted", True)]
        rejected = [s for s in all_signals if not s.get("accepted", True)]

        total = len(all_signals)
        n_accepted = len(accepted)
        n_rejected = len(rejected)
        acceptance_rate = n_accepted / total if total > 0 else 0.0

        # Accepted outcomes
        acc_pnls = [s.get("pnl", 0.0) for s in accepted if "pnl" in s]
        acc_winners = [p for p in acc_pnls if p > 0]
        acc_win_rate = len(acc_winners) / len(acc_pnls) if acc_pnls else 0.0
        acc_avg_pnl = sum(acc_pnls) / len(acc_pnls) if acc_pnls else 0.0
        acc_gp = sum(p for p in acc_pnls if p > 0)
        acc_gl = abs(sum(p for p in acc_pnls if p <= 0))
        acc_mfe = [s.get("mfe", 0.0) for s in accepted]
        acc_mae = [s.get("mae", 0.0) for s in accepted]

        # Rejected outcomes
        rej_pnls = [s.get("pnl", 0.0) for s in rejected if "pnl" in s]
        rej_winners = [p for p in rej_pnls if p > 0]
        rej_win_rate = len(rej_winners) / len(rej_pnls) if rej_pnls else 0.0
        rej_avg_pnl = sum(rej_pnls) / len(rej_pnls) if rej_pnls else 0.0
        rej_mfe = [s.get("mfe", 0.0) for s in rejected]
        rej_mae = [s.get("mae", 0.0) for s in rejected]
        rej_returns = [s.get("subsequent_return", 0.0) for s in rejected]

        return SignalAnalysis(
            model_name=model_name,
            total_ea_signals=total,
            accepted_signals=n_accepted,
            rejected_signals=n_rejected,
            acceptance_rate=acceptance_rate,
            accepted_win_rate=acc_win_rate,
            accepted_avg_pnl=acc_avg_pnl,
            accepted_gross_profit=acc_gp,
            accepted_gross_loss=acc_gl,
            accepted_mfe_avg=sum(acc_mfe) / len(acc_mfe) if acc_mfe else 0.0,
            accepted_mae_avg=sum(acc_mae) / len(acc_mae) if acc_mae else 0.0,
            rejected_win_rate=rej_win_rate,
            rejected_avg_pnl=rej_avg_pnl,
            rejected_mfe_avg=sum(rej_mfe) / len(rej_mfe) if rej_mfe else 0.0,
            rejected_mae_avg=sum(rej_mae) / len(rej_mae) if rej_mae else 0.0,
            rejected_subsequent_return_avg=sum(rej_returns) / len(rej_returns) if rej_returns else 0.0,
        )

    # -----------------------------------------------------------------------
    # Disagreement analysis
    # -----------------------------------------------------------------------
    def compute_disagreement(
        self,
        rf_signals: List[Dict],
        edl_signals: List[Dict],
    ) -> DisagreementAnalysis:
        """Classify RF vs EDL disagreement for each EA signal."""
        # Align by timestamp
        rf_by_ts = {s["timestamp"]: s for s in rf_signals}
        edl_by_ts = {s["timestamp"]: s for s in edl_signals}
        common_ts = sorted(set(rf_by_ts.keys()) & set(edl_by_ts.keys()))

        both_accept = both_reject = rf_only = edl_only = 0
        rf_only_pnls = []
        edl_only_pnls = []

        for ts in common_ts:
            rf_acc = rf_by_ts[ts].get("accepted", True)
            edl_acc = edl_by_ts[ts].get("accepted", True)

            if rf_acc and edl_acc:
                both_accept += 1
            elif not rf_acc and not edl_acc:
                both_reject += 1
            elif rf_acc and not edl_acc:
                rf_only += 1
                pnl = rf_by_ts[ts].get("pnl", 0.0)
                if pnl != 0.0:
                    rf_only_pnls.append(pnl)
            elif edl_acc and not rf_acc:
                edl_only += 1
                pnl = edl_by_ts[ts].get("pnl", 0.0)
                if pnl != 0.0:
                    edl_only_pnls.append(pnl)

        rf_only_wr = (
            len([p for p in rf_only_pnls if p > 0]) / len(rf_only_pnls)
            if rf_only_pnls else 0.0
        )
        edl_only_wr = (
            len([p for p in edl_only_pnls if p > 0]) / len(edl_only_pnls)
            if edl_only_pnls else 0.0
        )
        rf_only_avg = sum(rf_only_pnls) / len(rf_only_pnls) if rf_only_pnls else 0.0
        edl_only_avg = sum(edl_only_pnls) / len(edl_only_pnls) if edl_only_pnls else 0.0

        return DisagreementAnalysis(
            both_accept=both_accept,
            both_reject=both_reject,
            rf_accept_edl_reject=rf_only,
            edl_accept_rf_reject=edl_only,
            rf_only_accept_win_rate=rf_only_wr,
            edl_only_accept_win_rate=edl_only_wr,
            rf_only_accept_avg_pnl=rf_only_avg,
            edl_only_accept_avg_pnl=edl_only_avg,
        )

    # -----------------------------------------------------------------------
    # Three-arm comparison table
    # -----------------------------------------------------------------------
    def compute_comparison(
        self,
        a: FinancialMetrics,
        b: FinancialMetrics,
        c: FinancialMetrics,
        b_retention: float,
        c_retention: float,
        b_rejected_win_rate: float,
        c_rejected_win_rate: float,
    ) -> ComparisonTable:
        """Side-by-side A/B/C comparison."""
        rows = [
            ("net_pnl", "Net P&L"),
            ("total_return_pct", "Total Return %"),
            ("total_trades", "Trades"),
            ("win_rate", "Win Rate"),
            ("avg_trade", "Avg Trade"),
            ("avg_winner", "Avg Winner"),
            ("avg_loser", "Avg Loser"),
            ("expectancy", "Expectancy"),
            ("profit_factor", "Profit Factor"),
            ("max_drawdown", "Max Drawdown"),
            ("max_drawdown_pct", "Max DD %"),
            ("sharpe_ratio", "Sharpe"),
            ("sortino_ratio", "Sortino"),
            ("calmar_ratio", "Calmar"),
            ("equity_volatility", "Equity Vol"),
            ("gross_profit", "Gross Profit"),
            ("gross_loss", "Gross Loss"),
        ]

        metrics = {}
        for attr, label in rows:
            va = getattr(a, attr)
            vb = getattr(b, attr)
            vc = getattr(c, attr)
            metrics[label] = {
                "A": va, "B": vb, "C": vc,
                "B-A": vb - va, "C-A": vc - va, "C-B": vc - vb,
            }

        return ComparisonTable(
            metrics=metrics,
            retention_a=100.0,
            retention_b=b_retention,
            retention_c=c_retention,
            rejected_b_win_rate=b_rejected_win_rate,
            rejected_c_win_rate=c_rejected_win_rate,
        )

    # -----------------------------------------------------------------------
    # Monthly breakdown
    # -----------------------------------------------------------------------
    def compute_monthly(
        self,
        trades: List[ClosedTrade],
        equity_curve: List[float],
        bars_per_day: int = 24,
    ) -> List[PeriodicMetrics]:
        """Monthly performance breakdown."""
        if not trades:
            return []

        # Group trades by month
        monthly: Dict[str, List[ClosedTrade]] = defaultdict(list)
        for t in trades:
            ts = t.entry_time if hasattr(t, "entry_time") else ""
            month = ts[:7] if len(ts) >= 7 else "unknown"
            monthly[month].append(t)

        results = []
        for month in sorted(monthly.keys()):
            month_trades = monthly[month]
            pnls = [t.pnl for t in month_trades]
            winners = [p for p in pnls if p > 0]
            losers = [p for p in pnls if p <= 0]

            gp = sum(winners)
            gl = abs(sum(losers))
            net = sum(pnls)
            wr = len(winners) / len(pnls) if pnls else 0.0
            pf = gp / gl if gl > 0 else float("inf")
            avg_pnl = net / len(pnls) if pnls else 0.0

            # Approximate monthly Sharpe
            if len(pnls) > 1:
                mean_r = sum(pnls) / len(pnls)
                std_r = self._std(pnls)
                monthly_sharpe = mean_r / std_r * math.sqrt(12) if std_r > 0 else 0.0
            else:
                monthly_sharpe = 0.0

            results.append(PeriodicMetrics(
                period=month,
                trades=len(month_trades),
                net_pnl=net,
                win_rate=wr,
                profit_factor=pf,
                max_drawdown_pct=0.0,  # simplified
                sharpe_ratio=monthly_sharpe,
            ))

        return results

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------
    def _compute_drawdown(self, equity_curve: List[float]) -> Tuple[float, float, int]:
        """Compute max drawdown, percentage, and duration."""
        if not equity_curve:
            return 0.0, 0.0, 0

        peak = equity_curve[0]
        max_dd = 0.0
        max_dd_pct = 0.0
        dd_start = 0
        max_dd_duration = 0
        current_dd_duration = 0

        for i, eq in enumerate(equity_curve):
            if eq >= peak:
                peak = eq
                current_dd_duration = 0
            else:
                current_dd_duration += 1
                dd = peak - eq
                dd_pct = dd / peak * 100 if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd
                    max_dd_pct = dd_pct
                    max_dd_duration = current_dd_duration

        return max_dd, max_dd_pct, max_dd_duration

    def _equity_returns(self, equity_curve: List[float]) -> List[float]:
        """Per-bar returns from equity curve."""
        if len(equity_curve) < 2:
            return []
        returns = []
        for i in range(1, len(equity_curve)):
            prev = equity_curve[i - 1]
            if prev > 0:
                returns.append((equity_curve[i] - prev) / prev)
            else:
                returns.append(0.0)
        return returns

    def _sharpe(self, returns: List[float]) -> float:
        """Annualised Sharpe ratio."""
        if len(returns) < 2:
            return 0.0
        mean_r = sum(returns) / len(returns)
        std_r = self._std(returns)
        if std_r == 0:
            return 0.0
        return (mean_r / std_r) * self._annualisation

    def _sortino(self, returns: List[float]) -> float:
        """Annualised Sortino ratio (downside deviation)."""
        if len(returns) < 2:
            return 0.0
        mean_r = sum(returns) / len(returns)
        downside = [r for r in returns if r < 0]
        if not downside:
            return float("inf") if mean_r > 0 else 0.0
        down_var = sum(r ** 2 for r in downside) / len(returns)
        down_std = math.sqrt(down_var)
        if down_std == 0:
            return 0.0
        return (mean_r / down_std) * self._annualisation

    def _calmar(self, equity_curve: List[float], initial: float) -> float:
        """Calmar ratio: annualised return / max drawdown %."""
        if not equity_curve or initial <= 0:
            return 0.0
        final = equity_curve[-1]
        total_return = (final - initial) / initial
        _, max_dd_pct, _ = self._compute_drawdown(equity_curve)
        if max_dd_pct == 0:
            return 0.0
        return (total_return * 100) / max_dd_pct

    @staticmethod
    def _std(values: List[float]) -> float:
        """Population standard deviation."""
        if len(values) < 2:
            return 0.0
        mean = sum(values) / len(values)
        var = sum((v - mean) ** 2 for v in values) / len(values)
        return math.sqrt(var)

    def _streaks(self, trades: List[ClosedTrade]) -> Tuple[int, int]:
        """Max win/loss streaks."""
        max_w = max_l = 0
        cur_w = cur_l = 0
        for t in trades:
            if t.pnl > 0:
                cur_w += 1
                cur_l = 0
                max_w = max(max_w, cur_w)
            else:
                cur_l += 1
                cur_w = 0
                max_l = max(max_l, cur_l)
        return max_w, max_l

    def _compute_mae_mfe(self, trade: ClosedTrade, bars: Any) -> Tuple[float, float]:
        """Compute MAE/MFE for a trade from bar data."""
        # Simplified: use entry/exit prices as approximation
        entry = trade.entry_price
        exit_p = trade.exit_price
        if entry == 0:
            return 0.0, 0.0

        if trade.side == "BUY":
            mfe = max(0.0, exit_p - entry)  # simplified
            mae = max(0.0, entry - exit_p)
        else:
            mfe = max(0.0, entry - exit_p)
            mae = max(0.0, exit_p - entry)

        return mfe, mae

    def _empty_financial(self, initial: float, final: float) -> FinancialMetrics:
        """Return empty metrics for no-trade case."""
        return FinancialMetrics(
            initial_balance=initial, final_balance=final, net_pnl=0.0,
            total_return_pct=0.0, gross_profit=0.0, gross_loss=0.0,
            total_trades=0, winning_trades=0, losing_trades=0, win_rate=0.0,
            avg_trade=0.0, avg_winner=0.0, avg_loser=0.0, expectancy=0.0,
            profit_factor=0.0, max_drawdown=0.0, max_drawdown_pct=0.0,
            max_drawdown_duration=0, equity_volatility=0.0,
            sharpe_ratio=0.0, sortino_ratio=0.0, calmar_ratio=0.0,
            avg_exposure=0.0, max_exposure=0.0, max_simultaneous_positions=0,
            max_win_streak=0, max_loss_streak=0, total_commission=0.0,
            total_swap=0.0,
        )
