"""
VisualizationEngine — Phase 10F

Self-contained HTML & Matplotlib/SVG reporting for BacktestResults,
OptimizationResults and WalkForwardWindowResult.

No external JS required: HTML embeds base64 PNGs and inline SVG.
All renders use Agg backend (headless). Missing data is rendered as
placeholder rather than exception.
"""
from __future__ import annotations

import base64
import io
import json
import math
from dataclasses import dataclass, asdict, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# Force Agg for headless CI before importing pyplot
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import matplotlib.dates as mdates
from matplotlib.patches import Rectangle

from backtest.runner import BacktestResults
from backtest.analytics import PeriodicMetrics, FinancialMetrics
from backtest.optimization_engine import OptimizationResults, WalkForwardWindowResult

# ---------------------------------------------------------------------------
# Chart config dataclasses — JSON-serializable for JS interactivity
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ChartConfig:
    chart_type: str
    title: str
    data: Dict[str, Any]
    options: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"chart_type": self.chart_type, "title": self.title, "data": self.data, "options": self.options}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)


@dataclass(frozen=True)
class EquityDrawdownConfig(ChartConfig):
    pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fig_to_base64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _fig_to_svg(fig) -> str:
    buf = io.StringIO()
    fig.savefig(buf, format="svg", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _compute_drawdown_pct(equity: List[float]) -> List[float]:
    if not equity:
        return []
    peak = equity[0]
    out: List[float] = []
    for v in equity:
        if v > peak:
            peak = v
        dd = (v - peak) / peak * 100.0 if peak > 0 else 0.0
        out.append(dd)  # negative or zero
    return out


def _monthly_matrix(monthly: List[PeriodicMetrics]) -> Tuple[List[str], List[int], List[List[Optional[float]]], List[List[int]]]:
    """Build year → month matrix for heatmap.

    Returns years, months (1-12), returns matrix [year][month], trades matrix.
    """
    if not monthly:
        return [], [], [], []
    # collect years
    years = sorted({int(m.period[:4]) for m in monthly if len(m.period) >= 4 and m.period[:4].isdigit()})
    if not years:
        return [], [], [], []
    months = list(range(1, 13))
    # maps
    mp: Dict[str, PeriodicMetrics] = {m.period: m for m in monthly}
    ret_mat: List[List[Optional[float]]] = []
    trade_mat: List[List[int]] = []
    for y in years:
        rrow: List[Optional[float]] = []
        trow: List[int] = []
        for mo in months:
            key = f"{y:04d}-{mo:02d}"
            if key in mp:
                # use net_pnl as proxy for return pct if need; use net_pnl directly for demo, normalize to pct of equity?
                # For heatmap, use net_pnl (or could be total_return)
                # Use net_pnl for visibility
                rrow.append(float(mp[key].net_pnl))
                trow.append(int(mp[key].trades))
            else:
                rrow.append(None)
                trow.append(0)
        ret_mat.append(rrow)
        trade_mat.append(trow)
    return [str(y) for y in years], months, ret_mat, trade_mat


# ---------------------------------------------------------------------------
# VisualizationEngine
# ---------------------------------------------------------------------------

class VisualizationEngine:
    """Generate charts and self-contained HTML reports."""

    def __init__(self, theme: str = "dark", dpi: int = 150):
        self.theme = theme
        self.dpi = dpi
        self._bg = "#0d1117" if theme == "dark" else "#ffffff"
        self._fg = "#c9d1d9" if theme == "dark" else "#24292e"
        self._grid = "#30363d" if theme == "dark" else "#e1e4e8"
        self._accent = "#58a6ff"
        self._green = "#3fb950"
        self._red = "#f85149"
        self._yellow = "#d29922"

    # -------------------------------------------------------------------
    # Equity & Drawdown dual-pane
    # -------------------------------------------------------------------
    def render_equity_drawdown(
        self, results: BacktestResults, title: str = "Equity & Drawdown", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        """Dual-pane: top equity curve, bottom underwater drawdown %.

        Returns (image_src, ChartConfig). image_src is data:image/png;base64 or inline SVG string.
        """
        equity = results.equity_curve or []
        dd_pct = _compute_drawdown_pct(equity)
        # config for JS interactivity
        cfg = ChartConfig(
            chart_type="equity_drawdown",
            title=title,
            data={
                "equity": equity,
                "drawdown_pct": dd_pct,
                "balance": results.balance_curve or [],
                "timestamps": [t.entry_time if hasattr(t, "entry_time") else "" for t in results.trades],
                "total_trades": results.total_trades,
                "net_pnl": results.net_pnl,
                "max_drawdown": results.max_drawdown,
                "max_drawdown_pct": results.max_drawdown_pct,
            },
            options={"theme": self.theme},
        )
        # Handle missing data
        if not equity:
            fig, ax = plt.subplots(figsize=(10, 4))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No equity data", ha="center", va="center", color=self._fg, fontsize=14, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            for spine in ax.spines.values(): spine.set_color(self._grid)
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        fig = plt.figure(figsize=(11, 6), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        gs = gridspec.GridSpec(2, 1, height_ratios=[3, 1], hspace=0.1)
        ax0 = fig.add_subplot(gs[0])
        ax1 = fig.add_subplot(gs[1], sharex=ax0)

        x = list(range(len(equity)))
        ax0.set_facecolor(self._bg)
        ax1.set_facecolor(self._bg)

        # Equity line
        ax0.plot(x, equity, color=self._accent, linewidth=1.8, label="Equity")
        if results.balance_curve:
            ax0.plot(x[: len(results.balance_curve)], results.balance_curve, color=self._yellow, linewidth=1.0, alpha=0.7, label="Balance")
        ax0.set_ylabel("Equity ($)", color=self._fg, fontsize=9)
        ax0.tick_params(colors=self._fg, labelsize=8)
        ax0.grid(True, color=self._grid, alpha=0.4, linewidth=0.6)
        ax0.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=8)
        for spine in ax0.spines.values(): spine.set_color(self._grid)
        # title
        ax0.set_title(title, color=self._fg, fontsize=11, pad=8)

        # Drawdown underwater (fill red, negative)
        # Plot as filled area below 0
        ax1.fill_between(x, dd_pct, 0, color=self._red, alpha=0.45, step="mid")
        ax1.plot(x, dd_pct, color=self._red, linewidth=1.0)
        ax1.set_ylabel("DD %", color=self._fg, fontsize=9)
        ax1.set_xlabel("Bar index", color=self._fg, fontsize=9)
        ax1.tick_params(colors=self._fg, labelsize=8)
        ax1.grid(True, color=self._grid, alpha=0.4, linewidth=0.6)
        for spine in ax1.spines.values(): spine.set_color(self._grid)
        # ensure y goes negative
        if dd_pct:
            mn = min(dd_pct)
            ax1.set_ylim(mn * 1.1 if mn < 0 else -1, 1)

        plt.setp(ax0.get_xticklabels(), visible=False)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    def render_equity_drawdown_multi(
        self, labeled_results: List[Tuple[str, BacktestResults]], title: str = "Equity Comparison", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        """Overlay multiple equity curves for A/B/C comparison."""
        # Build combined config
        data: Dict[str, Any] = {"series": []}
        for label, res in labeled_results:
            data["series"].append({
                "label": label,
                "equity": res.equity_curve,
                "drawdown_pct": _compute_drawdown_pct(res.equity_curve),
                "net_pnl": res.net_pnl,
                "trades": res.total_trades,
            })
        cfg = ChartConfig(chart_type="equity_drawdown_multi", title=title, data=data, options={"theme": self.theme})

        if not any(r.equity_curve for _, r in labeled_results):
            fig, ax = plt.subplots(figsize=(10, 4))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No equity data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        colors = [self._accent, self._green, self._red, self._yellow, "#8b949e", "#f0883e"]
        fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(11, 6), dpi=self.dpi, sharex=True, gridspec_kw={"height_ratios": [3, 1], "hspace": 0.1})
        fig.patch.set_facecolor(self._bg)
        for spine in list(ax0.spines.values()) + list(ax1.spines.values()):
            spine.set_color(self._grid)
        for ax in (ax0, ax1):
            ax.set_facecolor(self._bg)
            ax.tick_params(colors=self._fg, labelsize=8)
            ax.grid(True, color=self._grid, alpha=0.35, linewidth=0.6)

        for idx, (label, res) in enumerate(labeled_results):
            c = colors[idx % len(colors)]
            eq = res.equity_curve or []
            dd = _compute_drawdown_pct(eq)
            x = list(range(len(eq)))
            ax0.plot(x, eq, color=c, linewidth=1.6, label=f"{label} ({res.total_trades} trades)")
            ax1.plot(x, dd, color=c, linewidth=1.0, alpha=0.9, label=label)
            ax1.fill_between(x, dd, 0, color=c, alpha=0.15, step="mid")

        ax0.set_ylabel("Equity ($)", color=self._fg, fontsize=9)
        ax1.set_ylabel("DD %", color=self._fg, fontsize=9)
        ax1.set_xlabel("Bar index", color=self._fg, fontsize=9)
        ax0.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7, loc="upper left")
        ax0.set_title(title, color=self._fg, fontsize=11)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # Trade execution marker overlay
    # -------------------------------------------------------------------
    def render_trade_markers(
        self,
        bars: Any,
        trades: List[Any],
        title: str = "Price & Trades",
        max_bars: int = 600,
        as_svg: bool = False,
    ) -> Tuple[str, ChartConfig]:
        """Price line with BUY/SELL markers and SL/TP dashed levels.

        bars: BarSeries or list of OHLCVBar. trades: ClosedTrade list.
        """
        # Extract closes
        closes: List[float] = []
        timestamps: List[str] = []
        if bars is not None:
            seq = list(bars) if not isinstance(bars, list) else bars
            # trim to max_bars most recent for readability
            if len(seq) > max_bars:
                seq = seq[-max_bars:]
            closes = [float(getattr(b, "close", 0)) for b in seq]
            timestamps = [str(getattr(b, "timestamp", "")) for b in seq]

        # marker data
        entries: List[Dict[str, Any]] = []
        for t in (trades or []):
            entries.append({
                "ticket": getattr(t, "ticket", 0),
                "side": getattr(t, "side", "BUY"),
                "entry_time": getattr(t, "entry_time", ""),
                "exit_time": getattr(t, "exit_time", ""),
                "entry_price": float(getattr(t, "entry_price", 0)),
                "exit_price": float(getattr(t, "exit_price", 0)),
                "sl_price": float(getattr(t, "sl_price", 0) or 0),
                "tp_price": float(getattr(t, "tp_price", 0) or 0),
                "pnl": float(getattr(t, "pnl", 0)),
                "reason": getattr(t, "reason", ""),
            })

        cfg = ChartConfig(
            chart_type="trade_markers",
            title=title,
            data={
                "closes": closes,
                "timestamps": timestamps,
                "entries": entries,
                "trade_count": len(entries),
            },
            options={"theme": self.theme},
        )

        if not closes:
            fig, ax = plt.subplots(figsize=(10, 3.5))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No price data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        fig, ax = plt.subplots(figsize=(11, 4.2), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        ax.set_facecolor(self._bg)
        x = list(range(len(closes)))
        ax.plot(x, closes, color=self._fg, linewidth=1.1, alpha=0.95, label="Close")

        # map timestamp -> index for marker placement
        ts_to_idx = {ts: i for i, ts in enumerate(timestamps)}
        # also fallback by scanning closes order
        for e in entries:
            # entry marker
            idx = ts_to_idx.get(e["entry_time"])
            if idx is None and timestamps:
                # nearest by order: find first occurrence of entry_price approx
                idx = None
            if idx is not None and 0 <= idx < len(closes):
                color = self._green if e["side"] == "BUY" else self._red
                marker = "^" if e["side"] == "BUY" else "v"
                ax.scatter([idx], [e["entry_price"]], color=color, marker=marker, s=70, edgecolors="white", linewidths=0.7, zorder=5)
                # SL/TP short horizontal
                if e["sl_price"]:
                    ax.hlines(e["sl_price"], idx, min(idx + 6, len(closes)-1), colors=self._red, linestyles="dashed", linewidth=0.9, alpha=0.6)
                if e["tp_price"]:
                    ax.hlines(e["tp_price"], idx, min(idx + 6, len(closes)-1), colors=self._green, linestyles="dashed", linewidth=0.9, alpha=0.6)
            # exit marker
            idx2 = ts_to_idx.get(e["exit_time"])
            if idx2 is not None and 0 <= idx2 < len(closes):
                ax.scatter([idx2], [e["exit_price"]], color=self._yellow, marker="x", s=55, linewidths=1.2, zorder=5)

        ax.set_ylabel("Price", color=self._fg, fontsize=9)
        ax.set_xlabel("Bar index (trimmed)", color=self._fg, fontsize=9)
        ax.tick_params(colors=self._fg, labelsize=8)
        ax.grid(True, color=self._grid, alpha=0.35, linewidth=0.6)
        for spine in ax.spines.values(): spine.set_color(self._grid)
        ax.set_title(title, color=self._fg, fontsize=11)
        # legend dummy
        ax.scatter([], [], color=self._green, marker="^", label="BUY entry")
        ax.scatter([], [], color=self._red, marker="v", label="SELL entry")
        ax.scatter([], [], color=self._yellow, marker="x", label="Exit")
        ax.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7, loc="best")
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # Monthly heatmap
    # -------------------------------------------------------------------
    def render_monthly_heatmap(
        self, monthly: List[PeriodicMetrics], title: str = "Monthly Returns", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        years, months, ret_mat, trade_mat = _monthly_matrix(monthly)
        cfg = ChartConfig(
            chart_type="monthly_heatmap",
            title=title,
            data={"years": years, "months": months, "returns": ret_mat, "trades": trade_mat},
            options={"theme": self.theme},
        )
        if not years:
            fig, ax = plt.subplots(figsize=(8, 2.5))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No monthly data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        n_years = len(years)
        fig, ax = plt.subplots(figsize=(max(8, 1.0 * 12), max(2.5, 0.6 * n_years)), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        ax.set_facecolor(self._bg)
        # Normalize diverging: red negative, green positive
        flat_vals = [v for row in ret_mat for v in row if v is not None]
        vmax = max(max(flat_vals, default=1), 1)
        vmin = min(min(flat_vals, default=-1), -1)
        abs_max = max(abs(vmin), abs(vmax))
        # draw cells
        for i, y in enumerate(years):
            for j in range(12):
                v = ret_mat[i][j]
                if v is None:
                    color = self._grid
                    txt = ""
                else:
                    # normalize -abs_max .. +abs_max to 0..1
                    norm = (v + abs_max) / (2 * abs_max) if abs_max else 0.5
                    # interpolate red->gray->green
                    if v < 0:
                        # red intensity
                        intensity = 1 - norm * 2  # not great but simple
                        # Use colormap coolwarm style approximated
                        r, g, b = 0.9, 0.3 + 0.3 * norm, 0.3 + 0.3 * norm
                        color = (r, g, b, 0.95)
                    else:
                        intensity = (norm - 0.5) * 2
                        r, g, b = 0.3 + 0.3 * (1 - norm), 0.7 + 0.2 * intensity, 0.35
                        color = (r, g, b, 0.95)
                    # override with proper colormap via matplotlib
                    # Use RdYlGn diverging for simplicity
                    # Compute via colormap
                    cmap = plt.get_cmap("RdYlGn")
                    color = cmap(0.5 + 0.5 * (v / abs_max) if abs_max else 0.5)
                    txt = f"{v:,.0f}"
                    # trades tiny
                    if trade_mat[i][j]:
                        txt += f"\n({trade_mat[i][j]})"
                    else:
                        txt = f"{v:,.0f}"
                rect = Rectangle((j, n_years - 1 - i), 1, 1, facecolor=color, edgecolor=self._bg, linewidth=1.2)
                ax.add_patch(rect)
                if v is not None:
                    ax.text(j + 0.5, n_years - 1 - i + 0.5, txt, ha="center", va="center", fontsize=7, color="white" if abs(v) > abs_max * 0.35 else self._fg)
        ax.set_xlim(0, 12)
        ax.set_ylim(0, n_years)
        ax.set_xticks([i + 0.5 for i in range(12)])
        ax.set_xticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], fontsize=7, color=self._fg)
        ax.set_yticks([n_years - 1 - i + 0.5 for i in range(n_years)])
        ax.set_yticklabels(years, fontsize=8, color=self._fg)
        ax.invert_yaxis()
        ax.tick_params(colors=self._fg, length=0)
        for spine in ax.spines.values(): spine.set_color(self._grid)
        ax.set_title(title, color=self._fg, fontsize=11, pad=8)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # TrustLedger signal & disagreement
    # -------------------------------------------------------------------
    def render_signal_timeline(
        self,
        timestamps: List[str],
        p_vol: List[float],
        uncertainty: List[float],
        title: str = "EDL Signal Timeline ($P_{vol}$ & $u$)",
        as_svg: bool = False,
    ) -> Tuple[str, ChartConfig]:
        cfg = ChartConfig(
            chart_type="signal_timeline",
            title=title,
            data={"timestamps": timestamps, "p_vol": p_vol, "uncertainty": uncertainty},
            options={"theme": self.theme},
        )
        if not timestamps or not p_vol:
            fig, ax = plt.subplots(figsize=(10, 3))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No signal data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        # Trim for readability if too many
        n = len(timestamps)
        step = max(1, n // 600)
        xs = list(range(0, n, step))
        pv = [p_vol[i] for i in xs]
        unc = [uncertainty[i] for i in xs] if len(uncertainty) == n else [0] * len(xs)

        fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(11, 5), dpi=self.dpi, sharex=True, gridspec_kw={"hspace": 0.08, "height_ratios": [2, 1]})
        fig.patch.set_facecolor(self._bg)
        for ax in (ax0, ax1):
            ax.set_facecolor(self._bg)
            for spine in ax.spines.values(): spine.set_color(self._grid)
            ax.tick_params(colors=self._fg, labelsize=8)
            ax.grid(True, color=self._grid, alpha=0.35, linewidth=0.6)

        ax0.plot(xs, pv, color=self._accent, linewidth=1.2, label="$P_{vol}$")
        ax0.set_ylim(-0.05, 1.05)
        ax0.set_ylabel("$P_{vol}$", color=self._fg)
        ax0.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7)

        ax1.plot(xs, unc, color=self._yellow, linewidth=1.1, label="$u$")
        ax1.set_ylabel("$u$", color=self._fg)
        ax1.set_xlabel("Bar index (subsampled)", color=self._fg, fontsize=9)
        ax1.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7)
        fig.suptitle(title, color=self._fg, fontsize=11)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    def render_disagreement_chart(
        self,
        both_accept: int,
        both_reject: int,
        rf_only: int,
        edl_only: int,
        title: str = "RF vs EDL Agreement",
        as_svg: bool = False,
    ) -> Tuple[str, ChartConfig]:
        cfg = ChartConfig(
            chart_type="disagreement",
            title=title,
            data={"both_accept": both_accept, "both_reject": both_reject, "rf_only": rf_only, "edl_only": edl_only},
            options={"theme": self.theme},
        )
        total = both_accept + both_reject + rf_only + edl_only
        if total == 0:
            fig, ax = plt.subplots(figsize=(6, 3))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No disagreement data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        labels = ["Both accept", "Both reject", "RF only", "EDL only"]
        vals = [both_accept, both_reject, rf_only, edl_only]
        colors = [self._green, self._grid, self._accent, self._red]

        fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(10, 4), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        for ax in (ax0, ax1):
            ax.set_facecolor(self._bg)
            for spine in ax.spines.values(): spine.set_color(self._grid)
            ax.tick_params(colors=self._fg, labelsize=8)

        # Bar chart
        ax0.bar(labels, vals, color=colors, edgecolor=self._fg, linewidth=0.7, alpha=0.95)
        ax0.set_ylabel("Count", color=self._fg)
        ax0.set_title("Counts", color=self._fg, fontsize=10)
        ax0.tick_params(axis="x", rotation=18)

        # Pie
        ax1.pie(vals, labels=labels, colors=colors, autopct=lambda p: f"{p:.0f}%" if p > 4 else "", textprops={"color": self._fg, "fontsize": 8}, wedgeprops={"edgecolor": self._bg})
        ax1.set_title("Agreement share", color=self._fg, fontsize=10)
        fig.suptitle(title, color=self._fg, fontsize=11)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # Walk-forward efficiency chart
    # -------------------------------------------------------------------
    def render_walkforward_efficiency(
        self,
        windows: List[WalkForwardWindowResult],
        title: str = "Walk-Forward IS vs OOS",
        as_svg: bool = False,
    ) -> Tuple[str, ChartConfig]:
        # data for config
        data = {
            "folds": [w.fold for w in windows],
            "train_scores": [w.train_score for w in windows],
            "test_scores": [w.test_score for w in windows],
            "efficiencies": [w.efficiency for w in windows],
            "train_trades": [w.train_trades for w in windows],
            "test_trades": [w.test_trades for w in windows],
        }
        cfg = ChartConfig(chart_type="walkforward_efficiency", title=title, data=data, options={"theme": self.theme})
        if not windows:
            fig, ax = plt.subplots(figsize=(8, 3))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No walk-forward windows", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg

        folds = [str(w.fold) for w in windows]
        train_s = data["train_scores"]
        test_s = data["test_scores"]
        eff = data["efficiencies"]

        fig = plt.figure(figsize=(11, 5.5), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        gs = gridspec.GridSpec(2, 1, height_ratios=[2, 1], hspace=0.25)
        ax0 = fig.add_subplot(gs[0])
        ax1 = fig.add_subplot(gs[1])
        for ax in (ax0, ax1):
            ax.set_facecolor(self._bg)
            for spine in ax.spines.values(): spine.set_color(self._grid)
            ax.tick_params(colors=self._fg, labelsize=8)
            ax.grid(True, color=self._grid, alpha=0.35, linewidth=0.6)

        x = list(range(len(folds)))
        w = 0.35
        ax0.bar([i - w/2 for i in x], train_s, width=w, color=self._accent, alpha=0.9, label="IS Sharpe")
        ax0.bar([i + w/2 for i in x], test_s, width=w, color=self._yellow, alpha=0.9, label="OOS Sharpe")
        ax0.set_xticks(x)
        ax0.set_xticklabels([f"Fold {f}" for f in folds], color=self._fg)
        ax0.set_ylabel("Sharpe", color=self._fg)
        ax0.set_title(title, color=self._fg, fontsize=11)
        ax0.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7)

        # Efficiency line
        ax1.plot(x, eff, color=self._green, marker="o", linewidth=1.8, markersize=5, label="Efficiency (OOS/IS)")
        ax1.axhline(1.0, color=self._fg, linestyle="--", linewidth=0.9, alpha=0.6)
        ax1.axhline(0.0, color=self._grid, linewidth=0.7)
        ax1.set_xticks(x)
        ax1.set_xticklabels([f"Fold {f}" for f in folds], color=self._fg)
        ax1.set_ylabel("Efficiency", color=self._fg)
        ax1.set_xlabel("Fold", color=self._fg)
        ax1.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7)
        # annotate
        for i, v in enumerate(eff):
            ax1.text(i, v + 0.02, f"{v:.2f}", ha="center", va="bottom", color=self._fg, fontsize=7)

        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # Stress testing — Monte Carlo, Friction, Noise
    # -------------------------------------------------------------------
    def render_monte_carlo_histogram(
        self, mc_results: Any, title: str = "Monte Carlo Distribution", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        """Histogram of Monte Carlo net PnL samples with percentile lines."""
        data = {}
        net = list(getattr(mc_results, "net_pnl_samples", []) or [])
        band = getattr(mc_results, "net_pnl_band", None)
        risk = float(getattr(mc_results, "risk_of_ruin", 0.0))
        cfg = ChartConfig(
            chart_type="monte_carlo",
            title=title,
            data={
                "net_pnl_samples": net[:200],
                "net_pnl_band": band.to_dict() if hasattr(band, "to_dict") else band,
                "risk_of_ruin": risk,
                "iterations": getattr(mc_results, "iterations", 0),
                "method": getattr(mc_results, "method", "shuffle"),
            },
            options={"theme": self.theme},
        )
        if not net:
            fig, ax = plt.subplots(figsize=(8, 3))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No Monte Carlo samples", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg
        fig, ax = plt.subplots(figsize=(10, 4), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        ax.set_facecolor(self._bg)
        ax.hist(net, bins=30, color=self._accent, edgecolor=self._bg, alpha=0.85)
        if band:
            for val, col, lab in [(band.p5, self._red, "p5"), (band.p50, self._yellow, "p50"), (band.p95, self._green, "p95")]:
                ax.axvline(val, color=col, linestyle="--", linewidth=1.2, label=f"{lab} {val:,.0f}")
        ax.set_xlabel("Net P&L", color=self._fg)
        ax.set_ylabel("Frequency", color=self._fg)
        ax.tick_params(colors=self._fg, labelsize=8)
        ax.grid(True, color=self._grid, alpha=0.35, linewidth=0.6)
        for spine in ax.spines.values(): spine.set_color(self._grid)
        ax.set_title(f"{title} — Risk of Ruin {risk:.1%}", color=self._fg, fontsize=11)
        ax.legend(facecolor=self._bg, edgecolor=self._grid, labelcolor=self._fg, fontsize=7)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    def render_friction_heatmap(
        self, friction: Any, title: str = "Friction Sensitivity Matrix", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        """Heatmap of net PnL over spread × slippage grid."""
        spreads = list(getattr(friction, "spread_values", []) or [])
        slips = list(getattr(friction, "slippage_values", []) or [])
        matrix = getattr(friction, "matrix_net_pnl", None)
        cfg = ChartConfig(
            chart_type="friction_heatmap",
            title=title,
            data={
                "spread_values": spreads,
                "slippage_values": slips,
                "matrix_net_pnl": [list(r) for r in matrix] if matrix else [],
                "break_even_spread": getattr(friction, "break_even_spread", None),
                "break_even_slippage": getattr(friction, "break_even_slippage", None),
            },
            options={"theme": self.theme},
        )
        if not spreads or not slips or not matrix:
            fig, ax = plt.subplots(figsize=(8, 3))
            fig.patch.set_facecolor(self._bg)
            ax.set_facecolor(self._bg)
            ax.text(0.5, 0.5, "No friction data", ha="center", va="center", color=self._fg, transform=ax.transAxes)
            ax.set_xticks([]); ax.set_yticks([])
            img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
            return img, cfg
        # matrix shape: spread rows x slippage cols
        vals = [v for row in matrix for v in row]
        vmin, vmax = min(vals), max(vals)
        abs_max = max(abs(vmin), abs(vmax), 1)
        fig, ax = plt.subplots(figsize=(max(7, len(slips) * 0.6), max(4, len(spreads) * 0.5)), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        ax.set_facecolor(self._bg)
        cmap = plt.get_cmap("RdYlGn")
        for i, sp in enumerate(spreads):
            for j, sl in enumerate(slips):
                v = matrix[i][j]
                norm = 0.5 + 0.5 * (v / abs_max) if abs_max else 0.5
                color = cmap(max(0, min(1, norm)))
                rect = Rectangle((j, len(spreads) - 1 - i), 1, 1, facecolor=color, edgecolor=self._bg, linewidth=1.0)
                ax.add_patch(rect)
                txt = f"{v:,.0f}"
                ax.text(j + 0.5, len(spreads) - 1 - i + 0.5, txt, ha="center", va="center", fontsize=6, color="white" if abs(v) > abs_max * 0.4 else self._fg)
        ax.set_xlim(0, len(slips))
        ax.set_ylim(0, len(spreads))
        ax.set_xticks([i + 0.5 for i in range(len(slips))])
        ax.set_xticklabels([f"{s:.1f}" for s in slips], fontsize=7, color=self._fg)
        ax.set_xlabel("Slippage (pips)", color=self._fg)
        ax.set_yticks([len(spreads) - 1 - i + 0.5 for i in range(len(spreads))])
        ax.set_yticklabels([f"{s:.1f}" for s in spreads], fontsize=7, color=self._fg)
        ax.set_ylabel("Spread (pips)", color=self._fg)
        for spine in ax.spines.values(): spine.set_color(self._grid)
        ax.set_title(title, color=self._fg, fontsize=11)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    def render_noise_survival(
        self, noise: Any, title: str = "Noise Survival Scores", as_svg: bool = False
    ) -> Tuple[str, ChartConfig]:
        """Bar chart of Gaussian/Laplace/Dropout survival scores."""
        scores = [
            float(getattr(noise, "gaussian_survival_score", 0)),
            float(getattr(noise, "laplace_survival_score", 0)),
            float(getattr(noise, "dropout_survival_score", 0)),
        ]
        labels = ["Gaussian", "Laplace", "Dropout"]
        cfg = ChartConfig(
            chart_type="noise_survival",
            title=title,
            data={"labels": labels, "scores": scores, "original_bars": getattr(noise, "original_bars", 0)},
            options={"theme": self.theme},
        )
        if not any(scores):
            # still render placeholder
            pass
        fig, ax = plt.subplots(figsize=(7, 4), dpi=self.dpi)
        fig.patch.set_facecolor(self._bg)
        ax.set_facecolor(self._bg)
        bars = ax.bar(labels, scores, color=[self._accent, self._yellow, self._red], edgecolor=self._fg, linewidth=0.7, alpha=0.9)
        ax.set_ylim(0, 1.05)
        ax.set_ylabel("Survival 0–1", color=self._fg)
        ax.set_title(title, color=self._fg, fontsize=11)
        ax.tick_params(colors=self._fg, labelsize=8)
        ax.grid(True, axis="y", color=self._grid, alpha=0.35, linewidth=0.6)
        for spine in ax.spines.values(): spine.set_color(self._grid)
        for bar, s in zip(bars, scores):
            ax.text(bar.get_x() + bar.get_width() / 2, s + 0.02, f"{s:.2f}", ha="center", va="bottom", color=self._fg, fontsize=8)
        img = _fig_to_svg(fig) if as_svg else _fig_to_base64(fig)
        return img, cfg

    # -------------------------------------------------------------------
    # Full report
    # -------------------------------------------------------------------
    def generate_html_report(
        self,
        results: Optional[BacktestResults] = None,
        optimization_results: Optional[OptimizationResults] = None,
        bars: Any = None,
        experiment_results: Any = None,
        stress_results: Optional[Any] = None,
        title: str = "TrustLedger Research Report",
        output_path: Optional[str] = None,
    ) -> str:
        """Assemble self-contained HTML embedding all chart images + configs.

        At least one of results / optimization_results / experiment_results must be provided.
        """
        sections: List[str] = []
        # collect chart configs for JS serialization (for future interactivity)
        chart_configs: List[Dict[str, Any]] = []

        # Header + styles (dark)
        style = f"""
        :root {{ --bg: {self._bg}; --fg: {self._fg}; --grid: {self._grid}; --accent: {self._accent}; --green: {self._green}; --red: {self._red}; --yellow: {self._yellow}; }}
        * {{ box-sizing: border-box; }} body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.6; padding: 2rem; max-width: 1200px; margin: 0 auto; }}
        h1 {{ color: var(--accent); border-bottom: 1px solid var(--grid); padding-bottom: 0.5rem; }} h2 {{ color: var(--accent); margin: 2rem 0 1rem; border-bottom: 1px solid var(--grid); padding-bottom: 0.3rem; }} .card {{ background: #161b22; border: 1px solid var(--grid); border-radius: 6px; padding: 1.2rem; margin: 1rem 0; }} img.chart {{ width: 100%; border-radius: 6px; border: 1px solid var(--grid); background: var(--bg); }} table {{ border-collapse: collapse; width: 100%; margin: 0.8rem 0; font-size: 0.9rem; }} th,td {{ border: 1px solid var(--grid); padding: 0.4rem 0.6rem; text-align: right; }} th {{ background: #161b22; color: var(--accent); }} td:first-child{{text-align:left}} .pos{{color:var(--green)}} .neg{{color:var(--red)}} code{{background:#1c2128;padding:0.15rem 0.4rem;border-radius:3px}} 
        """

        # Single-arm equity/drawdown
        if results is not None:
            img, cfg = self.render_equity_drawdown(results, title=f"Equity & Drawdown — {getattr(results.config, 'strategy_name', results.manifest.strategy_name) if hasattr(results, 'config') else 'Backtest'}")
            chart_configs.append(cfg.to_dict())
            sections.append(f'<h2>Equity &amp; Drawdown</h2><div class="card"><img class="chart" src="{img}" alt="Equity & Drawdown"/><p style="font-size:0.85rem;color:#8b949e;">Trades: {results.total_trades} | Net P&amp;L ${results.net_pnl:,.2f} | PF {results.profit_factor:.2f} | Sharpe via AnalyticsEngine</p></div>')

            # Trade markers
            img2, cfg2 = self.render_trade_markers(bars, results.trades, title="Price & Trade Markers")
            chart_configs.append(cfg2.to_dict())
            sections.append(f'<h2>Trade Execution Overlay</h2><div class="card"><img class="chart" src="{img2}" alt="Trades"/><p style="font-size:0.85rem;color:#8b949e;">Markers: ^ BUY, v SELL, x exit; dashed SL/TP levels.</p></div>')

            # Monthly heatmap
            from backtest.analytics import AnalyticsEngine
            ae = AnalyticsEngine()
            monthly = ae.compute_monthly(results.trades, results.equity_curve)
            img3, cfg3 = self.render_monthly_heatmap(monthly, title="Monthly Net P&amp;L Heatmap")
            chart_configs.append(cfg3.to_dict())
            sections.append(f'<h2>Monthly Heatmap</h2><div class="card"><img class="chart" src="{img3}" alt="Monthly heatmap"/></div>')

        # Multi-arm experiment (if provided)
        if experiment_results is not None:
            try:
                arms = [("A Baseline", experiment_results.arm_a), ("B RF", experiment_results.arm_b), ("C EDL", experiment_results.arm_c)]
                labeled = [(label, arm) for label, arm in arms]
                # Build synthetic BacktestResults-like for multi equity
                # Just overlay equity curves
                # Create pseudo results list for engine's multi method
                pseudo = []
                for label, arm in arms:
                    # arm is ArmResult; map to BacktestResults-like
                    # Create minimal object with equity_curve etc.
                    class _R: pass
                    r = _R()
                    r.equity_curve = getattr(arm, "equity_curve", [])
                    r.balance_curve = getattr(arm, "balance_curve", [])
                    r.total_trades = getattr(arm.financial, "total_trades", 0) if hasattr(arm, "financial") else 0
                    r.net_pnl = getattr(arm.financial, "net_pnl", 0) if hasattr(arm, "financial") else 0
                    pseudo.append((label, r))
                img_m, cfg_m = self.render_equity_drawdown_multi(pseudo, title="Three-Arm Equity & Drawdown")
                chart_configs.append(cfg_m.to_dict())
                sections.append(f'<h2>Three-Arm Comparison — Equity</h2><div class="card"><img class="chart" src="{img_m}" alt="Multi equity"/></div>')

                # Disagreement
                dis = getattr(experiment_results, "disagreement", None)
                if dis is not None:
                    img_d, cfg_d = self.render_disagreement_chart(
                        getattr(dis, "both_accept", 0), getattr(dis, "both_reject", 0),
                        getattr(dis, "rf_accept_edl_reject", 0), getattr(dis, "edl_accept_rf_reject", 0),
                        title="RF vs EDL Disagreement"
                    )
                    chart_configs.append(cfg_d.to_dict())
                    sections.append(f'<h2>Signal Agreement / Disagreement</h2><div class="card"><img class="chart" src="{img_d}" alt="Disagreement"/></div>')

                # Signal timeline if signals present
                # Try to extract p_vol timelines from stored signals
                if hasattr(experiment_results, "edl_signals") and experiment_results.edl_signals:
                    ts = [s.get("timestamp", "") for s in experiment_results.edl_signals[:800]]
                    pv = [float(s.get("p_vol", s.get("vol_expansion_prob", 0))) for s in experiment_results.edl_signals[:800]]
                    unc = [float(s.get("uncertainty", 0)) for s in experiment_results.edl_signals[:800]]
                    img_s, cfg_s = self.render_signal_timeline(ts, pv, unc, title="EDL $P_{vol}$ & $u$ Timeline")
                    chart_configs.append(cfg_s.to_dict())
                    sections.append(f'<h2>EDL Signal Timeline</h2><div class="card"><img class="chart" src="{img_s}" alt="Signal timeline"/></div>')
            except Exception as e:
                sections.append(f'<div class="card" style="border-color:{self._red};"><strong>Experiment rendering note:</strong> {str(e)[:400]}</div>')

        # Optimization / Walk-forward
        if optimization_results is not None:
            if optimization_results.walk_forward_windows:
                img_w, cfg_w = self.render_walkforward_efficiency(list(optimization_results.walk_forward_windows), title="Walk-Forward IS vs OOS")
                chart_configs.append(cfg_w.to_dict())
                sections.append(f'<h2>Walk-Forward Efficiency</h2><div class="card"><img class="chart" src="{img_w}" alt="WF efficiency"/><p style="font-size:0.85rem;color:#8b949e;">Mean OOS efficiency {optimization_results.oos_efficiency_mean:.3f} ± {optimization_results.oos_efficiency_std:.3f} | folds {optimization_results.n_evaluated}</p></div>')
            # Top params table
            rows = ""
            for i, t in enumerate(optimization_results.top_results[:5]):
                rows += f"<tr><td>{i+1}</td><td><code>{dict(t.params)}</code></td><td>{t.score:.4f}</td><td>{t.sharpe:.2f}</td><td>{t.profit_factor:.2f}</td><td>{t.total_trades}</td></tr>"
            sections.append(f'<h2>Optimization — Top Parameters</h2><div class="card"><table><tr><th>#</th><th>Params</th><th>Score ({optimization_results.objective})</th><th>Sharpe</th><th>PF</th><th>Trades</th></tr>{rows}</table><p style="font-size:0.85rem;color:#8b949e;">n_evaluated {optimization_results.n_evaluated} | best {optimization_results.best_params_dict}</p></div>')

        # Stress testing (Monte Carlo, Friction, Noise)
        if stress_results is not None:
            # Monte Carlo
            mc = getattr(stress_results, "monte_carlo_shuffle", None) or getattr(stress_results, "monte_carlo", None)
            if mc is not None:
                img_mc, cfg_mc = self.render_monte_carlo_histogram(mc, title="Monte Carlo — Net P&L Distribution (Shuffle)")
                chart_configs.append(cfg_mc.to_dict())
                sections.append(f'<h2>Stress — Monte Carlo (Shuffle)</h2><div class="card"><img class="chart" src="{img_mc}" alt="Monte Carlo"/><p style="font-size:0.85rem;color:#8b949e;">p5 {mc.net_pnl_band.p5:,.0f} | p50 {mc.net_pnl_band.p50:,.0f} | p95 {mc.net_pnl_band.p95:,.0f} | RoR {mc.risk_of_ruin:.1%} | VaR {mc.var_95:,.0f} | CVaR {mc.cvar_95:,.0f}</p></div>')
            mc2 = getattr(stress_results, "monte_carlo_bootstrap", None)
            if mc2 is not None:
                img_mc2, cfg_mc2 = self.render_monte_carlo_histogram(mc2, title="Monte Carlo — Net P&L Distribution (Bootstrap)")
                chart_configs.append(cfg_mc2.to_dict())
                sections.append(f'<h2>Stress — Monte Carlo (Bootstrap)</h2><div class="card"><img class="chart" src="{img_mc2}" alt="MC Bootstrap"/><p style="font-size:0.85rem;color:#8b949e;">p5 {mc2.net_pnl_band.p5:,.0f} | p50 {mc2.net_pnl_band.p50:,.0f} | p95 {mc2.net_pnl_band.p95:,.0f} | RoR {mc2.risk_of_ruin:.1%}</p></div>')
            fr = getattr(stress_results, "friction", None)
            if fr is not None:
                img_fr, cfg_fr = self.render_friction_heatmap(fr, title="Friction Sensitivity — Spread vs Slippage")
                chart_configs.append(cfg_fr.to_dict())
                sections.append(f'<h2>Stress — Friction Sensitivity</h2><div class="card"><img class="chart" src="{img_fr}" alt="Friction"/><p style="font-size:0.85rem;color:#8b949e;">Break-even spread {fr.break_even_spread} | slippage {fr.break_even_slippage} | combined {fr.break_even_combined} | baseline ${fr.baseline_net_pnl:,.2f}</p></div>')
            nr = getattr(stress_results, "noise", None)
            if nr is not None:
                img_nr, cfg_nr = self.render_noise_survival(nr, title="Noise Survival Scores")
                chart_configs.append(cfg_nr.to_dict())
                sections.append(f'<h2>Stress — Noise &amp; Gap Survival</h2><div class="card"><img class="chart" src="{img_nr}" alt="Noise survival"/><p style="font-size:0.85rem;color:#8b949e;">Gaussian {nr.gaussian_survival_score:.2f} | Laplace {nr.laplace_survival_score:.2f} | Dropout {nr.dropout_survival_score:.2f} | Overall {getattr(stress_results, "overall_robustness_score", 0):.2f}</p></div>')

        if not sections:
            sections.append('<div class="card">No data provided for visualization.</div>')

        # Serialize configs for JS (future interactivity)
        configs_json = json.dumps(chart_configs, default=str)

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>{style}</style>
</head>
<body>
<h1>{title}</h1>
<p style="color:#8b949e;font-size:0.9rem;">Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | TrustLedger VisualizationEngine (Phase 10F) — self-contained HTML/PNG/SVG, no external deps.</p>
{''.join(sections)}
<script id="chart-configs" type="application/json">{configs_json}</script>
<hr style="border-color: var(--grid); margin-top: 2rem;">
<p style="color:#8b949e;font-size:0.85rem;">Charts embed base64 PNG (matplotlib Agg) + inline config JSON for interactivity. Missing-data panels render placeholders without exception.</p>
</body>
</html>"""
        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(html)
        return html


# ---------------------------------------------------------------------------
# ReportRenderer — thin facade for API parity with ReportGenerator
# ---------------------------------------------------------------------------

class ReportRenderer:
    """Facade that exposes VisualizationEngine via single render() entry point."""

    def __init__(self, theme: str = "dark"):
        self.engine = VisualizationEngine(theme=theme)

    def render(
        self,
        output_path: str,
        results: Optional[BacktestResults] = None,
        optimization_results: Optional[OptimizationResults] = None,
        bars: Any = None,
        experiment_results: Any = None,
        stress_results: Optional[Any] = None,
        title: str = "TrustLedger Report",
    ) -> str:
        html = self.engine.generate_html_report(
            results=results,
            optimization_results=optimization_results,
            bars=bars,
            experiment_results=experiment_results,
            stress_results=stress_results,
            title=title,
            output_path=None,
        )
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        return output_path

    def render_to_string(
        self,
        results: Optional[BacktestResults] = None,
        optimization_results: Optional[OptimizationResults] = None,
        bars: Any = None,
        experiment_results: Any = None,
        stress_results: Optional[Any] = None,
        title: str = "TrustLedger Report",
    ) -> str:
        return self.engine.generate_html_report(
            results=results,
            optimization_results=optimization_results,
            bars=bars,
            experiment_results=experiment_results,
            stress_results=stress_results,
            title=title,
            output_path=None,
        )
