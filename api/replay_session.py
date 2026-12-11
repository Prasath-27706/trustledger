"""
ReplaySession — thin adapter exposing the shared ReplayEngine to the HTTP API
with the same method surface the legacy ManualBacktestEngine endpoints used.

Per BACKTESTING_ENGINE_BUILD_PLAN.md, there is NO second engine here. All
stepping, filling, and state mutation happens inside the shared ReplayEngine.
This adapter only translates request/response shapes (dataclass -> dict) and
keeps a tiny bit of session bookkeeping (session id, pipeline toggle).
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Dict, List, Optional

from state.replay_state import OHLCVBar, ReplayState
from engine.account_config import AccountConfig
from engine.replay_engine import ReplayEngine, Position, PendingOrder
from engine.fill_simulation import Order
from engine.tick_generator import ControlTick, control_ticks
from layer3_regime.classifier import RegimeClassifier
from layer4_calibration.engine import IncrementalCalibration


def _pip_value(symbol: str) -> float:
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if "JPY" in s:
        return 0.01
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                            "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0
    if any(x in s for x in ["XAU", "GOLD", "XAG", "SILVER"]):
        return 0.01
    if any(x in s for x in ["WTI", "OIL", "BRENT"]):
        return 0.01
    return 0.0001


def _sanitize_for_compare(obj):
    """Recursively replace inf/nan with 0 for JSON serialization of reports."""
    import math
    if isinstance(obj, float):
        return 0.0 if (math.isinf(obj) or math.isnan(obj)) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_for_compare(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_compare(v) for v in obj]
    return obj


class ReplaySession:
    """
    Wraps a shared ReplayEngine per replay session. The engine does all the
    real work; these methods keep the legacy HTTP contract intact.
    """

    def __init__(self, bars: List[OHLCVBar], initial_balance: float = 10000.0,
                 volume: float = 0.01, pipeline_enabled: bool = True,
                 fill_mode: str = "intrabar",
                 account_config: Optional[AccountConfig] = None,
                 symbol: Optional[str] = None,
                 timeframe: str = "1m",
                 data_source: str = "local_store",
                 data_start: Optional[str] = None,
                 data_end: Optional[str] = None,
                 store_start: Optional[str] = None,
                 store_end: Optional[str] = None) -> None:
        self.bars = bars
        self.initial_balance = initial_balance
        self.volume = volume
        self.pipeline_enabled = pipeline_enabled
        self.fill_mode = fill_mode
        self.account_config = account_config
        # Session context (used by the API to keep the backtest isolated).
        self.symbol = symbol or (bars[0].symbol if bars else "?")
        self.timeframe = timeframe
        self.data_source = data_source
        self.data_start = data_start or (bars[0].timestamp if bars else None)
        self.data_end = data_end or (bars[-1].timestamp if bars else None)
        # Full store availability range (2003→2025 for the local EURUSD M1
        # store). Used to bound the date picker so jumps work across the whole
        # store, not just the currently-loaded session window.
        self.store_start = store_start
        self.store_end = store_end
        self.snapshots: List[Dict] = []
        self.equity_curve: List[float] = []
        self.current_bar_idx: int = -1
        self.balance: float = initial_balance
        # Tick-stepping cursor (Phase D intrabar playback).
        self._tick_bar_idx: int = -1
        self._tick_cursor: int = -1
        self._current_ticks: List[ControlTick] = []

        state = ReplayState(
            instrument=self.symbol,
            mode="manual_backtest",
        )
        self.engine = ReplayEngine(
            data=bars,
            state=state,
            regime_classifier=RegimeClassifier(),
            calibration_engine=IncrementalCalibration(),
            timeframe=self.timeframe,
            initial_balance=initial_balance,
            volume=volume,
            pipeline_enabled=pipeline_enabled,
            fill_mode=fill_mode,
            account_config=account_config,
        )
        self._load_bars()

    def _load_bars(self) -> int:
        self.current_bar_idx = -1
        self.balance = self.initial_balance
        self.snapshots = []
        self.equity_curve = []
        self._reset_tick_cursor()
        return len(self.bars)

    def _reset_tick_cursor(self) -> None:
        self._tick_bar_idx = -1
        self._tick_cursor = -1
        self._current_ticks = []

    def advance_tick(self) -> Optional[Dict]:
        """Step one intra-bar control tick (O/H/L/C point) forward.

        Ticks are cached per bar; when the current bar's points are exhausted
        this returns None so the caller advances to the next bar.
        """
        if self.current_bar_idx < 0:
            return None
        if self._tick_bar_idx != self.current_bar_idx:
            self._tick_bar_idx = self.current_bar_idx
            self._current_ticks = control_ticks(self.bars[self.current_bar_idx])
            self._tick_cursor = -1
        self._tick_cursor += 1
        if self._tick_cursor >= len(self._current_ticks):
            return None
        t = self._current_ticks[self._tick_cursor]
        bar = self.bars[self.current_bar_idx]
        return {
            "index": self._tick_cursor,
            "total": len(self._current_ticks),
            "label": t.label,
            "price": t.price,
            "timestamp": bar.timestamp,
            "bar_index": self.current_bar_idx,
            "symbol": bar.symbol,
        }

    def set_pipeline_enabled(self, enabled: bool) -> None:
        self.pipeline_enabled = bool(enabled)
        self.engine.pipeline_enabled = self.pipeline_enabled

    def set_scenario(self, scenario: Dict) -> None:
        """Apply a scenario dict to the session's MechanismChain (empty dict =
        reset to nominal)."""
        self.engine.set_scenario(scenario or {})

    def get_scenario(self) -> Optional[Dict]:
        return self.engine.get_scenario()

    def get_mechanism_summary(self) -> Optional[Dict]:
        return self.engine.get_mechanism_summary()

    def get_revealed_bars(self) -> List[Dict]:
        revealed = self.bars[: self.current_bar_idx + 1] if self.current_bar_idx >= 0 else []
        return [asdict(b) for b in revealed]

    def advance_bar(self) -> Optional[Dict]:
        """Advance one bar through the shared engine; returns the snapshot dict."""
        bar = self.engine.step_forward()
        if bar is None:
            # End of data: resolve any still-open protection shadows so the
            # ledger is complete (priced at the final bar's close).
            self.engine.flush_blocked_shadows()
            return None
        self.current_bar_idx = self.engine.state.current_bar_index
        snap = self.engine._last_snapshot or {}
        self.snapshots.append(snap)
        self._reset_tick_cursor()
        return snap

    def seek(self, index: int) -> Optional[Dict]:
        target = max(0, min(int(index), len(self.bars) - 1))
        cur = self.current_bar_idx

        if target > cur:
            # Fast path: with no open position / pending order there is nothing
            # to step through, so a single regime rebuild (jump_to) is exactly
            # equivalent and O(1) compared to stepping every bar.
            if not self.engine.positions and not self.engine.pending_orders:
                self.engine.jump_to(self._ts(self.bars[target].timestamp))
                self.engine.balance = self.initial_balance + sum(
                    t.pnl for t in self.engine.closed_trades
                )
                self.current_bar_idx = target
                self.balance = self.engine.balance
                self.snapshots = self.snapshots[: target + 1]
                self._reset_tick_cursor()
                return self.engine._last_snapshot or {}
            # Forward seek: step bar-by-bar so TP/SL and the incremental
            # pipeline fire exactly as if the user had clicked Step.
            last = None
            for _ in range(target - cur):
                s = self.advance_bar()
                if s is None:
                    break
                last = s
            self.current_bar_idx = self.engine.state.current_bar_index
            self.balance = self.engine.balance
            return last or (self.engine._last_snapshot or {})

        if target < cur:
            # Backward seek: rebuild regimes, then roll the account back —
            # keep only positions entered at/before target and closed trades
            # that finished at/before target; restore the resulting balance.
            self.engine.jump_to(self._ts(self.bars[target].timestamp))
            self.engine.positions = [
                p for p in self.engine.positions if p.entry_bar_idx <= target
            ]
            self.engine.closed_trades = [
                t for t in self.engine.closed_trades
                if (t.exit_bar_idx if t.exit_bar_idx is not None else 0) <= target
            ]
            self.engine.balance = self.initial_balance + sum(
                t.pnl for t in self.engine.closed_trades
            )
            self.engine.equity_curve = self.engine.equity_curve[: target + 1]
            self.engine._trim_blocked_ledger_to(target)
            self.current_bar_idx = target
            self.balance = self.engine.balance
            self.snapshots = self.snapshots[: target + 1]
            self._reset_tick_cursor()
            return self.engine._last_snapshot or {}

        return self.engine._last_snapshot or {}

    def find_bar_index(self, ts: str) -> int:
        return self.engine._binary_search(self._ts(str(ts)))

    def seek_date_info(self, ts: str) -> Dict:
        """Seek to the bar nearest `ts` and report whether the requested date
        actually falls inside the loaded dataset (so the UI can warn instead of
        silently showing an out-of-range bar as a blank screen)."""
        parsed = self._ts(str(ts))
        idx = self.engine._binary_search(parsed)
        bars = self.bars
        if not bars:
            return {"found": False, "index": 0, "requested": str(ts),
                    "earliest": None, "latest": None, "snapshot": None}
        first = self._ts(bars[0].timestamp)
        last = self._ts(bars[-1].timestamp)
        found = first <= parsed <= last
        snap = self.seek(idx)
        return {
            "found": bool(found),
            "index": idx,
            "requested": str(ts),
            "earliest": bars[0].timestamp,
            "latest": bars[-1].timestamp,
            "snapshot": snap,
        }

    @staticmethod
    def _ts(ts: str) -> datetime:
        try:
            return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            return datetime.fromisoformat(str(ts).replace(" ", "T"))

    def place_order(self, side: str, volume: float = None,
                    tp_pips: float = 0.0, sl_pips: float = 0.0) -> Dict:
        if self.current_bar_idx < 0:
            return {"status": "error", "message": "No bar loaded."}
        bar = self.bars[self.current_bar_idx]
        vol = volume or self.volume
        snap = self.snapshots[-1] if self.snapshots else {}

        pv = _pip_value(bar.symbol)
        tp_price = None
        sl_price = None
        if tp_pips and tp_pips > 0:
            tp_price = round(bar.close + tp_pips * pv if side.upper() == "BUY"
                             else bar.close - tp_pips * pv, 6)
        if sl_pips and sl_pips > 0:
            sl_price = round(bar.close - sl_pips * pv if side.upper() == "BUY"
                             else bar.close + sl_pips * pv, 6)

        if self.pipeline_enabled and not snap.get("gate_approved", True):
            shadow = self.engine.register_blocked_order(
                side.upper(), vol, bar.symbol,
                tp_price=tp_price, sl_price=sl_price,
            )
            return {
                "status": "rejected",
                "message": "Gate blocked: high uncertainty / low M_t.",
                "gate_approved": False,
                "regime": snap.get("regime"),
                "epistemic_u": snap.get("epistemic_u"),
                "m_t": snap.get("m_t"),
                "shadow_ticket": shadow["ticket"] if shadow else None,
                "would_fill_at": shadow["entry_price"] if shadow else None,
                "blocked_summary": self.engine._blocked_summary(),
            }

        fill, err = self.engine.place_order(Order(
            side=side.upper(), size=vol, symbol=bar.symbol,
            tp_price=tp_price, sl_price=sl_price,
        ))
        if err == "GATE_BLOCKED":
            shadow = self.engine._last_blocked_shadow
            return {
                "status": "rejected",
                "message": "Gate blocked: high uncertainty / low M_t.",
                "gate_approved": False,
                "regime": snap.get("regime"),
                "epistemic_u": snap.get("epistemic_u"),
                "m_t": snap.get("m_t"),
                "shadow_ticket": shadow["ticket"] if shadow else None,
                "would_fill_at": shadow["entry_price"] if shadow else None,
                "blocked_summary": self.engine._blocked_summary(),
            }
        if err == "NO_NEXT_BAR":
            return {"status": "error", "message": "No next bar to fill on."}
        if err == "INVALID_SIDE":
            return {"status": "error", "message": f"Invalid side: {side}"}
        if fill is None:
            return {"status": "error", "message": err or "Order failed."}

        pos = self.engine.positions[-1]
        if tp_price is not None or sl_price is not None:
            self.engine.update_tp_sl(pos.ticket, tp_price, sl_price)

        return {
            "status": "success",
            "ticket": pos.ticket,
            "side": pos.side,
            "entry_price": fill.price,
            "entry_time": fill.timestamp,
            "tp_price": tp_price,
            "sl_price": sl_price,
            "volume": vol,
        }

    def update_tp_sl(self, ticket: int, tp_price: Optional[float],
                     sl_price: Optional[float]) -> Dict:
        if not self.engine.update_tp_sl(ticket, tp_price, sl_price):
            return {"status": "error", "message": f"Ticket {ticket} not found."}
        pos = next((p for p in self.engine.positions if p.ticket == ticket), None)
        return {"status": "success", "ticket": ticket,
                "tp_price": pos.tp_price if pos else tp_price,
                "sl_price": pos.sl_price if pos else sl_price}

    def close_position(self, ticket: int) -> Dict:
        if self.current_bar_idx < 0:
            return {"status": "error", "message": "No current bar."}
        trade = self.engine.close_position(ticket)
        if trade is None:
            return {"status": "error", "message": f"Ticket {ticket} not found."}
        return {"status": "success", "ticket": ticket, "pnl": round(trade.pnl, 6),
                "exit_price": trade.exit_price,
                "balance": round(self.engine.balance, 2)}

    def close_all(self) -> List[Dict]:
        results = []
        for pos in list(self.engine.positions):
            results.append(self.close_position(pos.ticket))
        return results

    def get_state(self) -> Dict:
        return self.engine.get_state()

    def get_metrics(self) -> Dict:
        return self.engine.get_metrics()

    def set_timeframe(self, new_tf: str, new_bars: List[OHLCVBar],
                      new_data_start: Optional[str] = None,
                      new_data_end: Optional[str] = None,
                      new_data_source: Optional[str] = None) -> Dict:
        """Rebind the session to *new_bars* at a different timeframe.

        Preserves the current simulation time (nearest bar <= current bar),
        the account balance, and open positions (entry indices remapped to
        the new data).  Keeps the session in MANUAL_BACKTEST mode.  This is
        the single code path the frontend uses when the user switches the
        timeframe inside an active backtest — it never exits the session.
        """
        # Remember the current simulated time (if any).
        cur_ts = None
        if 0 <= self.current_bar_idx < len(self.bars):
            cur_ts = self.bars[self.current_bar_idx].timestamp

        old_balance = self.balance
        old_positions = list(self.engine.positions)
        old_pending = list(self.engine.pending_orders)
        old_trades = list(self.engine.closed_trades)

        self.bars = new_bars
        self.timeframe = new_tf
        if new_data_start is not None:
            self.data_start = new_data_start
        if new_data_end is not None:
            self.data_end = new_data_end
        if new_data_source is not None:
            self.data_source = new_data_source
        # Rebuild the shared engine over the new data (fresh pipeline state).
        self.engine = ReplayEngine(
            data=self.bars,
            state=ReplayState(instrument=self.symbol, mode="manual_backtest"),
            regime_classifier=RegimeClassifier(),
            calibration_engine=IncrementalCalibration(),
            timeframe=self.timeframe,
            initial_balance=self.initial_balance,
            volume=self.volume,
            pipeline_enabled=self.pipeline_enabled,
            fill_mode=self.fill_mode,
            account_config=self.account_config,
        )
        self._load_bars()

        # Restore balance and open state.
        self.balance = old_balance
        self.engine.balance = old_balance
        for p in old_positions:
            entry_idx = self.find_bar_index(p.entry_time) if p.entry_time else -1
            self.engine.positions.append(Position(
                ticket=p.ticket, side=p.side, size=p.size,
                entry_price=p.entry_price, entry_time=p.entry_time,
                entry_bar_idx=entry_idx, symbol=p.symbol,
                tp_price=p.tp_price, sl_price=p.sl_price,
            ))
        for o in old_pending:
            idx = self.find_bar_index(o.placed_time) if o.placed_time else -1
            self.engine.pending_orders.append(PendingOrder(
                ticket=o.ticket, kind=o.kind, size=o.size, level=o.level,
                symbol=o.symbol, placed_time=o.placed_time,
                placed_bar_idx=idx, sl_price=o.sl_price, tp_price=o.tp_price,
            ))
        self.engine.closed_trades = old_trades
        self.engine._ticket_counter = max(
            self.engine._ticket_counter,
            max([t.ticket for t in old_trades], default=0) + 1,
        )
        for t in old_trades:
            self.engine._ticket_counter = max(self.engine._ticket_counter, t.ticket + 1)

        # Re-seat the simulation clock on the current time so the user stays
        # at the same historical instant after the timeframe change.
        if cur_ts is not None and self.bars:
            try:
                target_idx = self.engine._binary_search(self._ts(cur_ts))
                target_idx = max(0, min(target_idx, len(self.bars) - 1))
                self.seek(target_idx)
            except Exception:
                pass

        return self.get_session_info()

    def compare_pipeline(self, tp_pips: float = 50.0, sl_pips: float = 30.0) -> Dict:
        """Run the SAME loaded bars through two twin engines — gate ON and gate
        OFF — and return both equity curves + metrics so the replay panel can
        overlay "pipeline ON vs OFF" on identical history.

        Uses the SMA crossover reference strategy (same as the algo compare)
        so the only difference between the two runs is the gate. The ON run's
        protection ledger (blocked orders + avoided losses) is attached too.
        """
        from dataclasses import asdict
        from engine.algo_backtest_runner import AlgoBacktestRunner, SMAStrategy
        from state.replay_state import ReplayState
        from engine.account_config import AccountConfig

        bars = self.bars
        if not bars:
            return {"status": "error", "message": "No bars loaded."}

        start = self._ts(bars[0].timestamp)
        end = self._ts(bars[-1].timestamp)
        acct = self.account_config or AccountConfig(symbol=self.symbol)

        def _run(use_pipeline: bool) -> Dict:
            strategy = SMAStrategy(
                fast_period=10, slow_period=30, volume=self.volume,
                tp_pips=tp_pips, sl_pips=sl_pips,
            )
            runner = AlgoBacktestRunner(
                data=bars, strategy=strategy,
                initial_balance=self.initial_balance,
                use_pipeline=use_pipeline,
                fill_mode=self.fill_mode,
                account_config=acct,
            )
            report = runner.run(start, end)
            res = _sanitize_for_compare(asdict(report))
            if use_pipeline and getattr(runner, "_last_engine", None) is not None:
                res["blocked_summary"] = runner._last_engine._blocked_summary()
                res["blocked_ledger"] = runner._last_engine.blocked_ledger[-200:]
            return res

        on = _run(True)
        off = _run(False)
        on_eq = on.get("equity_curve") or []
        off_eq = off.get("equity_curve") or []

        on_pnl = on.get("total_pnl", 0.0) or 0.0
        off_pnl = off.get("total_pnl", 0.0) or 0.0
        on_dd = on.get("max_drawdown_pct", 0.0) or 0.0
        off_dd = off.get("max_drawdown_pct", 0.0) or 0.0
        on_sharpe = on.get("sharpe_ratio", 0.0) or 0.0
        off_sharpe = off.get("sharpe_ratio", 0.0) or 0.0

        blocked = self.engine._blocked_summary()
        return {
            "status": "success",
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "total_bars": len(bars),
            "on": on,
            "off": off,
            "comparison": {
                "pnl_improvement": round(on_pnl - off_pnl, 6),
                "drawdown_reduction": round(off_dd - on_dd, 6),
                "sharpe_improvement": round(on_sharpe - off_sharpe, 6),
                "on_pnl": round(on_pnl, 6),
                "off_pnl": round(off_pnl, 6),
            },
            "blocked_summary": blocked,
        }

    def get_session_info(self) -> Dict:
        """Backtest session context — the single place mode/instrument/tf live."""
        return {
            "mode": "manual_backtest",
            "session_id": getattr(self, "_session_id", None),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "data_source": self.data_source,
            "data_start": self.data_start,
            "data_end": self.data_end,
            "total_bars": len(self.bars),
            "current_bar_index": self.current_bar_idx,
            "current_timestamp": self.bars[self.current_bar_idx].timestamp
            if 0 <= self.current_bar_idx < len(self.bars) else None,
        }
