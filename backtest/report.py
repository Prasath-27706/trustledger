"""
ReportGenerator: generates HTML research reports from experiment results.

Produces a self-contained HTML file with:
- Executive summary
- A/B/C comparison table
- Trade retention analysis
- RF vs EDL disagreement
- Equity curves (inline SVG)
- Signal quality analysis
- Limitations and caveats

No external dependencies required (pure HTML/CSS/JS with inline SVG).
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from backtest.analytics import (
    AnalyticsEngine, FinancialMetrics, ComparisonTable,
    DisagreementAnalysis, PeriodicMetrics,
)
from backtest.experiment import ExperimentResults, ArmResult


class ReportGenerator:
    """Generate HTML research report from experiment results."""

    def generate(self, results: ExperimentResults, output_path: str) -> str:
        """Generate complete HTML report. Returns path to written file."""
        html = self._build_html(results)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        return output_path

    def _build_html(self, r: ExperimentResults) -> str:
        a = r.arm_a.financial
        b = r.arm_b.financial
        c = r.arm_c.financial
        comp = r.comparison
        dis = r.disagreement

        # Equity curve SVG data
        eq_a = r.arm_a.equity_curve
        eq_b = r.arm_b.equity_curve
        eq_c = r.arm_c.equity_curve
        max_len = max(len(eq_a), len(eq_b), len(eq_c))
        eq_a += [eq_a[-1]] * (max_len - len(eq_a)) if eq_a else [0] * max_len
        eq_b += [eq_b[-1]] * (max_len - len(eq_b)) if eq_b else [0] * max_len
        eq_c += [eq_c[-1]] * (max_len - len(eq_c)) if eq_c else [0] * max_len

        # Monthly breakdown
        analytics = AnalyticsEngine()
        monthly_a = analytics.compute_monthly(r.arm_a.trades, r.arm_a.equity_curve)
        monthly_b = analytics.compute_monthly(r.arm_b.trades, r.arm_b.equity_curve)
        monthly_c = analytics.compute_monthly(r.arm_c.trades, r.arm_c.equity_curve)

        # Signal counts
        n_rf_accepted = len([s for s in r.rf_signals if s.get("accepted", True)])
        n_rf_rejected = len([s for s in r.rf_signals if not s.get("accepted", True)])
        n_edl_accepted = len([s for s in r.edl_signals if s.get("accepted", True)])
        n_edl_rejected = len([s for s in r.edl_signals if not s.get("accepted", True)])

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Phase 10D: Three-Arm EDL Experiment Report</title>
<style>
:root {{ --bg: #0d1117; --fg: #c9d1d9; --border: #30363d; --accent: #58a6ff; --green: #3fb950; --red: #f85149; --yellow: #d29922; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; background: var(--bg); color: var(--fg); line-height: 1.6; padding: 2rem; max-width: 1200px; margin: 0 auto; }}
h1 {{ color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: 0.5rem; margin-bottom: 1.5rem; }}
h2 {{ color: var(--accent); margin: 2rem 0 1rem; border-bottom: 1px solid var(--border); padding-bottom: 0.3rem; }}
h3 {{ color: var(--fg); margin: 1.5rem 0 0.5rem; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; font-size: 0.9rem; }}
th, td {{ border: 1px solid var(--border); padding: 0.5rem 0.75rem; text-align: right; }}
th {{ background: #161b22; color: var(--accent); }}
td:first-child {{ text-align: left; font-weight: 500; }}
.pos {{ color: var(--green); }}
.neg {{ color: var(--red); }}
.neutral {{ color: var(--yellow); }}
.card {{ background: #161b22; border: 1px solid var(--border); border-radius: 6px; padding: 1.5rem; margin: 1rem 0; }}
.metric-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; }}
.metric {{ text-align: center; }}
.metric .value {{ font-size: 1.8rem; font-weight: 700; color: var(--accent); }}
.metric .label {{ font-size: 0.85rem; color: #8b949e; }}
svg {{ width: 100%; height: 300px; }}
.legend {{ display: flex; gap: 1.5rem; margin: 0.5rem 0; font-size: 0.85rem; }}
.legend span {{ display: flex; align-items: center; gap: 0.3rem; }}
.dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
.warning {{ background: #1c1206; border: 1px solid var(--yellow); border-radius: 6px; padding: 1rem; margin: 1rem 0; }}
.caveat {{ background: #161b22; border-left: 3px solid var(--yellow); padding: 0.75rem 1rem; margin: 0.5rem 0; font-size: 0.9rem; }}
code {{ background: #1c2128; padding: 0.15rem 0.4rem; border-radius: 3px; font-size: 0.85rem; }}
</style>
</head>
<body>

<h1>Phase 10D: Three-Arm EDL Experiment Report</h1>
<p>Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Symbol: {r.bars.symbol if hasattr(r.bars, 'symbol') else 'EURUSD'} | Timeframe: 1H</p>

<div class="warning">
<strong>NOT A TRADING CLAIM.</strong> This report demonstrates predictive signal value, not profitability.
Results do not constitute investment advice. The EA was not optimized; the goal is evidence generation.
</div>

<h2>1. Executive Summary</h2>
<div class="card">
<p><strong>Experiment:</strong> Does VOL_EXPANSION prediction provide incremental useful information when applied to TopBottomEA?</p>
<p><strong>Design:</strong> Three-arm controlled experiment with identical conditions except filtering layer.</p>
<ul style="margin-top: 0.5rem;">
<li><strong>Arm A (Baseline):</strong> TopBottomEA, no filter — {a.total_trades} trades, net P&L ${a.net_pnl:,.2f}</li>
<li><strong>Arm B (RF):</strong> TopBottomEA + RF VOL_EXPANSION filter — {b.total_trades} trades, net P&L ${b.net_pnl:,.2f}</li>
<li><strong>Arm C (EDL-K2):</strong> TopBottomEA + EDL-K2 VOL_EXPANSION filter — {c.total_trades} trades, net P&L ${c.net_pnl:,.2f}</li>
</ul>
<p style="margin-top: 0.5rem;"><strong>Key findings:</strong></p>
<ul>
<li>Baseline win rate: {a.win_rate:.1%} | RF: {b.win_rate:.1%} | EDL: {c.win_rate:.1%}</li>
<li>Baseline profit factor: {a.profit_factor:.2f} | RF: {b.profit_factor:.2f} | EDL: {c.profit_factor:.2f}</li>
<li>Baseline Sharpe: {a.sharpe_ratio:.2f} | RF: {b.sharpe_ratio:.2f} | EDL: {c.sharpe_ratio:.2f}</li>
<li>Trade retention: RF {comp.retention_b:.0f}% | EDL {comp.retention_c:.0f}%</li>
</ul>
</div>

<h2>2. Experiment Configuration</h2>
<div class="card">
<table>
<tr><th>Parameter</th><th>Value</th></tr>
<tr><td>Symbol</td><td>{r.bars.symbol if hasattr(r.bars, 'symbol') else 'EURUSD'}</td></tr>
<tr><td>Timeframe</td><td>1H</td></tr>
<tr><td>Bars</td><td>{len(r.bars)}</td></tr>
<tr><td>Decision timing</td><td>BAR_CLOSE</td></tr>
<tr><td>EA</td><td>TopBottomEA (BB squeeze + WPR)</td></tr>
<tr><td>SL</td><td>800 points (80 pips)</td></tr>
<tr><td>TP</td><td>300 points (30 pips)</td></tr>
<tr><td>Starting balance</td><td>${a.initial_balance:,.2f}</td></tr>
<tr><td>Spread</td><td>0 points</td></tr>
<tr><td>Commission</td><td>0 per lot</td></tr>
<tr><td>RF filter threshold</td><td>{r.arm_a.config.filter_threshold if r.arm_a.config.filter_threshold else 'N/A (baseline)'}</td></tr>
<tr><td>EDL filter threshold</td><td>{r.arm_c.config.filter_threshold or 'N/A'}</td></tr>
</table>
</div>

<h2>3. A/B/C Comparison</h2>
<table>
<tr><th>Metric</th><th>A Baseline</th><th>B RF</th><th>C EDL-K2</th><th>B-A</th><th>C-A</th><th>C-B</th></tr>
{''.join(f'<tr><td>{label}</td><td>{v["A"]:.4f}</td><td>{v["B"]:.4f}</td><td>{v["C"]:.4f}</td><td class="{"pos" if v["B-A"] > 0 else "neg" if v["B-A"] < 0 else "neutral"}">{v["B-A"]:+.4f}</td><td class="{"pos" if v["C-A"] > 0 else "neg" if v["C-A"] < 0 else "neutral"}">{v["C-A"]:+.4f}</td><td class="{"pos" if v["C-B"] > 0 else "neg" if v["C-B"] < 0 else "neutral"}">{v["C-B"]:+.4f}</td></tr>' for label, v in comp.metrics.items())}
</table>

<h2>4. Trade Retention Analysis</h2>
<div class="card">
<div class="metric-grid">
<div class="metric"><div class="value">{a.total_trades}</div><div class="label">Baseline trades (100%)</div></div>
<div class="metric"><div class="value">{b.total_trades}</div><div class="label">RF retained ({comp.retention_b:.0f}%)</div></div>
<div class="metric"><div class="value">{c.total_trades}</div><div class="label">EDL retained ({comp.retention_c:.0f}%)</div></div>
</div>
<h3>What did the filters remove?</h3>
<table>
<tr><th>Filter</th><th>Rejected trades</th><th>Rejected win rate</th><th>Avg rejected P&L</th></tr>
<tr><td>RF</td><td>{n_rf_rejected}</td><td>{comp.rejected_b_win_rate:.1%}</td><td>—</td></tr>
<tr><td>EDL</td><td>{n_edl_rejected}</td><td>{comp.rejected_c_win_rate:.1%}</td><td>—</td></tr>
</table>
</div>

<h2>5. RF vs EDL Disagreement</h2>
<div class="card">
<table>
<tr><th>Category</th><th>Count</th><th>Description</th></tr>
<tr><td>Both accept</td><td>{dis.both_accept}</td><td>RF and EDL agree: trade</td></tr>
<tr><td>Both reject</td><td>{dis.both_reject}</td><td>RF and EDL agree: no trade</td></tr>
<tr><td>RF accepts / EDL rejects</td><td>{dis.rf_accept_edl_reject}</td><td>EDL more conservative</td></tr>
<tr><td>EDL accepts / RF rejects</td><td>{dis.edl_accept_rf_reject}</td><td>EDL more permissive</td></tr>
</table>
<h3>Outcome of Disagreements</h3>
<table>
<tr><th>Case</th><th>Win rate</th><th>Avg P&L</th></tr>
<tr><td>RF-only accept</td><td>{dis.rf_only_accept_win_rate:.1%}</td><td>${dis.rf_only_accept_avg_pnl:,.2f}</td></tr>
<tr><td>EDL-only accept</td><td>{dis.edl_only_accept_win_rate:.1%}</td><td>${dis.edl_only_accept_avg_pnl:,.2f}</td></tr>
</table>
</div>

<h2>6. Equity Curves</h2>
<div class="card">
<div class="legend">
<span><span class="dot" style="background: #58a6ff;"></span> A Baseline</span>
<span><span class="dot" style="background: #3fb950;"></span> B RF</span>
<span><span class="dot" style="background: #f85149;"></span> C EDL-K2</span>
</div>
{self._equity_svg(eq_a, eq_b, eq_c)}
</div>

<h2>7. Monthly Breakdown</h2>
<h3>Arm A (Baseline)</h3>
{self._monthly_table(monthly_a)}
<h3>Arm B (RF)</h3>
{self._monthly_table(monthly_b)}
<h3>Arm C (EDL-K2)</h3>
{self._monthly_table(monthly_c)}

<h2>8. Limitations</h2>
<div class="caveat">
<ul>
<li>Single-symbol (EURUSD), single-timeframe (1H), single-period experiment.</li>
<li>No parameter optimization — EA is used as-is.</li>
<li>RF predictions use ATR-based heuristic, not a trained RF model.</li>
<li>EDL model may have prediction gaps (returns None → default to accept).</li>
<li>MAE/MFE computed from entry/exit prices only (not intra-trade extremes).</li>
<li>No slippage model applied in this first experiment.</li>
<li>Results require out-of-sample validation before any trading decision.</li>
</ul>
</div>

<h2>9. Conclusion</h2>
<div class="card">
<p>This experiment provides <strong>descriptive evidence</strong> on whether VOL_EXPANSION
prediction adds value to TopBottomEA. The three-arm design isolates:</p>
<ul>
<li><strong>A→B:</strong> Whether the VOL_EXPANSION filtering concept improves the EA.</li>
<li><strong>A→C:</strong> Whether EDL improves the EA.</li>
<li><strong>B→C:</strong> Whether EDL provides incremental value over RF.</li>
</ul>
<p style="margin-top: 0.5rem;">Possible conclusions remain open:</p>
<ol>
<li>EDL improves the EA</li>
<li>EDL does not materially improve the EA</li>
<li>EDL worsens the EA</li>
<li>EDL improves some risk metrics but not return</li>
<li>RF outperforms EDL</li>
<li>EDL provides incremental value over RF</li>
<li>Results are unstable and require further validation</li>
</ol>
<p style="margin-top: 0.5rem;"><strong>This system is not biased toward any outcome.</strong></p>
</div>

<hr style="margin-top: 2rem; border-color: var(--border);">
<p style="color: #8b949e; font-size: 0.85rem;">Phase 10D Report | TrustLedger Research | Generated by AnalyticsEngine</p>
</body>
</html>"""

    def _equity_svg(self, eq_a: List[float], eq_b: List[float], eq_c: List[float]) -> str:
        """Generate inline SVG for equity curves."""
        if not eq_a:
            return "<p>No equity data.</p>"

        all_vals = eq_a + eq_b + eq_c
        min_v = min(all_vals) if all_vals else 0
        max_v = max(all_vals) if all_vals else 1
        v_range = max_v - min_v if max_v != min_v else 1

        width = 1100
        height = 280
        pad = 40

        def to_path(data, color):
            if not data:
                return ""
            n = len(data)
            points = []
            for i, v in enumerate(data):
                x = pad + (i / max(n - 1, 1)) * (width - 2 * pad)
                y = pad + (1 - (v - min_v) / v_range) * (height - 2 * pad)
                points.append(f"{x:.1f},{y:.1f}")
            return f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2"/>'

        return f"""<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg">
<rect width="{width}" height="{height}" fill="#161b22" rx="6"/>
<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{height-pad}" stroke="#30363d" stroke-width="1"/>
<line x1="{pad}" y1="{height-pad}" x2="{width-pad}" y2="{height-pad}" stroke="#30363d" stroke-width="1"/>
<text x="{pad-5}" y="{pad+5}" fill="#8b949e" font-size="10" text-anchor="end">${max_v:,.0f}</text>
<text x="{pad-5}" y="{height-pad+5}" fill="#8b949e" font-size="10" text-anchor="end">${min_v:,.0f}</text>
{to_path(eq_a, '#58a6ff')}
{to_path(eq_b, '#3fb950')}
{to_path(eq_c, '#f85149')}
</svg>"""

    def _monthly_table(self, monthly: List[PeriodicMetrics]) -> str:
        if not monthly:
            return "<p>No trades in this period.</p>"
        rows = ""
        for m in monthly:
            rows += f"""<tr>
<td>{m.period}</td><td>{m.trades}</td>
<td class="{"pos" if m.net_pnl > 0 else "neg"}">${m.net_pnl:,.2f}</td>
<td>{m.win_rate:.1%}</td><td>{m.profit_factor:.2f}</td>
<td>{m.sharpe_ratio:.2f}</td></tr>"""
        return f"""<table>
<tr><th>Period</th><th>Trades</th><th>Net P&L</th><th>Win Rate</th><th>PF</th><th>Sharpe</th></tr>
{rows}</table>"""
