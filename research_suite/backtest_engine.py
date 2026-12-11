"""
Research Suite — TrustLedger Backtesting Engine

Three modes:
  1. Algo mode: user-defined strategy (inherits BaseStrategy) tested on
     real MT5 historical bars with the full TrustLedger pipeline.
  2. Manual mode: paper trading on historical data with manual buy/sell/close.
  3. Compare mode: run both pipeline-on and pipeline-off automatically and
     return a side-by-side comparison including a buy-and-hold benchmark.

Key improvements over previous version:
  - Correct P&L calculation for forex, JPY pairs, indices, and metals.
  - Rewind/seek backward now restores balance + closes ghost trades.
  - Extended metrics: Sortino, Calmar, CAGR, monthly returns, avg hold bars.
  - BaseStrategy + Portfolio framework for user-defined algo strategies.
"""
import os
import json
import time
import math
import logging
import inspect
import textwrap
import numpy as np
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class Bar:
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 100.0
    symbol: str = "EURUSD.m"


@dataclass
class Trade:
    ticket: int
    symbol: str
    side: str                      # "BUY" | "SELL"
    volume: float
    entry_price: float
    entry_time: str
    entry_bar_idx: int = 0
    tp_price: Optional[float] = None
    sl_price: Optional[float] = None
    exit_price: Optional[float] = None
    exit_time: Optional[str] = None
    exit_bar_idx: Optional[int] = None
    pnl: float = 0.0
    exit_reason: str = ""
    regime_at_entry: str = ""
    uncertainty_at_entry: float = 0.0
    m_t_at_entry: float = 0.0


@dataclass
class PipelineSnapshot:
    bar_index: int
    timestamp: str
    symbol: str
    price: float
    regime: str = "ranging"
    beliefs: Dict[str, float] = field(default_factory=dict)
    epistemic_u: float = 0.0
    conformal_lower: float = 0.0
    conformal_upper: float = 0.0
    conformal_q: float = 0.0
    m_t: float = 0.0
    gate_approved: bool = True
    gate_reason: str = "approved"
    size_scale: float = 1.0
    expansion_prob: Optional[float] = None
    vol_expansion: Optional[bool] = None
    edl_mode: str = "none"
    signal: str = "HOLD"
    trade_executed: bool = False


@dataclass
class BacktestResult:
    mode: str
    symbol: str
    start_time: str
    end_time: str
    total_bars: int
    initial_balance: float
    final_balance: float
    total_pnl: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    sharpe_ratio: float
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0
    cagr: float = 0.0
    max_drawdown_pct: float = 0.0
    max_drawdown_bars: int = 0
    avg_trade_pnl: float = 0.0
    avg_winner: float = 0.0
    avg_loser: float = 0.0
    avg_hold_bars: float = 0.0
    expectancy: float = 0.0
    recovery_bars: int = 0
    trades: List[Dict] = field(default_factory=list)
    equity_curve: List[float] = field(default_factory=list)
    pipeline_snapshots: List[Dict] = field(default_factory=list)
    monthly_returns: Dict[str, float] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Historical data loader
# ---------------------------------------------------------------------------

def fetch_historical_bars(
    symbol: str, timeframe: str = "1m", count: int = 2000, bridge_url: str = None,
) -> List[Bar]:
    # --- Local Parquet store first (decades of M1 data, no bridge needed) ---
    try:
        from data_store import get_bars as _local_bars, get_date_range as _local_range
        # Only use local store for M1 data
        tf = timeframe.lower().strip()
        if tf in ("1m", "m1", "1min", "minute"):
            local = _local_bars(symbol)
            if local:
                logger.info(
                    "Local store hit for %s: %d bars (%s → %s)",
                    symbol, len(local),
                    local[0].timestamp, local[-1].timestamp,
                )
                # Return the last `count` bars (most recent) to match bridge behavior
                tail = local[-count:] if len(local) > count else local
                return [
                    Bar(timestamp=b.timestamp, open=b.open, high=b.high,
                        low=b.low, close=b.close, volume=b.volume,
                        symbol=symbol)
                    for b in tail
                ]
    except Exception as e:
        logger.debug("Local store unavailable for %s: %s", symbol, e)

    # --- Fallback: MT5 bridge ---
    import httpx
    bridge_url = bridge_url or os.getenv("MT5_BRIDGE_URL", "http://localhost:8001")
    try:
        r = httpx.get(
            f"{bridge_url}/history",
            params={"symbol": symbol, "timeframe": timeframe, "count": count},
            timeout=15.0,
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("status") == "success":
                return [
                    Bar(timestamp=b["timestamp"], open=b["open"], high=b["high"],
                        low=b["low"], close=b["close"], volume=b.get("volume", 100),
                        symbol=symbol)
                    for b in data.get("bars", [])
                ]
    except Exception as e:
        logger.error(f"Failed to fetch bars for {symbol}: {e}")
    return []


# ---------------------------------------------------------------------------
# P&L helpers (correct for all instrument types)
# ---------------------------------------------------------------------------

def _pip_value(symbol: str) -> float:
    """Return the pip value (price movement for 1 pip) for a given symbol."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if "JPY" in s:
        return 0.01
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                              "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0          # indices: 1 point = 1 pip
    if any(x in s for x in ["XAU", "GOLD", "XAG", "SILVER"]):
        return 0.01         # metals: $0.01 per pip
    if any(x in s for x in ["WTI", "OIL", "BRENT"]):
        return 0.01
    return 0.0001           # standard forex


def _contract_size(symbol: str) -> float:
    """Return the contract size (units per lot) for a given symbol."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                              "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0          # indices: 1 unit per lot
    if any(x in s for x in ["XAU", "GOLD"]):
        return 100.0        # gold: 100 troy oz per lot
    if any(x in s for x in ["XAG", "SILVER"]):
        return 5000.0       # silver: 5000 troy oz per lot
    if any(x in s for x in ["WTI", "OIL", "BRENT"]):
        return 1000.0       # oil: 1000 barrels per lot
    if "JPY" in s:
        return 100000.0     # JPY pairs: same lot but different pip
    return 100000.0         # standard forex


def _calc_pnl(symbol: str, side: str, entry_price: float, exit_price: float,
              volume: float) -> float:
    """
    Correct PnL calculation for any instrument type.
    Returns PnL in account currency (USD).
    """
    pv = _pip_value(symbol)
    cs = _contract_size(symbol)
    price_diff = exit_price - entry_price
    if side == "SELL":
        price_diff = -price_diff
    # pnl = (price_diff / pip_value) * pip_value * contract_size * volume
    # simplifies to: price_diff * contract_size * volume
    return price_diff * cs * volume


def _pips_to_price(symbol: str, pips: float) -> float:
    """Convert a pip count to a price distance."""
    return pips * _pip_value(symbol)


# ---------------------------------------------------------------------------
# Performance metrics (extended)
# ---------------------------------------------------------------------------

def compute_metrics(trades: List[Trade], equity_curve: List[float],
                    initial_balance: float, total_bars: int,
                    bars: List[Bar] = None) -> Dict[str, Any]:
    if not trades:
        return {
            "total_trades": 0, "winning_trades": 0, "losing_trades": 0,
            "win_rate": 0, "profit_factor": 0, "sharpe_ratio": 0,
            "sortino_ratio": 0, "calmar_ratio": 0, "cagr": 0,
            "max_drawdown_pct": 0, "max_drawdown_bars": 0,
            "avg_trade_pnl": 0, "avg_winner": 0, "avg_loser": 0,
            "avg_hold_bars": 0, "expectancy": 0,
            "recovery_bars": total_bars, "total_pnl": 0,
            "monthly_returns": {},
        }

    pnls = [t.pnl for t in trades]
    winners = [p for p in pnls if p > 0]
    losers = [p for p in pnls if p <= 0]
    total_pnl = sum(pnls)
    win_rate = len(winners) / len(pnls) if pnls else 0
    profit_factor = min(sum(winners) / abs(sum(losers)), 999.99) if losers and abs(sum(losers)) > 0 else 999.99
    avg_trade = float(np.mean(pnls)) if pnls else 0
    avg_winner = float(np.mean(winners)) if winners else 0
    avg_loser = float(np.mean(losers)) if losers else 0
    expectancy = win_rate * avg_winner + (1 - win_rate) * avg_loser

    # Hold bars
    hold_bars = []
    for t in trades:
        if t.exit_bar_idx is not None and t.entry_bar_idx is not None:
            hold_bars.append(max(0, t.exit_bar_idx - t.entry_bar_idx))
    avg_hold_bars = float(np.mean(hold_bars)) if hold_bars else 0.0

    # Sharpe
    if len(pnls) > 1:
        returns = np.array(pnls) / initial_balance
        sharpe = min(float(np.mean(returns) / (np.std(returns) + 1e-10) * np.sqrt(252 * 24 * 60)), 999.99)
    else:
        sharpe = 0.0

    # Sortino (downside std only)
    if len(pnls) > 1:
        returns_arr = np.array(pnls) / initial_balance
        downside = returns_arr[returns_arr < 0]
        downside_std = float(np.std(downside)) if len(downside) > 0 else 1e-10
        sortino = min(float(np.mean(returns_arr) / (downside_std + 1e-10) * np.sqrt(252 * 24 * 60)), 999.99)
    else:
        sortino = 0.0

    # Max drawdown
    equity = np.array(equity_curve) if equity_curve else np.array([initial_balance])
    peak = np.maximum.accumulate(equity)
    drawdown = (peak - equity) / (peak + 1e-10)
    max_dd_pct = float(np.max(drawdown)) * 100
    max_dd_idx = int(np.argmax(drawdown))
    max_dd_bars = len(equity) - max_dd_idx

    # CAGR — estimate years from bar count (assume 1m bars, 252 trading days, 1440 min/day)
    years_approx = total_bars / (252.0 * 1440.0) if total_bars > 0 else 1.0
    years_approx = max(years_approx, 1.0 / 365.0)  # at least 1 day
    final_balance = equity_curve[-1] if equity_curve else initial_balance
    cagr = float((final_balance / initial_balance) ** (1.0 / years_approx) - 1.0) * 100

    # Calmar = CAGR / max_drawdown_pct
    calmar = min(cagr / (max_dd_pct + 1e-10), 999.99) if max_dd_pct > 0 else 0.0

    # Recovery bars
    recovery_bars = total_bars
    if max_dd_idx < len(equity) - 1:
        peak_val = equity[max_dd_idx]
        for i in range(max_dd_idx, len(equity)):
            if equity[i] >= peak_val:
                recovery_bars = i - max_dd_idx
                break

    # Monthly returns (keyed "YYYY-MM")
    monthly: Dict[str, float] = {}
    for t in trades:
        if t.exit_time:
            key = str(t.exit_time)[:7]  # "YYYY-MM"
            monthly[key] = monthly.get(key, 0.0) + t.pnl

    def _safe(v):
        if isinstance(v, float) and (math.isinf(v) or math.isnan(v)):
            return 0.0
        return v

    return {
        "total_trades": len(trades),
        "winning_trades": len(winners),
        "losing_trades": len(losers),
        "win_rate": round(_safe(win_rate), 4),
        "profit_factor": round(_safe(profit_factor), 4),
        "sharpe_ratio": round(_safe(sharpe), 4),
        "sortino_ratio": round(_safe(sortino), 4),
        "calmar_ratio": round(_safe(calmar), 4),
        "cagr": round(_safe(cagr), 4),
        "max_drawdown_pct": round(_safe(max_dd_pct), 4),
        "max_drawdown_bars": max_dd_bars,
        "avg_trade_pnl": round(_safe(avg_trade), 6),
        "avg_winner": round(_safe(avg_winner), 6),
        "avg_loser": round(_safe(avg_loser), 6),
        "avg_hold_bars": round(_safe(avg_hold_bars), 2),
        "expectancy": round(_safe(expectancy), 6),
        "recovery_bars": recovery_bars,
        "total_pnl": round(_safe(total_pnl), 6),
        "monthly_returns": {k: round(_safe(v), 4) for k, v in sorted(monthly.items())},
    }


# ---------------------------------------------------------------------------
# TrustLedger Pipeline (per-bar)
# ---------------------------------------------------------------------------

class TrustLedgerPipeline:
    def __init__(self, use_edl=True, use_crc=True, use_guardian=True, timeframe: str = "1H"):
        self.use_edl = use_edl
        self.use_crc = use_crc
        self.use_guardian = use_guardian
        self.timeframe = timeframe
        self._bin = None
        self._bin_resolved = False
        self._rule_clf = None
        self._pcrc = None
        self._guardian = None
        self._extractor = None
        self._bar_history: List[Bar] = []
        self._nonconformity_history: List[float] = []
        self._pending_prediction: Optional[float] = None
        self._settled_count: int = 0
        self._q_rel_history: List[float] = []

    @staticmethod
    def _bar_epoch(ts: str) -> float:
        """Bar timestamp -> epoch seconds, matching engine/mechanism_pipeline._epoch."""
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            dt = datetime.fromisoformat(str(ts).replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()

    def _ensure_models(self):
        if self._rule_clf is None and self.use_edl:
            # Deterministic regime source (RegimeClassifier thresholds) — the
            # archived 3-class net is never loaded on this execution path.
            from layer3_regime.classifier import RegimeClassifier
            self._rule_clf = RegimeClassifier()
        if self._pcrc is None and self.use_crc:
            from layer4_calibration.pcrc import ProvenanceConformalController
            self._pcrc = ProvenanceConformalController(target_coverage=0.95)
        if self._guardian is None and self.use_guardian:
            from layer2_validation.guardian import MetaCognitiveGuardian
            # Parity with the deployed chain (engine/mechanism_pipeline.py).
            self._guardian = MetaCognitiveGuardian(max_epistemic_uncertainty=0.60)
        if self._extractor is None:
            from layer3_regime.real_data_pipeline import RealDataFeatureExtractor
            self._extractor = RealDataFeatureExtractor()

    def _update_size_scale(self, snap: PipelineSnapshot, bar: Bar) -> None:
        """Dynamic sizing ladder (gold_snap_benchmark.py:335-355):
        size_scale = min(u_scale, conf_scale), warmup -> 1.0."""
        conf_scale = 1.0
        if snap.conformal_q > 0.0:
            q_rel = snap.conformal_q / max(bar.close, 1e-12)
            self._q_rel_history.append(q_rel)
            if len(self._q_rel_history) > 200:
                self._q_rel_history = self._q_rel_history[-200:]
            if len(self._q_rel_history) > 10:
                conf_scale = float(np.clip(
                    float(np.median(self._q_rel_history)) / max(q_rel, 1e-12), 0.0, 1.5,
                ))
        u_scale = 1.0
        if snap.epistemic_u > 0.38:
            u_scale = 0.5
        elif snap.epistemic_u < 0.25 and snap.vol_expansion is True:
            u_scale = 1.5
        snap.size_scale = round(float(min(u_scale, conf_scale)), 4)

    def process_bar(self, bar: Bar, signal: str = "HOLD") -> PipelineSnapshot:
        self._ensure_models()
        self._bar_history.append(bar)
        snap = PipelineSnapshot(
            bar_index=len(self._bar_history) - 1, timestamp=bar.timestamp,
            symbol=bar.symbol, price=bar.close, signal=signal,
        )

        if self.use_edl:
            # Rule-based regime on real indicator features (RegimeClassifier
            # thresholds) — the archived 3-class net is never loaded here.
            try:
                if len(self._bar_history) >= 20:
                    bars_dicts = [
                        {"timestamp": b.timestamp, "open": b.open, "high": b.high,
                         "low": b.low, "close": b.close, "volume": b.volume}
                        for b in self._bar_history
                    ]
                    X, Y, samples = self._extractor.extract_features_and_labels(bars_dicts, symbol=bar.symbol)
                    last = samples[-1]
                    from layer3_regime.classifier import RegimeFeatures
                    rf = RegimeFeatures(
                        atr=last.atr, adx=last.adx, realised_volatility=last.realised_volatility,
                        log_return=last.log_return, volume_ratio=last.volume_ratio,
                    )
                    snap.regime = self._rule_clf.classify(rf).value
                    snap.beliefs = {snap.regime: 1.0}
            except Exception:
                snap.regime = "ranging"
            # Binary expansion head: u + expansion flag; sensor-only when no
            # head is trained for this symbol/timeframe (edl_mode stays "none").
            try:
                if not self._bin_resolved:
                    from layer3_regime.binary_edl import BinaryExpansionHead
                    self._bin = BinaryExpansionHead.resolve(bar.symbol, self.timeframe)
                    self._bin_resolved = True
                if self._bin is not None:
                    from layer3_regime.binary_edl import extract_features_for_head
                    f_head = extract_features_for_head(self._bin, self._bar_history)
                    if f_head is not None:
                        out = self._bin.predict(f_head)
                        snap.epistemic_u = round(out.u, 4)
                        snap.expansion_prob = round(out.p_expand, 4)
                        snap.vol_expansion = out.expansion
                        snap.edl_mode = "binary"
            except Exception:
                # No model numbers rather than fabricated ones.
                snap.epistemic_u = 0.0
                snap.expansion_prob = None
                snap.vol_expansion = None
                snap.edl_mode = "none"

        if self.use_crc:
            epoch = self._bar_epoch(bar.timestamp)
            # Settle the previous bar's forecast against this bar's close so the
            # P-CRC provenance history actually grows (it drives the quantile).
            if self._pending_prediction is not None:
                self._pcrc.record_execution(
                    node_id=f"rc_{self._settled_count}",
                    prediction=self._pending_prediction,
                    actual_outcome=bar.close,
                    slippage=0.0,
                    timestamp=epoch,
                )
                self._settled_count += 1
            self._pending_prediction = bar.close
            if self._settled_count > 10:
                try:
                    interval = self._pcrc.calibrate_prediction(bar.close, current_time=epoch)
                    snap.conformal_lower = round(interval.lower_bound, 6)
                    snap.conformal_upper = round(interval.upper_bound, 6)
                    snap.conformal_q = round(interval.quantile_q, 6)
                except Exception:
                    snap.conformal_lower = bar.close * 0.999
                    snap.conformal_upper = bar.close * 1.001

        if self.use_guardian:
            try:
                from layer2_validation.guardian import MarketFeedHealth
                from layer3_regime.classifier import Regime
                feed = MarketFeedHealth(
                    latency_ms=10.0, bid_ask_spread=0.0001,
                    normal_spread_baseline=0.0001, is_stale=False,
                )
                try:
                    regime = Regime(snap.regime)
                except ValueError:
                    regime = Regime.RANGING
                # Conformal radius is passed RELATIVE to price: P-CRC scores are
                # in price units, guardian's max_conformal_radius=0.02 is a ~2% bound.
                decision = self._guardian.inspect_decision(
                    strategy_id="research_backtest",
                    feed_health=feed,
                    conformal_radius=snap.conformal_q / max(bar.close, 1e-12),
                    regime=regime,
                    epistemic_uncertainty=snap.epistemic_u,
                    # False -> LOW_VOLATILITY_EXPANSION; None (no head) -> inactive.
                    vol_expansion_detected=snap.vol_expansion,
                )
                snap.m_t = round(float(decision.metrics.get("m_t", decision.composite_score)), 4)
                snap.gate_approved = decision.approved
                snap.gate_reason = decision.refusal_reason or "approved"
            except Exception:
                # Fail closed: if the guardian cannot rule, the trade cannot pass.
                snap.m_t = 0.0
                snap.gate_approved = False
                snap.gate_reason = "guardian_error"

        self._update_size_scale(snap, bar)

        return snap

    def update_nonconformity(self, error: float):
        """Passive stat only — the P-CRC history feeding the conformal band is
        grown via pcrc.record_execution() inside process_bar()."""
        self._nonconformity_history.append(error)
        if len(self._nonconformity_history) > 200:
            self._nonconformity_history = self._nonconformity_history[-200:]


# ---------------------------------------------------------------------------
# Custom Strategy Framework (QuantConnect-style)
# ---------------------------------------------------------------------------

class Portfolio:
    """
    Portfolio object passed to BaseStrategy.on_bar().
    Provides buy(), sell(), close_all() and read-only account state.
    """
    def __init__(self, engine: "AlgoBacktestEngine", bar_idx: int, bar: Bar):
        self._engine = engine
        self._bar_idx = bar_idx
        self._bar = bar

    # ---- read-only properties ----
    @property
    def balance(self) -> float:
        return self._engine._balance

    @property
    def equity(self) -> float:
        return self._engine._calc_equity(self._bar)

    @property
    def open_trades(self) -> List[Trade]:
        return list(self._engine._open_trades)

    # ---- actions ----
    def buy(self, lot: float = 0.01, tp_pips: float = 0.0, sl_pips: float = 0.0):
        self._engine._open_trade("BUY", lot, self._bar, self._bar_idx, tp_pips, sl_pips)

    def sell(self, lot: float = 0.01, tp_pips: float = 0.0, sl_pips: float = 0.0):
        self._engine._open_trade("SELL", lot, self._bar, self._bar_idx, tp_pips, sl_pips)

    def close_all(self):
        self._engine._close_all_trades(self._bar, self._bar_idx, reason="STRATEGY")

    def close(self, ticket: int):
        self._engine._close_trade(ticket, self._bar, self._bar_idx, reason="STRATEGY")


class BaseStrategy(ABC):
    """
    Inherit from this class to build a custom backtest strategy.

    Example:
        class MyStrategy(BaseStrategy):
            def on_start(self):
                self.fast = []
                self.slow = []

            def on_bar(self, bar, history, portfolio):
                self.fast.append(bar.close)
                if len(self.fast) > 10: self.fast.pop(0)
                self.slow.append(bar.close)
                if len(self.slow) > 30: self.slow.pop(0)
                if len(self.fast) < 10 or len(self.slow) < 30:
                    return
                if np.mean(self.fast) > np.mean(self.slow) and not portfolio.open_trades:
                    portfolio.buy(lot=0.01, tp_pips=50, sl_pips=30)
                elif np.mean(self.fast) < np.mean(self.slow) and portfolio.open_trades:
                    portfolio.close_all()

            def on_stop(self):
                pass
    """
    name: str = "unnamed"
    description: str = ""

    @abstractmethod
    def on_start(self) -> None:
        """Called once before the first bar. Initialize state here."""

    @abstractmethod
    def on_bar(self, bar: Bar, history: List[Bar], portfolio: Portfolio) -> None:
        """Called once per revealed bar. Use portfolio.buy/sell/close_all."""

    def on_stop(self) -> None:
        """Called after the last bar."""


class SMAStrategy(BaseStrategy):
    """Built-in SMA Crossover reference implementation."""
    name = "SMA Crossover"
    description = "Enter BUY on fast SMA crossing above slow SMA, SELL on cross below."

    def __init__(self, fast_period=10, slow_period=30, tp_pips=50.0, sl_pips=30.0, volume=0.01):
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.tp_pips = tp_pips
        self.sl_pips = sl_pips
        self.volume = volume
        self._fast: List[float] = []
        self._slow: List[float] = []

    def on_start(self) -> None:
        self._fast = []
        self._slow = []

    def on_bar(self, bar: Bar, history: List[Bar], portfolio: Portfolio) -> None:
        self._fast.append(bar.close)
        self._slow.append(bar.close)
        if len(self._fast) > self.fast_period:
            self._fast.pop(0)
        if len(self._slow) > self.slow_period:
            self._slow.pop(0)

        if len(self._fast) < self.fast_period or len(self._slow) < self.slow_period:
            return

        fast_avg = float(np.mean(self._fast))
        slow_avg = float(np.mean(self._slow))
        prev_fast = float(np.mean(self._fast[:-1])) if len(self._fast) > 1 else fast_avg
        prev_slow = float(np.mean(self._slow[:-1])) if len(self._slow) > 1 else slow_avg

        open_sides = {t.side for t in portfolio.open_trades}

        if fast_avg > slow_avg and prev_fast <= prev_slow:
            # Bullish crossover
            if "SELL" in open_sides:
                portfolio.close_all()
            if not portfolio.open_trades:
                portfolio.buy(lot=self.volume, tp_pips=self.tp_pips, sl_pips=self.sl_pips)
        elif fast_avg < slow_avg and prev_fast >= prev_slow:
            # Bearish crossover
            if "BUY" in open_sides:
                portfolio.close_all()
            if not portfolio.open_trades:
                portfolio.sell(lot=self.volume, tp_pips=self.tp_pips, sl_pips=self.sl_pips)

    def on_stop(self) -> None:
        pass


def execute_strategy_code(code: str) -> Optional[BaseStrategy]:
    """
    Dynamically execute a user-provided Python strategy code string.
    The code must define exactly one class that inherits BaseStrategy.
    Returns an instance of that class or raises ValueError.
    """
    namespace = {
        "BaseStrategy": BaseStrategy,
        "Bar": Bar,
        "Portfolio": Portfolio,
        "np": np,
        "List": List,
        "Dict": Dict,
        "Optional": Optional,
    }
    try:
        exec(textwrap.dedent(code), namespace)
    except SyntaxError as e:
        raise ValueError(f"Syntax error in strategy code: {e}")

    strategy_classes = [
        v for v in namespace.values()
        if isinstance(v, type) and issubclass(v, BaseStrategy) and v is not BaseStrategy
    ]
    if not strategy_classes:
        raise ValueError("No class inheriting BaseStrategy found in strategy code.")
    if len(strategy_classes) > 1:
        raise ValueError(f"Multiple BaseStrategy subclasses found: {[c.__name__ for c in strategy_classes]}")

    cls = strategy_classes[0]
    try:
        instance = cls()
    except TypeError as e:
        raise ValueError(f"Could not instantiate strategy {cls.__name__}: {e}")
    return instance


# ---------------------------------------------------------------------------
# Algo Backtest Engine (strategy-driven)
# ---------------------------------------------------------------------------

class AlgoBacktestEngine:
    """Runs a BaseStrategy instance on historical bars, tracking the TrustLedger pipeline."""

    def __init__(self, initial_balance=10000.0, use_pipeline=True, timeframe: str = "1H"):
        self.initial_balance = initial_balance
        self.use_pipeline = use_pipeline
        self.pipeline = TrustLedgerPipeline(
            use_edl=use_pipeline, use_crc=use_pipeline, use_guardian=use_pipeline,
            timeframe=timeframe,
        )
        # Internal mutable state (used by Portfolio callbacks)
        self._balance: float = initial_balance
        self._open_trades: List[Trade] = []
        self._closed_trades: List[Trade] = []
        self._ticket_counter: int = 1
        self._last_snap: Optional[PipelineSnapshot] = None

    def _pip_value(self, symbol: str) -> float:
        return _pip_value(symbol)

    def _open_trade(self, side: str, volume: float, bar: Bar, bar_idx: int,
                    tp_pips: float = 0.0, sl_pips: float = 0.0):
        snap = self._last_snap if self.use_pipeline else None
        if snap is not None:
            if snap.size_scale <= 0.0:
                return
            volume = max(0.01, round(volume * snap.size_scale, 2))
        pv = _pip_value(bar.symbol)
        tp_price = None
        sl_price = None
        if tp_pips and tp_pips > 0:
            tp_price = bar.close + tp_pips * pv if side == "BUY" else bar.close - tp_pips * pv
        if sl_pips and sl_pips > 0:
            sl_price = bar.close - sl_pips * pv if side == "BUY" else bar.close + sl_pips * pv

        trade = Trade(
            ticket=self._ticket_counter,
            symbol=bar.symbol,
            side=side,
            volume=volume,
            entry_price=bar.close,
            entry_time=bar.timestamp,
            entry_bar_idx=bar_idx,
            tp_price=tp_price,
            sl_price=sl_price,
            regime_at_entry=snap.regime if snap else "",
            uncertainty_at_entry=snap.epistemic_u if snap else 0.0,
            m_t_at_entry=snap.m_t if snap else 0.0,
        )
        self._ticket_counter += 1
        self._open_trades.append(trade)

    def _calc_equity(self, bar: Bar) -> float:
        unrealized = sum(
            _calc_pnl(t.symbol, t.side, t.entry_price, bar.close, t.volume)
            for t in self._open_trades
        )
        return self._balance + unrealized

    def _close_trade(self, ticket: int, bar: Bar, bar_idx: int, reason: str = "MANUAL") -> Optional[Trade]:
        trade = next((t for t in self._open_trades if t.ticket == ticket), None)
        if not trade:
            return None
        pnl = _calc_pnl(trade.symbol, trade.side, trade.entry_price, bar.close, trade.volume)
        trade.exit_price = bar.close
        trade.exit_time = bar.timestamp
        trade.exit_bar_idx = bar_idx
        trade.pnl = pnl
        trade.exit_reason = reason
        self._balance += pnl
        self._open_trades.remove(trade)
        self._closed_trades.append(trade)
        self.pipeline.update_nonconformity(abs(pnl) / self.initial_balance)
        return trade

    def _close_all_trades(self, bar: Bar, bar_idx: int, reason: str = "SIGNAL"):
        for t in list(self._open_trades):
            self._close_trade(t.ticket, bar, bar_idx, reason=reason)

    def _check_tp_sl(self, bar: Bar, bar_idx: int):
        """Check if high/low of bar hit any TP or SL."""
        for t in list(self._open_trades):
            if t.side == "BUY":
                if t.tp_price and bar.high >= t.tp_price:
                    self._close_trade(t.ticket, bar, bar_idx, reason="TP")
                elif t.sl_price and bar.low <= t.sl_price:
                    self._close_trade(t.ticket, bar, bar_idx, reason="SL")
            else:  # SELL
                if t.tp_price and bar.low <= t.tp_price:
                    self._close_trade(t.ticket, bar, bar_idx, reason="TP")
                elif t.sl_price and bar.high >= t.sl_price:
                    self._close_trade(t.ticket, bar, bar_idx, reason="SL")

    def run(self, bars: List[Bar], strategy: Optional[BaseStrategy] = None,
            # Legacy keyword args for compatibility with old callers
            fast_period: int = 10, slow_period: int = 30,
            take_profit_pips: float = 50.0, stop_loss_pips: float = 30.0,
            volume: float = 0.01) -> BacktestResult:

        if strategy is None:
            strategy = SMAStrategy(
                fast_period=fast_period, slow_period=slow_period,
                tp_pips=take_profit_pips, sl_pips=stop_loss_pips, volume=volume,
            )

        if not bars:
            return self._empty_result("unknown", bars)

        symbol = bars[0].symbol
        self._balance = self.initial_balance
        self._open_trades = []
        self._closed_trades = []
        self._ticket_counter = 1
        self._last_snap = None

        equity_curve: List[float] = []
        snapshots: List[Dict] = []

        strategy.on_start()

        for i, bar in enumerate(bars):
            # 1. Pipeline evaluation
            if self.use_pipeline:
                snap = self.pipeline.process_bar(bar, "HOLD")
            else:
                snap = PipelineSnapshot(
                    bar_index=i, timestamp=bar.timestamp, symbol=symbol,
                    price=bar.close, signal="HOLD", gate_approved=True,
                )
            self._last_snap = snap if self.use_pipeline else None
            snapshots.append(asdict(snap))

            # 2. Check TP/SL before calling strategy
            self._check_tp_sl(bar, i)

            # 3. Call strategy hook (only if gate approved or pipeline off)
            if not self.use_pipeline or snap.gate_approved:
                portfolio = Portfolio(self, i, bar)
                try:
                    strategy.on_bar(bar, bars[:i+1], portfolio)
                except Exception as e:
                    logger.warning(f"Strategy on_bar raised: {e}")

            # 4. Update equity
            equity_curve.append(self._calc_equity(bar))

        # Close remaining open positions at end
        if bars:
            last = bars[-1]
            for t in list(self._open_trades):
                self._close_trade(t.ticket, last, len(bars) - 1, reason="END")
            equity_curve.append(self._balance)

        strategy.on_stop()

        metrics = compute_metrics(
            self._closed_trades, equity_curve, self.initial_balance, len(bars), bars
        )
        return BacktestResult(
            mode="algo", symbol=symbol, start_time=bars[0].timestamp,
            end_time=bars[-1].timestamp, total_bars=len(bars),
            initial_balance=self.initial_balance, final_balance=round(self._balance, 2),
            equity_curve=equity_curve,
            trades=[asdict(t) for t in self._closed_trades],
            pipeline_snapshots=snapshots,
            **metrics,
        )

    def _empty_result(self, symbol, bars):
        return BacktestResult(
            mode="algo", symbol=symbol,
            start_time=bars[0].timestamp if bars else "",
            end_time=bars[-1].timestamp if bars else "",
            total_bars=len(bars), initial_balance=self.initial_balance,
            final_balance=self.initial_balance, total_pnl=0,
            total_trades=0, winning_trades=0, losing_trades=0,
            win_rate=0, profit_factor=0, sharpe_ratio=0,
            max_drawdown_pct=0, max_drawdown_bars=0,
            avg_trade_pnl=0, avg_winner=0, avg_loser=0,
            expectancy=0, recovery_bars=0,
        )


# ---------------------------------------------------------------------------
# Manual Backtest Engine (Paper Trading on Historical Data)
# ---------------------------------------------------------------------------

class ManualBacktestEngine:
    def __init__(self, initial_balance=10000.0, volume=0.01, pipeline_enabled=True,
                 timeframe: str = "1H"):
        self.initial_balance = initial_balance
        self.volume = volume
        self.balance = initial_balance
        self.trades: List[Trade] = []
        self.open_trades: List[Trade] = []
        self.equity_curve: List[float] = []
        self._balance_at_bar: List[float] = []   # snapshot of balance after each bar, for rewind
        self.snapshots: List[Dict] = []
        self.bars: List[Bar] = []
        self.current_bar_idx: int = -1
        self.ticket_counter = 1
        self.pipeline_enabled = pipeline_enabled
        self.pipeline = TrustLedgerPipeline(timeframe=timeframe)

    def load_bars(self, bars: List[Bar]) -> int:
        self.bars = bars
        self.current_bar_idx = -1
        self.balance = self.initial_balance
        self.trades = []
        self.open_trades = []
        self.equity_curve = []
        self._balance_at_bar = []
        self.snapshots = []
        self.ticket_counter = 1
        return len(bars)

    def set_pipeline_enabled(self, enabled: bool) -> None:
        self.pipeline_enabled = bool(enabled)

    def get_revealed_bars(self) -> List[Dict]:
        """Bars revealed up to (and including) the current replay index."""
        revealed = self.bars[: self.current_bar_idx + 1] if self.current_bar_idx >= 0 else []
        return [asdict(b) for b in revealed]

    def advance_bar(self) -> Optional[Dict]:
        if self.current_bar_idx >= len(self.bars) - 1:
            return None
        self.current_bar_idx += 1
        bar = self.bars[self.current_bar_idx]

        # Check TP/SL auto-close
        self._check_tp_sl(bar)

        if self.pipeline_enabled:
            snap = self.pipeline.process_bar(bar, "HOLD")
        else:
            snap = PipelineSnapshot(
                bar_index=self.current_bar_idx, timestamp=bar.timestamp,
                symbol=bar.symbol, price=bar.close, signal="HOLD",
                gate_approved=True, gate_reason="approved",
            )
        d = asdict(snap)
        self.snapshots.append(d)
        self._update_equity(bar)
        self._balance_at_bar.append(self.balance)   # snapshot closed-trade balance
        return d

    def _check_tp_sl(self, bar: Bar):
        """Auto-close positions that hit TP or SL on this bar."""
        for t in list(self.open_trades):
            if t.side == "BUY":
                if t.tp_price and bar.high >= t.tp_price:
                    self._auto_close(t, t.tp_price, bar, "TP")
                elif t.sl_price and bar.low <= t.sl_price:
                    self._auto_close(t, t.sl_price, bar, "SL")
            else:
                if t.tp_price and bar.low <= t.tp_price:
                    self._auto_close(t, t.tp_price, bar, "TP")
                elif t.sl_price and bar.high >= t.sl_price:
                    self._auto_close(t, t.sl_price, bar, "SL")

    def _auto_close(self, trade: Trade, exit_price: float, bar: Bar, reason: str):
        pnl = _calc_pnl(trade.symbol, trade.side, trade.entry_price, exit_price, trade.volume)
        trade.exit_price = exit_price
        trade.exit_time = bar.timestamp
        trade.exit_bar_idx = self.current_bar_idx
        trade.pnl = pnl
        trade.exit_reason = reason
        self.balance += pnl
        self.open_trades.remove(trade)
        self.trades.append(trade)
        self.pipeline.update_nonconformity(abs(pnl) / self.initial_balance)

    def seek(self, index: int) -> Optional[Dict]:
        """
        Jump to an absolute bar index.
        Forward seeks advance (recomputing the pipeline).
        Backward seeks restore balance from snapshot and close ghost trades.
        Returns last snapshot.
        """
        target = max(-1, min(int(index), len(self.bars) - 1))
        if target > self.current_bar_idx:
            last_snap = None
            for _ in range(target - self.current_bar_idx):
                s = self.advance_bar()
                if s is None:
                    break
                last_snap = s
            return last_snap
        if target < self.current_bar_idx:
            # Remove trades entered after target
            self.open_trades = [t for t in self.open_trades if t.entry_bar_idx <= target]
            self.trades = [t for t in self.trades if (t.exit_bar_idx or 0) <= target]
            # Restore balance from snapshot
            if target >= 0 and target < len(self._balance_at_bar):
                self.balance = self._balance_at_bar[target]
            else:
                self.balance = self.initial_balance
            self.current_bar_idx = target
            self.snapshots = self.snapshots[: self.current_bar_idx + 1]
            self.equity_curve = self.equity_curve[: self.current_bar_idx + 1]
            self._balance_at_bar = self._balance_at_bar[: self.current_bar_idx + 1]
        return None

    def find_bar_index(self, ts: str) -> int:
        """Find the nearest bar index for a 'YYYY-MM-DD HH:MM:SS' timestamp."""
        needle = str(ts)[:16]
        for i, b in enumerate(self.bars):
            if b.timestamp[:16] >= needle:
                return i
        return len(self.bars) - 1

    def place_order(self, side: str, volume: float = None,
                    tp_pips: float = 0.0, sl_pips: float = 0.0) -> Dict:
        if self.current_bar_idx < 0:
            return {"status": "error", "message": "No bar loaded."}
        bar = self.bars[self.current_bar_idx]
        vol = volume or self.volume
        snap = self.snapshots[-1] if self.snapshots else {}
        if self.pipeline_enabled and not snap.get("gate_approved", True):
            return {"status": "rejected", "message": f"Gate blocked: {snap.get('gate_reason', '')}"}
        size_scale = float(snap.get("size_scale", 1.0)) if self.pipeline_enabled else 1.0
        if self.pipeline_enabled and size_scale <= 0.0:
            return {"status": "rejected", "message": "Gate blocked: zero size scale.", "size_scale": size_scale}
        if size_scale != 1.0:
            vol = max(0.01, round(vol * size_scale, 2))

        pv = _pip_value(bar.symbol)
        tp_price = None
        sl_price = None
        if tp_pips and tp_pips > 0:
            tp_price = bar.close + tp_pips * pv if side.upper() == "BUY" else bar.close - tp_pips * pv
        if sl_pips and sl_pips > 0:
            sl_price = bar.close - sl_pips * pv if side.upper() == "BUY" else bar.close + sl_pips * pv

        trade = Trade(
            ticket=self.ticket_counter,
            symbol=bar.symbol,
            side=side.upper(),
            volume=vol,
            entry_price=bar.close,
            entry_time=bar.timestamp,
            entry_bar_idx=self.current_bar_idx,
            tp_price=tp_price,
            sl_price=sl_price,
            regime_at_entry=snap.get("regime", ""),
            uncertainty_at_entry=snap.get("epistemic_u", 0),
            m_t_at_entry=snap.get("m_t", 0),
        )
        self.ticket_counter += 1
        self.open_trades.append(trade)
        return {
            "status": "success",
            "ticket": trade.ticket,
            "side": trade.side,
            "entry_price": trade.entry_price,
            "entry_time": trade.entry_time,
            "tp_price": tp_price,
            "sl_price": sl_price,
            "volume": vol,
            "size_scale": size_scale,
        }

    def update_tp_sl(self, ticket: int, tp_price: Optional[float], sl_price: Optional[float]) -> Dict:
        """Update TP/SL prices on an open trade (for draggable line support)."""
        trade = next((t for t in self.open_trades if t.ticket == ticket), None)
        if not trade:
            return {"status": "error", "message": f"Ticket {ticket} not found."}
        if tp_price is not None:
            trade.tp_price = tp_price
        if sl_price is not None:
            trade.sl_price = sl_price
        return {"status": "success", "ticket": ticket, "tp_price": trade.tp_price, "sl_price": trade.sl_price}

    def close_position(self, ticket: int) -> Dict:
        if self.current_bar_idx < 0:
            return {"status": "error", "message": "No current bar."}
        bar = self.bars[self.current_bar_idx]
        trade = next((t for t in self.open_trades if t.ticket == ticket), None)
        if not trade:
            return {"status": "error", "message": f"Ticket {ticket} not found."}
        pnl = _calc_pnl(trade.symbol, trade.side, trade.entry_price, bar.close, trade.volume)
        trade.exit_price = bar.close
        trade.exit_time = bar.timestamp
        trade.exit_bar_idx = self.current_bar_idx
        trade.pnl = pnl
        trade.exit_reason = "MANUAL"
        self.balance += pnl
        self.open_trades.remove(trade)
        self.trades.append(trade)
        self.pipeline.update_nonconformity(abs(pnl) / self.initial_balance)
        return {"status": "success", "ticket": ticket, "pnl": round(pnl, 6),
                "exit_price": bar.close, "balance": round(self.balance, 2)}

    def close_all(self) -> List[Dict]:
        results = []
        for t in list(self.open_trades):
            results.append(self.close_position(t.ticket))
        return results

    def get_state(self) -> Dict:
        bar = self.bars[self.current_bar_idx] if self.current_bar_idx >= 0 else None
        snap = self.snapshots[-1] if self.snapshots else {}
        unrealized = 0.0
        if bar:
            for t in self.open_trades:
                unrealized += _calc_pnl(t.symbol, t.side, t.entry_price, bar.close, t.volume)
        return {
            "bar_index": self.current_bar_idx,
            "total_bars": len(self.bars),
            "balance": round(self.balance, 2),
            "equity": round(self.balance + unrealized, 2),
            "unrealized_pnl": round(unrealized, 6),
            "open_positions": len(self.open_trades),
            "closed_trades": len(self.trades),
            "current_price": bar.close if bar else None,
            "current_timestamp": bar.timestamp if bar else None,
            "regime": snap.get("regime", ""),
            "epistemic_u": snap.get("epistemic_u", 0),
            "m_t": snap.get("m_t", 0),
            "gate_approved": snap.get("gate_approved", True),
            "open_trades": [asdict(t) for t in self.open_trades],
        }

    def get_metrics(self) -> Dict:
        return compute_metrics(self.trades, self.equity_curve, self.initial_balance, len(self.bars))

    def _update_equity(self, bar: Bar):
        unrealized = sum(
            _calc_pnl(t.symbol, t.side, t.entry_price, bar.close, t.volume)
            for t in self.open_trades
        )
        self.equity_curve.append(self.balance + unrealized)


# ---------------------------------------------------------------------------
# Comparison Engine — TrustLedger vs Standard + Buy & Hold Benchmark
# ---------------------------------------------------------------------------

def compute_buy_hold_equity(bars: List[Bar], initial_balance: float = 10000.0) -> List[float]:
    """Simulate buying 1 lot at first bar and holding to the end (long only)."""
    if not bars:
        return [initial_balance]
    entry = bars[0].close
    symbol = bars[0].symbol
    cs = _contract_size(symbol)
    # Use 0.01 lots to keep it comparable
    volume = 0.01
    return [
        initial_balance + _calc_pnl(symbol, "BUY", entry, b.close, volume)
        for b in bars
    ]


def compare_strategies(bars: List[Bar], initial_balance=10000.0, volume=0.01,
                       timeframe: str = "1H") -> Dict:
    """
    Run pipeline-enabled and pipeline-disabled AlgoBacktestEngine (SMA crossover),
    plus a Buy-and-Hold benchmark, and return a full comparison.
    """
    if not bars:
        return {"error": "No bars provided"}

    algo_tl = AlgoBacktestEngine(initial_balance=initial_balance, use_pipeline=True,
                                 timeframe=timeframe)
    result_tl = algo_tl.run(bars, strategy=SMAStrategy(volume=volume))

    algo_std = AlgoBacktestEngine(initial_balance=initial_balance, use_pipeline=False)
    result_std = algo_std.run(bars, strategy=SMAStrategy(volume=volume))

    bah_equity = compute_buy_hold_equity(bars, initial_balance)
    bah_final = bah_equity[-1] if bah_equity else initial_balance
    bah_pnl = bah_final - initial_balance

    return {
        "trustledger": asdict(result_tl),
        "standard": asdict(result_std),
        "buy_and_hold": {
            "final_balance": round(bah_final, 2),
            "total_pnl": round(bah_pnl, 6),
            "equity_curve": bah_equity,
        },
        "comparison": {
            "sharpe_improvement": round(result_tl.sharpe_ratio - result_std.sharpe_ratio, 4),
            "drawdown_reduction": round(result_std.max_drawdown_pct - result_tl.max_drawdown_pct, 4),
            "pnl_improvement": round(result_tl.total_pnl - result_std.total_pnl, 6),
            "recovery_speedup": round(result_std.recovery_bars - result_tl.recovery_bars, 0),
        },
    }


# ---------------------------------------------------------------------------
# Strategy Registry (for API discovery)
# ---------------------------------------------------------------------------

BUILTIN_STRATEGIES = [
    {
        "name": "SMA Crossover",
        "description": "Buy when fast SMA crosses above slow SMA, sell on cross below.",
        "params_schema": {
            "fast_period": {"type": "int", "default": 10, "min": 2, "max": 200},
            "slow_period": {"type": "int", "default": 30, "min": 5, "max": 500},
            "tp_pips": {"type": "float", "default": 50.0, "min": 0},
            "sl_pips": {"type": "float", "default": 30.0, "min": 0},
            "volume": {"type": "float", "default": 0.01, "min": 0.001},
        },
    },
    {
        "name": "Custom Python",
        "description": "Write your own strategy class inheriting BaseStrategy.",
        "params_schema": {
            "code": {"type": "textarea", "default": (
                "class MyStrategy(BaseStrategy):\n"
                "    def on_start(self):\n"
                "        self.bars_seen = []\n"
                "\n"
                "    def on_bar(self, bar, history, portfolio):\n"
                "        self.bars_seen.append(bar.close)\n"
                "        # Example: buy after 20 bars if no position\n"
                "        if len(self.bars_seen) == 20 and not portfolio.open_trades:\n"
                "            portfolio.buy(lot=0.01, tp_pips=50, sl_pips=30)\n"
                "\n"
                "    def on_stop(self):\n"
                "        pass\n"
            )},
        },
    },
]
