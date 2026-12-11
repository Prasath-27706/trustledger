"""
Step 4 — ReplayEngine: the ONE stepping/fill engine shared by manual replay AND
algo backtesting (BACKTESTING_ENGINE_BUILD_PLAN.md).

Rules enforced here (single enforcement point, nowhere else):
  - step_forward() is the only bar-advance path. It uses incremental
    classifier/calibration updates — never recomputation from bar 0.
  - jump_to() is the only full-rebuild path, and it must fully complete the
    rebuild BEFORE calling state.update() so the state never broadcasts a
    half-updated view.
  - Market orders (place_order()) fill via simulate_fill() against the NEXT
    bar's open. Conditional orders (SL/TP, pending) resolve through
    fill_simulation.resolve_* — in "intrabar" mode at the triggering level
    within the revealed bar, in "next_open" mode at the NEXT bar's open.
  - No placeholder values: regime/uncertainty/m_t are None until computed, and
    the UI must render those as "--".
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from state.replay_state import OHLCVBar, ReplayState
from engine.account_config import AccountConfig, point_value
from engine.fill_simulation import (
    Fill,
    FillMode,
    Order,
    PendingKind,
    resolve_pending_trigger,
    resolve_position_exit,
    simulate_fill,
)


class Position:
    """An open position managed by the ReplayEngine."""
    __slots__ = (
        "ticket", "side", "size", "entry_price", "entry_time",
        "entry_bar_idx", "tp_price", "sl_price", "symbol",
        # Mechanism snapshot captured on the DECISION bar (the bar whose
        # size_scale was applied), never the bar the exchange happened on.
        "regime_at_entry", "uncertainty_at_entry", "m_t_at_entry",
        "meta_features_at_entry", "risk_ucb_at_entry",
    )

    def __init__(self, ticket: int, side: str, size: float, entry_price: float,
                 entry_time: str, entry_bar_idx: int, symbol: str,
                 tp_price: Optional[float] = None, sl_price: Optional[float] = None,
                 regime_at_entry: Optional[str] = None,
                 uncertainty_at_entry: Optional[float] = None,
                 m_t_at_entry: Optional[float] = None,
                 meta_features_at_entry: Optional[List[float]] = None,
                 risk_ucb_at_entry: Optional[float] = None):
        self.ticket = ticket
        self.side = side
        self.size = size
        self.entry_price = entry_price
        self.entry_time = entry_time
        self.entry_bar_idx = entry_bar_idx
        self.tp_price = tp_price
        self.sl_price = sl_price
        self.symbol = symbol
        self.regime_at_entry = regime_at_entry
        self.uncertainty_at_entry = uncertainty_at_entry
        self.m_t_at_entry = m_t_at_entry
        self.meta_features_at_entry = list(meta_features_at_entry) if meta_features_at_entry is not None else None
        self.risk_ucb_at_entry = risk_ucb_at_entry

    def as_dict(self) -> Dict:
        return {
            "ticket": self.ticket, "side": self.side, "size": self.size,
            "volume": self.size, "entry_price": self.entry_price,
            "entry_time": self.entry_time,
            "entry_bar_idx": self.entry_bar_idx, "tp_price": self.tp_price,
            "sl_price": self.sl_price, "symbol": self.symbol,
            "regime_at_entry": self.regime_at_entry,
            "uncertainty_at_entry": self.uncertainty_at_entry,
            "m_t_at_entry": self.m_t_at_entry,
            "risk_ucb_at_entry": self.risk_ucb_at_entry,
        }


class ClosedTrade:
    """A realized trade."""
    __slots__ = (
        "ticket", "side", "size", "symbol", "entry_price", "entry_time",
        "entry_bar_idx", "exit_price", "exit_time", "exit_bar_idx", "pnl",
        "exit_reason", "regime_at_entry", "uncertainty_at_entry", "m_t_at_entry",
        "meta_features_at_entry", "risk_ucb_at_entry",
    )

    def __init__(self, ticket, side, size, symbol, entry_price, entry_time,
                 entry_bar_idx, exit_price, exit_time, exit_bar_idx, pnl,
                 exit_reason, regime_at_entry=None, uncertainty_at_entry=None,
                 m_t_at_entry=None, meta_features_at_entry=None,
                 risk_ucb_at_entry=None):
        self.ticket = ticket
        self.side = side
        self.size = size
        self.symbol = symbol
        self.entry_price = entry_price
        self.entry_time = entry_time
        self.entry_bar_idx = entry_bar_idx
        self.exit_price = exit_price
        self.exit_time = exit_time
        self.exit_bar_idx = exit_bar_idx
        self.pnl = pnl
        self.exit_reason = exit_reason
        self.regime_at_entry = regime_at_entry
        self.uncertainty_at_entry = uncertainty_at_entry
        self.m_t_at_entry = m_t_at_entry
        self.meta_features_at_entry = list(meta_features_at_entry) if meta_features_at_entry is not None else None
        self.risk_ucb_at_entry = risk_ucb_at_entry

    def as_dict(self) -> Dict:
        return {
            "ticket": self.ticket, "side": self.side, "size": self.size,
            "symbol": self.symbol, "entry_price": self.entry_price,
            "entry_time": self.entry_time, "entry_bar_idx": self.entry_bar_idx,
            "exit_price": self.exit_price, "exit_time": self.exit_time,
            "exit_bar_idx": self.exit_bar_idx, "pnl": self.pnl,
            "exit_reason": self.exit_reason, "regime_at_entry": self.regime_at_entry,
            "uncertainty_at_entry": self.uncertainty_at_entry,
            "m_t_at_entry": self.m_t_at_entry,
            "risk_ucb_at_entry": self.risk_ucb_at_entry,
        }


class PendingOrder:
    """A pending limit/stop order that opens a position when price reaches it."""
    __slots__ = ("ticket", "kind", "size", "level", "sl_price", "tp_price",
                 "symbol", "placed_bar_idx", "placed_time",
                 "regime_at_entry", "uncertainty_at_entry", "m_t_at_entry",
                 "meta_features_at_entry", "risk_ucb_at_entry")

    def __init__(self, ticket: int, kind: PendingKind, size: float, level: float,
                 symbol: str, placed_time: str, placed_bar_idx: int,
                 sl_price: Optional[float] = None,
                 tp_price: Optional[float] = None,
                 regime_at_entry: Optional[str] = None,
                 uncertainty_at_entry: Optional[float] = None,
                 m_t_at_entry: Optional[float] = None,
                 meta_features_at_entry: Optional[List[float]] = None,
                 risk_ucb_at_entry: Optional[float] = None):
        self.ticket = ticket
        self.kind = kind
        self.size = size
        self.level = level
        self.symbol = symbol
        self.placed_time = placed_time
        self.placed_bar_idx = placed_bar_idx
        self.sl_price = sl_price
        self.tp_price = tp_price
        # The decision bar's snapshot travel with the order: a pending order
        # may fill many bars after placement, and the fill bar's uncertainty is
        # not the label its size was chosen from.
        self.regime_at_entry = regime_at_entry
        self.uncertainty_at_entry = uncertainty_at_entry
        self.m_t_at_entry = m_t_at_entry
        self.meta_features_at_entry = list(meta_features_at_entry) if meta_features_at_entry is not None else None
        self.risk_ucb_at_entry = risk_ucb_at_entry

    @property
    def side(self) -> str:
        return "BUY" if self.kind.startswith("BUY") else "SELL"

    def as_dict(self) -> Dict:
        return {
            "ticket": self.ticket, "kind": self.kind, "side": self.side,
            "size": self.size, "level": self.level, "symbol": self.symbol,
            "placed_time": self.placed_time, "placed_bar_idx": self.placed_bar_idx,
            "sl_price": self.sl_price, "tp_price": self.tp_price,
            "regime_at_entry": self.regime_at_entry,
            "uncertainty_at_entry": self.uncertainty_at_entry,
            "m_t_at_entry": self.m_t_at_entry,
            "risk_ucb_at_entry": self.risk_ucb_at_entry,
        }

    def brief_side(self) -> str:
        return self.kind


def _contract_size(symbol: str) -> float:
    """Contract size (units per lot)."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if any(x in s for x in ["XAU", "GOLD"]):
        return 100.0
    if any(x in s for x in ["XAG", "SILVER"]):
        return 5000.0
    if any(x in s for x in ["WTI", "OIL", "BRENT"]):
        return 1000.0
    return 100000.0


def _unit_size(symbol: str) -> float:
    """Per-lot units used for P&L: indices/trading-cfd scale to 1.0, others
    use the real contract size. Kept in lock-step with _calc_pnl so that swap
    and P&L share the same basis."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                            "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0
    return _contract_size(symbol)


def _calc_pnl(symbol: str, side: str, entry_price: float, exit_price: float,
              size: float) -> float:
    """P&L in account currency (USD), corrected for instrument type."""
    cs = _unit_size(symbol)
    price_diff = exit_price - entry_price
    if side == "SELL":
        price_diff = -price_diff
    return price_diff * cs * size


class ReplayEngine:
    """
    Shared bar-replay engine. Both the manual UI and the AlgoBacktestRunner
    drive THIS class — there is no second iteration loop anywhere.

    When pipeline_enabled=True and trained EDL weights are available,
    the engine uses the Dirichlet Evidential Deep Learning network
    (Layer 3) for regime classification and epistemic uncertainty (u).
    The Guardian Hull (Layer 2) computes M_t from u, feed health, and
    calibration drift. The Safety Gate (Layer 0) blocks orders when
    M_t < threshold.
    """

    def __init__(
        self,
        data: List[OHLCVBar],
        state: ReplayState,
        regime_classifier,
        calibration_engine,
        initial_balance: float = 10000.0,
        volume: float = 0.01,
        slippage_model: Optional[Callable] = None,
        pipeline_enabled: bool = True,
        fill_mode: FillMode = "intrabar",
        account_config: Optional[AccountConfig] = None,
        timeframe: str = "1m",
    ) -> None:
        self.data = data
        self.state = state
        self.regime_classifier = regime_classifier
        self.calibration_engine = calibration_engine
        self.initial_balance = initial_balance
        self.default_volume = volume
        self.slippage_model = slippage_model
        self.pipeline_enabled = pipeline_enabled
        self.fill_mode = fill_mode
        # Trading conditions: zero-cost default unless supplied.
        symbol = data[0].symbol if data else "EURUSD.m"
        self.account = account_config or AccountConfig(symbol=symbol)

        # Layer 3 — binary volatility-expansion head (K=2) for the heuristic
        # fallback path; None => sensor-only fallback. The archived 3-class net
        # is deliberately never loaded on execution paths.
        self.timeframe = timeframe
        self._edl_nn = None
        if pipeline_enabled:
            from layer3_regime.binary_edl import BinaryExpansionHead
            self._edl_nn = BinaryExpansionHead.resolve(symbol, timeframe)

        # Full patent-chain mechanism evaluator (binary head + rule regime ->
        # R-EECR -> P-CRC -> Guardian). When pipeline_enabled, this REPLACES
        # the heuristic uncertainty/M_t path with the real chain; gate_approved,
        # m_t and the extended snapshot all come from MechanismChain.evaluate().
        self.mechanism_chain = None
        if pipeline_enabled:
            try:
                from engine.mechanism_pipeline import MechanismChain
                self.mechanism_chain = MechanismChain(symbol=symbol, timeframe=timeframe)
            except Exception:
                self.mechanism_chain = None

        self.balance: float = initial_balance
        self.positions: List[Position] = []
        self.pending_orders: List[PendingOrder] = []
        self.closed_trades: List[ClosedTrade] = []
        self.equity_curve: List[float] = []
        self._ticket_counter: int = 1
        self._last_snapshot: Optional[Dict] = None
        # Pipeline protection ledger: orders the gate refused, replayed as
        # counterfactual "shadow" positions so the demo shows what WOULD have
        # happened (avoided losses / foregone gains) on the same bars.
        self.blocked_ledger: List[Dict] = []
        self._shadow_positions: List[Dict] = []
        self._last_blocked_shadow: Optional[Dict] = None
        self._shadow_counter: int = 0
        # next_open fill mode: (ticket, reason) queued to fill at the next open.
        self._deferred_exits: Dict[int, str] = {}
        self._last_bar_date: Optional[str] = None
        self.total_commission: float = 0.0
        self.total_swap: float = 0.0
        # Profit chart (Forex Tester style): per-bar equity OHLC, balance,
        # margin, and drawdown. Feeds the dashboard profit-chart panel.
        self.profit_chart: List[Dict] = []
        self._equity_peak: float = initial_balance

    # ------------------------------------------------------------------
    # Cursor
    # ------------------------------------------------------------------
    def peek_next_bar(self) -> Optional[OHLCVBar]:
        idx = self.state.current_bar_index + 1
        return self.data[idx] if 0 <= idx < len(self.data) else None

    # ------------------------------------------------------------------
    # Stepping (single bar-advance path)
    # ------------------------------------------------------------------
    def step_forward(self) -> Optional[OHLCVBar]:
        idx = self.state.current_bar_index + 1
        if idx >= len(self.data):
            self.state.update(is_playing=False)
            return None
        bar = self.data[idx]

        # Rollover: charge overnight swap at each calendar-day boundary.
        self._apply_swap_if_rollover(bar)

        # next_open mode: satisfy deferred exits (SL/TP/pending triggered on the
        # previous bar) at THIS bar's open — strictly no same-bar fill.
        if self.fill_mode == "next_open":
            self._resolve_deferred_at_open(bar, idx)

        # Incremental — do NOT recompute from bar 0.
        # Full patent chain (EDL -> R-EECR -> P-CRC -> Guardian) when active;
        # otherwise the legacy heuristic EDL/regime path below.
        regime = self.regime_classifier.update_incremental(bar)
        uncertainty = None
        m_t = None
        gate_approved = True
        mechanism = None
        if self.pipeline_enabled and self.mechanism_chain is not None:
            from layer3_regime.classifier import Regime
            mechanism = self.mechanism_chain.evaluate(bar, spread=self.account.spread)
            regime = Regime(mechanism["regime"])
            uncertainty = mechanism["epistemic_u"]
            m_t = mechanism["m_t"]
            gate_approved = mechanism["gate_approved"]
        else:
            # Sensor-only fallback: regime already came from the rule classifier
            # above; u comes from the binary head when one exists for this
            # symbol/timeframe, else from the calibration-engine estimate.
            if self._edl_nn is not None:
                try:
                    from layer3_regime.binary_edl import extract_features_for_head
                    seg = self.data[max(0, idx - 299): idx + 1]
                    feat = extract_features_for_head(self._edl_nn, seg)
                    if feat is not None:
                        uncertainty = self._edl_nn.predict(feat).u
                except Exception:
                    uncertainty = None
            if uncertainty is None:
                uncertainty = self.calibration_engine.update_incremental(bar, regime)
                m_t = getattr(self.calibration_engine, "current_m_t", lambda: None)()
            else:
                # Layer 2 — Guardian Hull: compute M_t from EDL's u + regime
                m_t = self.calibration_engine._m_t_from_u(regime, uncertainty)
            gate_approved = self._gate_from(uncertainty, m_t)

        # Auto-exit TP/SL + trigger pending orders on the newly revealed bar
        # (the bar is fully known, so this is not look-ahead). The pending FILL
        # check must see THIS bar's gate verdict (local `gate_approved`) — the
        # state copy is only written further below.
        self._check_tp_sl(bar, idx)
        self._check_pending(bar, idx, gate_approved=gate_approved)
        self._check_shadow_positions(bar, idx)

        self._last_snapshot = {
            "bar_index": idx, "timestamp": bar.timestamp, "price": bar.close,
            "regime": regime.value if hasattr(regime, "value") else str(regime),
            "epistemic_u": uncertainty,
            "m_t": m_t,
            "gate_approved": gate_approved,
        }
        if mechanism:
            for _k, _v in mechanism.items():
                if _k not in self._last_snapshot:
                    self._last_snapshot[_k] = _v

        self.state.update(
            current_bar_index=idx,
            current_bar=bar,
            regime=self._last_snapshot["regime"],
            uncertainty=uncertainty,
            m_t=m_t,
            gate_approved=gate_approved,
        )
        self.equity_curve.append(self._equity(bar.close))
        self._record_profit_chart(bar)
        return bar

    def _gate_from(self, uncertainty: Optional[float], m_t: Optional[float]) -> bool:
        """
        Gate decision. High epistemic uncertainty OR low self-awareness M_t
        blocks trading. (High M_t = trustworthy; low M_t = blocked.)
        """
        u = uncertainty if uncertainty is not None else 0.0
        m = m_t if m_t is not None else 1.0
        return not (u > 0.7 or m < 0.6)

    # ------------------------------------------------------------------
    # Scenario injection (feeds the MechanismChain)
    # ------------------------------------------------------------------
    def set_scenario(self, scenario: Dict) -> None:
        """Apply a scenario dict to the active MechanismChain. An empty dict
        resets the chain to nominal conditions."""
        if self.mechanism_chain is None:
            return
        self.mechanism_chain.reset_scenario()
        if scenario:
            self.mechanism_chain.set_scenario(**scenario)

    def get_scenario(self) -> Optional[Dict]:
        if self.mechanism_chain is not None:
            return self.mechanism_chain.scenario.active()
        return None

    def get_mechanism_summary(self) -> Optional[Dict]:
        if self.mechanism_chain is not None:
            return self.mechanism_chain.summary()
        return None

    # ------------------------------------------------------------------
    # Pipeline protection ledger (counterfactual blocked trades)
    # ------------------------------------------------------------------
    def register_blocked_order(
        self,
        side: str,
        size: float,
        symbol: Optional[str] = None,
        tp_price: Optional[float] = None,
        sl_price: Optional[float] = None,
    ) -> Optional[Dict]:
        """Register a gate-refused order as a counterfactual shadow position.

        A real (non-blocked) market order fills at the NEXT bar's open, so the
        shadow fills the same way and is then tracked against TP/SL on every
        subsequent revealed bar. When it would have closed, its P&L lands in
        the protection ledger as an avoided loss or foregone gain.
        """
        bar = self.state.current_bar
        if bar is None:
            return None
        next_bar = self.peek_next_bar()
        if next_bar is None:
            # Last bar revealed: nothing to fill against — nothing to replay.
            return None
        bid = next_bar.open
        entry = bid + self.account.spread if side == "BUY" else bid
        self._shadow_counter += 1
        snap = self._last_snapshot or {}
        shadow = {
            "ticket": -self._shadow_counter,
            "side": side,
            "size": size,
            "symbol": symbol or bar.symbol,
            "entry_price": entry,
            "entry_time": next_bar.timestamp,
            "entry_bar_idx": self.state.current_bar_index + 1,
            "tp_price": tp_price,
            "sl_price": sl_price,
            "blocked_at": bar.timestamp,
            "blocked_bar_idx": self.state.current_bar_index,
            "blocked_snapshot": {
                "regime": snap.get("regime"),
                "epistemic_u": snap.get("epistemic_u"),
                "m_t": snap.get("m_t"),
                "gate_approved": snap.get("gate_approved"),
            },
            "status": "open",
        }
        self._shadow_positions.append(shadow)
        self._last_blocked_shadow = shadow
        return shadow

    def _check_shadow_positions(self, bar: OHLCVBar, bar_idx: int) -> None:
        """Resolve counterfactual shadow positions against the revealed bar."""
        for sh in list(self._shadow_positions):
            if sh["entry_bar_idx"] > bar_idx:
                continue
            resolved = resolve_position_exit(
                sh["side"], sh["sl_price"], sh["tp_price"], bar)
            if resolved is None:
                continue
            reason, level = resolved
            # A BUY closes at BID (= level); a SELL closes at ASK (= level + spread).
            exit_price = level + self.account.spread if sh["side"] == "SELL" else level
            pnl = _calc_pnl(sh["symbol"], sh["side"], sh["entry_price"],
                            exit_price, sh["size"])
            comm = self.account.commission_close(sh["size"])
            if comm:
                pnl -= comm
            self.blocked_ledger.append({
                "ticket": sh["ticket"],
                "side": sh["side"],
                "size": sh["size"],
                "symbol": sh["symbol"],
                "entry_price": sh["entry_price"],
                "entry_time": sh["entry_time"],
                "exit_price": exit_price,
                "exit_time": bar.timestamp,
                "exit_bar_idx": bar_idx,
                "exit_reason": reason,
                "would_have_pnl": round(pnl, 6),
                "avoided_loss": round(-pnl, 6) if pnl < 0 else 0.0,
                "blocked_at": sh["blocked_at"],
                "blocked_bar_idx": sh["blocked_bar_idx"],
                "blocked_snapshot": sh["blocked_snapshot"],
                "status": "resolved",
            })
            self._shadow_positions.remove(sh)

    def flush_blocked_shadows(self, price: Optional[float] = None) -> None:
        """Resolve any still-open shadows at the given price (or current close).

        Called when replay ends so the protection ledger is complete even for
        blocked orders that never reached their TP/SL inside the dataset."""
        bar = self.state.current_bar
        if bar is None:
            return
        p = price if price is not None else bar.close
        for sh in list(self._shadow_positions):
            exit_price = p + self.account.spread if sh["side"] == "SELL" else p
            pnl = _calc_pnl(sh["symbol"], sh["side"], sh["entry_price"],
                            exit_price, sh["size"])
            comm = self.account.commission_close(sh["size"])
            if comm:
                pnl -= comm
            self.blocked_ledger.append({
                "ticket": sh["ticket"],
                "side": sh["side"],
                "size": sh["size"],
                "symbol": sh["symbol"],
                "entry_price": sh["entry_price"],
                "entry_time": sh["entry_time"],
                "exit_price": exit_price,
                "exit_time": bar.timestamp,
                "exit_bar_idx": self.state.current_bar_index,
                "exit_reason": "SESSION_END",
                "would_have_pnl": round(pnl, 6),
                "avoided_loss": round(-pnl, 6) if pnl < 0 else 0.0,
                "blocked_at": sh["blocked_at"],
                "blocked_bar_idx": sh["blocked_bar_idx"],
                "blocked_snapshot": sh["blocked_snapshot"],
                "status": "resolved",
            })
        self._shadow_positions.clear()

    def _trim_blocked_ledger_to(self, bar_idx: int) -> None:
        """Drop shadows/ledger entries that belong strictly after bar_idx
        (used on backward seek so the protection view matches the rewind)."""
        self._shadow_positions = [
            sh for sh in self._shadow_positions if sh["entry_bar_idx"] <= bar_idx
        ]
        self.blocked_ledger = [
            e for e in self.blocked_ledger if e["exit_bar_idx"] <= bar_idx
        ]

    def _blocked_summary(self) -> Dict:
        avoided = sum(e.get("avoided_loss", 0.0) for e in self.blocked_ledger)
        would = sum(e.get("would_have_pnl", 0.0) for e in self.blocked_ledger)
        return {
            "blocked_count": len(self.blocked_ledger),
            "open_shadows": len(self._shadow_positions),
            "avoided_loss": round(avoided, 2),
            "would_have_pnl": round(would, 2),
            "last_blocked": self.blocked_ledger[-1] if self.blocked_ledger else None,
        }

    # ------------------------------------------------------------------
    # Jump (only full-rebuild path; must finish rebuild before state.update)
    # ------------------------------------------------------------------
    def jump_to(self, target_datetime: datetime) -> None:
        idx = self._binary_search(target_datetime)
        if idx < 0:
            idx = 0
        # One-time catch-up rebuild, then resume incremental.
        prefix = self.data[: idx + 1]
        regimes = self._rebuild_regimes(prefix)
        self.calibration_engine.rebuild_up_to(prefix, regimes)

        bar = self.data[idx]
        uncertainty = self.calibration_engine.current_uncertainty()
        m_t = self.calibration_engine.current_m_t()
        regime = self.regime_classifier.current_regime()
        mechanism = None
        # Full patent chain (deterministic warm-up over the tail of the prefix —
        # the chain is causal and the P-CRC retains only its last SETTLE_WINDOW
        # records, so the resulting snapshot is identical to a full-prefix rebuild
        # while staying O(SETTLE_WINDOW) instead of O(len(prefix))).
        if self.pipeline_enabled and self.mechanism_chain is not None:
            from layer3_regime.classifier import Regime
            from engine.mechanism_pipeline import REBUILD_TAIL_BARS
            tail = prefix[-REBUILD_TAIL_BARS:]
            self.mechanism_chain.rebuild(
                tail,
                spread=self.account.spread,
                cumulative_base=max(0, len(prefix) - len(tail)),
                # Sizing & online meta are fitted on realised trade outcomes, so
                # the rebuild must replay the outcomes already realised up to
                # this bar (strictly keyed on entry-bar features/risk). Without
                # this the ladder restarts cold after a seek and re-runs diverge.
                trade_outcomes=[
                    (
                        float(t.uncertainty_at_entry) if t.uncertainty_at_entry is not None else None,
                        t.pnl <= 0.0,
                        t.meta_features_at_entry,
                        t.risk_ucb_at_entry,
                    )
                    for t in self.closed_trades
                    if t.exit_bar_idx is not None and t.exit_bar_idx <= idx
                    and (
                        t.uncertainty_at_entry is not None
                        or t.meta_features_at_entry is not None
                        or t.risk_ucb_at_entry is not None
                    )
                ],
            )
            mechanism = self.mechanism_chain.last_snapshot
            if mechanism:
                regime = Regime(mechanism["regime"])
                uncertainty = mechanism["epistemic_u"]
                m_t = mechanism["m_t"]
        # Use binary EDL uncertainty when available (heuristic fallback path).
        if self._edl_nn is not None and mechanism is None:
            try:
                from layer3_regime.binary_edl import extract_features_for_head
                seg = self.data[max(0, idx - 299): idx + 1]
                feat = extract_features_for_head(self._edl_nn, seg)
                if feat is not None:
                    uncertainty = self._edl_nn.predict(feat).u
            except Exception:
                pass
        gate_approved = mechanism["gate_approved"] if mechanism else self._gate_from(uncertainty, m_t)

        self._last_snapshot = {
            "bar_index": idx, "timestamp": bar.timestamp, "price": bar.close,
            "regime": regime.value if hasattr(regime, "value") else str(regime),
            "epistemic_u": uncertainty, "m_t": m_t, "gate_approved": gate_approved,
        }
        if mechanism:
            for _k, _v in mechanism.items():
                if _k not in self._last_snapshot:
                    self._last_snapshot[_k] = _v
        self.state.update(
            current_bar_index=idx, current_bar=bar,
            regime=self._last_snapshot["regime"],
            uncertainty=uncertainty, m_t=m_t, gate_approved=gate_approved,
        )

    def _rebuild_regimes(self, bars) -> List:
        """One-pass classifier rebuild; returns the regime for every bar.

        This is the ONLY place a full classifier reset happens (jump_to).
        Uses the rule-based classifier directly (BinaryExpansionHead is a
        scalar volatility-expansion / epistemic-uncertainty head, not a 3-class
        regime classifier).
        """
        self.regime_classifier.rebuild_up_to(bars)
        seq = getattr(self.regime_classifier, "regime_sequence", None)
        if seq:
            return seq()
        # Fallback: replay without the sequence hook.
        regimes = []
        for b in bars:
            r = self.regime_classifier.update_incremental(b)
            regimes.append(r)
        return regimes

    def _binary_search(self, target: datetime) -> int:
        lo, hi = 0, len(self.data) - 1
        ans = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            ts = self._parse_ts(self.data[mid].timestamp)
            if ts <= target:
                ans = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return ans

    @staticmethod
    def _parse_ts(ts: str) -> datetime:
        try:
            return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            return datetime.fromisoformat(str(ts).replace(" ", "T"))

    # ------------------------------------------------------------------
    # Orders (single fill path -> simulate_fill)
    # ------------------------------------------------------------------
    def _size_scale(self) -> float:
        """Mechanism-chain dynamic sizing scale for the current bar (1.0 when
        the pipeline is off or the snapshot carries no size_scale)."""
        if not self.pipeline_enabled:
            return 1.0
        snap = self._last_snapshot or {}
        scale = snap.get("size_scale")
        return float(scale) if scale is not None else 1.0

    def place_order(self, order: Order) -> Tuple[Optional[Fill], str]:
        """Place a market order; fills against the NEXT bar's open.

        Returns (Fill, "") on success, or (None, reason) if it cannot fill now
        (gate blocked, no next bar, invalid side).
        """
        scale = self._size_scale()
        if self.pipeline_enabled and not self.state.gate_approved:
            self.register_blocked_order(
                order.side, order.size, order.symbol,
                tp_price=order.tp_price, sl_price=order.sl_price,
            )
            return None, "GATE_BLOCKED"
        if self.pipeline_enabled and scale <= 0.0:
            self.register_blocked_order(
                order.side, order.size, order.symbol,
                tp_price=order.tp_price, sl_price=order.sl_price,
            )
            return None, "GATE_BLOCKED"
        if scale != 1.0 and order.size > 0:
            order = replace(order, size=max(0.01, round(order.size * scale, 2)))
        next_bar = self.peek_next_bar()
        if next_bar is None:
            return None, "NO_NEXT_BAR"
        if order.side not in ("BUY", "SELL"):
            return None, "INVALID_SIDE"

        fill = simulate_fill(order, next_bar, self.slippage_model,
                             spread_price=self.account.spread)

        # Snapshot of the DECISION bar: the same `_last_snapshot` the size was
        # scaled from, not the fill bar's (which is not known when the size is
        # chosen). Stored on the position so close_position() cannot confuse it
        # with whichever bar happens to be current at exit.
        snap = self._last_snapshot or {}
        pos = Position(
            ticket=self._ticket_counter,
            side=order.side,
            size=order.size,
            entry_price=fill.price,
            entry_time=fill.timestamp,
            entry_bar_idx=self.state.current_bar_index,
            symbol=next_bar.symbol,
            tp_price=order.tp_price,
            sl_price=order.sl_price,
            regime_at_entry=snap.get("regime"),
            uncertainty_at_entry=snap.get("epistemic_u"),
            m_t_at_entry=snap.get("m_t"),
            meta_features_at_entry=snap.get("meta_features"),
            risk_ucb_at_entry=snap.get("meta_risk_ucb"),
        )
        self._ticket_counter += 1
        self.positions.append(pos)
        # Commission on open (part of the round-trip cost model).
        comm = self.account.commission_open(order.size)
        if comm:
            self.balance -= comm
            self.total_commission += comm
        return fill, ""

    def place_pending_order(
        self,
        kind: PendingKind,
        level: float,
        size: float,
        symbol: Optional[str] = None,
        sl_price: Optional[float] = None,
        tp_price: Optional[float] = None,
    ) -> Optional[PendingOrder]:
        """Place a pending limit/stop order. It opens a position (at `level`)
        once a revealed bar touches the level (intrabar) or on the next bar's
        open (next_open mode)."""
        if self.pipeline_enabled and not self.state.gate_approved:
            return None
        scale = self._size_scale()
        if self.pipeline_enabled and scale <= 0.0:
            return None
        if scale != 1.0 and size > 0:
            size = max(0.01, round(size * scale, 2))
        if size <= 0:
            return None
        bar = self.state.current_bar
        if bar is None:
            return None
        snap = self._last_snapshot or {}
        pending = PendingOrder(
            ticket=self._ticket_counter,
            kind=kind,
            size=size,
            level=level,
            symbol=symbol or bar.symbol,
            placed_time=bar.timestamp,
            placed_bar_idx=self.state.current_bar_index,
            sl_price=sl_price,
            tp_price=tp_price,
            regime_at_entry=snap.get("regime"),
            uncertainty_at_entry=snap.get("epistemic_u"),
            m_t_at_entry=snap.get("m_t"),
            meta_features_at_entry=snap.get("meta_features"),
            risk_ucb_at_entry=snap.get("meta_risk_ucb"),
        )
        self._ticket_counter += 1
        self.pending_orders.append(pending)
        return pending

    def update_tp_sl(self, ticket: int, tp_price: Optional[float],
                     sl_price: Optional[float]) -> bool:
        for p in self.positions:
            if p.ticket == ticket:
                if tp_price is not None:
                    p.tp_price = tp_price
                if sl_price is not None:
                    p.sl_price = sl_price
                return True
        return False

    def close_position(self, ticket: int, bar: Optional[OHLCVBar] = None,
                       bar_idx: Optional[int] = None,
                       reason: str = "MANUAL",
                       price: Optional[float] = None) -> Optional[ClosedTrade]:
        pos = next((p for p in self.positions if p.ticket == ticket), None)
        if pos is None:
            return None
        # Fill at the given price (e.g. intrabar SL/TP level); else at the
        # current (closed) bar if given; else peek next open.
        if bar is None:
            bar = self.peek_next_bar()
        if bar is None:
            return None
        exit_bar_idx = bar_idx if bar_idx is not None else self.state.current_bar_index
        # A BUY closes at BID (= level), a SELL closes at ASK (= level + spread)
        raw_exit = price if price is not None else bar.close
        exit_price = raw_exit + self.account.spread if pos.side == "SELL" else raw_exit
        pnl = _calc_pnl(pos.symbol, pos.side, pos.entry_price, exit_price, pos.size)

        # Commission on close (proportional to the lots actually closed).
        comm = self.account.commission_close(pos.size)
        if comm:
            pnl -= comm
            self.total_commission += comm

        trade = ClosedTrade(
            ticket=pos.ticket, side=pos.side, size=pos.size, symbol=pos.symbol,
            entry_price=pos.entry_price, entry_time=pos.entry_time,
            entry_bar_idx=pos.entry_bar_idx, exit_price=exit_price,
            exit_time=bar.timestamp, exit_bar_idx=exit_bar_idx, pnl=pnl,
            exit_reason=reason,
            # Entry-time metadata comes from the Position (captured at order
            # placement), NEVER from self._last_snapshot here: that is the
            # EXIT bar and previously produced label-time leakage into the
            # sizing calibration (`uncertainty_at_entry` was the exit bar's u).
            regime_at_entry=pos.regime_at_entry,
            uncertainty_at_entry=pos.uncertainty_at_entry,
            m_t_at_entry=pos.m_t_at_entry,
            meta_features_at_entry=pos.meta_features_at_entry,
            risk_ucb_at_entry=pos.risk_ucb_at_entry,
        )
        self.balance += pnl
        self.positions.remove(pos)
        self.closed_trades.append(trade)
        # Feed the realised outcome back to the chain's causal meta & sizing
        # models, keyed strictly on the decision-bar features/risk.
        if self.mechanism_chain is not None and (
            pos.uncertainty_at_entry is not None
            or pos.meta_features_at_entry is not None
            or pos.risk_ucb_at_entry is not None
        ):
            u_entry = (
                float(pos.uncertainty_at_entry)
                if pos.uncertainty_at_entry is not None
                else None
            )
            self.mechanism_chain.record_trade_outcome(
                u_entry,
                pnl <= 0.0,
                entry_features=pos.meta_features_at_entry,
                risk_score=pos.risk_ucb_at_entry,
            )
        return trade

    def close_all(self, reason: str = "MANUAL",
                  bar: Optional[OHLCVBar] = None,
                  bar_idx: Optional[int] = None) -> List[ClosedTrade]:
        closed = []
        if self.fill_mode == "next_open" and self._deferred_exits and bar is not None:
            # Flush any exits deferred on the final bar at the given bar's close.
            for ticket, why in list(self._deferred_exits.items()):
                pending = next((p for p in self.pending_orders if p.ticket == ticket), None)
                if pending is not None:
                    self._fill_pending(pending, bar,
                                       bar_idx if bar_idx is not None else self.state.current_bar_index,
                                       level=bar.close)
                    self._deferred_exits.pop(ticket, None)
        for pos in list(self.positions):
            t = self.close_position(pos.ticket, bar=bar, bar_idx=bar_idx,
                                    reason=reason)
            if t:
                closed.append(t)
        self.pending_orders.clear()
        self._deferred_exits.clear()
        return closed

    def _check_tp_sl(self, bar: OHLCVBar, bar_idx: int) -> None:
        """Evaluate SL/TP exits on the newly revealed bar.

        intrabar mode : close at the triggering level immediately (conservative
                        stop-first when both levels are crossed).
        next_open mode: queue the exit; it fills at the NEXT bar's open.
        """
        for pos in list(self.positions):
            resolved = resolve_position_exit(pos.side, pos.sl_price, pos.tp_price, bar)
            if resolved is None:
                continue
            reason, level = resolved
            if self.fill_mode == "intrabar":
                self.close_position(pos.ticket, bar, bar_idx, reason=reason,
                                    price=level)
            else:
                self._deferred_exits[pos.ticket] = reason

    def _check_pending(self, bar: OHLCVBar, bar_idx: int,
                       gate_approved: Optional[bool] = None) -> None:
        """Trigger pending orders on the newly revealed bar.

        `gate_approved` is THIS bar's verdict from step_forward(); when omitted
        the last committed state value is used (external callers)."""
        if gate_approved is None:
            gate_approved = bool(self.state.gate_approved)
        for pending in list(self.pending_orders):
            if not resolve_pending_trigger(pending.kind, pending.level, bar):
                continue
            # A pending order placed while the gate was open must not fill
            # during a refusal — same enforcement as new order placement.
            if self.pipeline_enabled and not gate_approved:
                self.pending_orders.remove(pending)
                self.register_blocked_order(
                    pending.side, pending.size, pending.symbol,
                    tp_price=pending.tp_price, sl_price=pending.sl_price,
                )
                continue
            if self.fill_mode == "intrabar":
                self._fill_pending(pending, bar, bar_idx, level=pending.level)
            else:
                self._deferred_exits[pending.ticket] = "PENDING"

    def _fill_pending(self, pending: PendingOrder, bar: OHLCVBar,
                      bar_idx: int, level: float) -> Position:
        # A BUY pending fills at ASK (= level + spread); a SELL at BID (= level).
        entry = level + self.account.spread if pending.side == "BUY" else level
        pos = Position(
            ticket=pending.ticket,
            side=pending.side,
            size=pending.size,
            entry_price=entry,
            entry_time=bar.timestamp,
            entry_bar_idx=bar_idx,
            symbol=pending.symbol,
            tp_price=pending.tp_price,
            sl_price=pending.sl_price,
            regime_at_entry=pending.regime_at_entry,
            uncertainty_at_entry=pending.uncertainty_at_entry,
            m_t_at_entry=pending.m_t_at_entry,
            meta_features_at_entry=pending.meta_features_at_entry,
            risk_ucb_at_entry=pending.risk_ucb_at_entry,
        )
        self.positions.append(pos)
        comm = self.account.commission_open(pending.size)
        if comm:
            self.balance -= comm
            self.total_commission += comm
        if pending in self.pending_orders:
            self.pending_orders.remove(pending)
        return pos

    def _resolve_deferred_at_open(self, bar: OHLCVBar, bar_idx: int) -> None:
        """next_open mode: fill all queued exits/pending at THIS bar's open."""
        for ticket, reason in list(self._deferred_exits.items()):
            pending = next((p for p in self.pending_orders if p.ticket == ticket), None)
            if pending is not None:
                self._fill_pending(pending, bar, bar_idx, level=bar.open)
                self._deferred_exits.pop(ticket, None)
                continue
            pos = next((p for p in self.positions if p.ticket == ticket), None)
            if pos is not None:
                self.close_position(ticket, bar, bar_idx, reason=reason,
                                    price=bar.open)
            self._deferred_exits.pop(ticket, None)

    def cancel_pending(self, ticket: int) -> bool:
        for p in self.pending_orders:
            if p.ticket == ticket:
                self.pending_orders.remove(p)
                self._deferred_exits.pop(ticket, None)
                return True
        return False

    # ------------------------------------------------------------------
    # Account / metrics
    # ------------------------------------------------------------------
    def _apply_swap_if_rollover(self, bar: OHLCVBar) -> None:
        """Charge overnight swap for each open position at a day boundary."""
        date = str(bar.timestamp)[:10]
        if self._last_bar_date is not None and date != self._last_bar_date:
            for pos in list(self.positions):
                swap = self.account.swap_long if pos.side == "BUY" \
                    else self.account.swap_short
                if swap:
                    cost = swap * pos.size * _unit_size(pos.symbol)
                    self.balance -= cost
                    self.total_swap += cost
        self._last_bar_date = date

    def _unrealized(self, price: float) -> float:
        return sum(
            _calc_pnl(p.symbol, p.side, p.entry_price, price, p.size)
            for p in self.positions
        )

    def _equity(self, price: float) -> float:
        return self.balance + self._unrealized(price)

    def _used_margin_now(self) -> float:
        return self.account.used_margin({
            "BUY": sum(p.size for p in self.positions if p.side == "BUY"),
            "SELL": sum(p.size for p in self.positions if p.side == "SELL"),
        })

    def _record_profit_chart(self, bar: OHLCVBar) -> None:
        """Append one Forex-Tester-style profit-chart row for the revealed bar.

        Equity is marked at the bar's O/H/L/C using open-position MTM, so the
        candlestick body reflects price movement inside the bar. Drawdown is
        the running peak equity (close) minus current equity close.
        """
        eq_close = self._equity(bar.close)
        self._equity_peak = max(self._equity_peak, eq_close)
        self.profit_chart.append({
            "datetime": bar.timestamp,
            "eq_open": round(self._equity(bar.open), 2),
            "eq_high": round(self._equity(bar.high), 2),
            "eq_low": round(self._equity(bar.low), 2),
            "eq_close": round(eq_close, 2),
            "balance": round(self.balance, 2),
            "margin": round(self._used_margin_now(), 2),
            "drawdown": round(self._equity_peak - eq_close, 2),
        })

    def get_state(self) -> Dict:
        bar = self.state.current_bar
        price = bar.close if bar else None
        unrealized = self._unrealized(price) if price is not None else 0.0
        used_margin = self._used_margin_now()
        snap = self._last_snapshot or {}
        mechanism_keys = (
            "conflict_k", "entropy", "discount_lambda", "refusal_mass",
            "fused_up", "fused_down", "fused_theta", "forecast_return",
            "prediction", "interval_lower", "interval_upper", "quantile_q",
            "ess", "settled_outcome", "settled_covered", "coverage",
            "provenance_nodes", "s_feed", "s_drift", "s_regime",
            "refusal_reason", "size_scale", "size_scale_source",
            "vol_expansion_detected", "meta_p_loss", "meta_u_epi",
            "meta_risk_ucb", "predictive_risk_refused", "meta_samples",
            "scenario",
        )
        mechanism = {k: snap.get(k) for k in mechanism_keys if k in snap}
        if mechanism:
            mechanism["scenario"] = snap.get("scenario")
        return {
            "bar_index": self.state.current_bar_index,
            "total_bars": len(self.data),
            "balance": round(self.balance, 2),
            "equity": round(self.balance + unrealized, 2),
            "unrealized_pnl": round(unrealized, 6),
            "used_margin": round(used_margin, 2),
            "total_commission": round(self.total_commission, 2),
            "total_swap": round(self.total_swap, 2),
            "open_positions": len(self.positions),
            "closed_trades": len(self.closed_trades),
            "current_price": price,
            "current_timestamp": bar.timestamp if bar else None,
            "regime": snap.get("regime"),
            "epistemic_u": snap.get("epistemic_u"),
            "m_t": snap.get("m_t"),
            "gate_approved": snap.get("gate_approved"),
            "mode": self.state.mode,
            "version": self.state.version,
            "open_trades": [p.as_dict() for p in self.positions],
            "pending_orders": [p.as_dict() for p in self.pending_orders],
            "fill_mode": self.fill_mode,
            "spread_points": self.account.spread_points,
            "point": self.account.point,
            "profit_chart": self.profit_chart[-200:],
            "blocked_ledger": self.blocked_ledger[-200:],
            "blocked_summary": self._blocked_summary(),
            "mechanism": mechanism if mechanism else None,
        }

    def get_metrics(self) -> Dict:
        pnls = [t.pnl for t in self.closed_trades]
        winners = [p for p in pnls if p > 0]
        losers = [p for p in pnls if p <= 0]
        total_pnl = sum(pnls)
        win_rate = len(winners) / len(pnls) if pnls else 0.0
        gross_win = sum(winners)
        gross_loss = abs(sum(losers))

        profit_factor = 999.99
        if losers and gross_loss > 0:
            profit_factor = min(gross_win / gross_loss, 999.99)

        avg_winner = gross_win / len(winners) if winners else 0.0
        avg_loser = gross_loss / len(losers) if losers else 0.0
        reward_risk = (avg_winner / avg_loser) if avg_loser > 0 else 0.0

        # Consecutive win/loss streaks.
        max_win_streak = max_loss_streak = 0
        cur_win = cur_loss = 0
        for p in pnls:
            if p > 0:
                cur_win += 1
                cur_loss = 0
            else:
                cur_loss += 1
                cur_win = 0
            max_win_streak = max(max_win_streak, cur_win)
            max_loss_streak = max(max_loss_streak, cur_loss)

        sharpe = 0.0
        if len(pnls) > 1:
            returns = [p / self.initial_balance for p in pnls]
            mean = sum(returns) / len(returns)
            var = sum((r - mean) ** 2 for r in returns) / len(returns)
            std = var ** 0.5
            if std > 0:
                sharpe = min(mean / std * (252 * 24 * 60) ** 0.5, 999.99)

        equity = self.equity_curve or [self.initial_balance]
        peak = equity[0]
        max_dd = 0.0
        max_dd_idx = 0
        for i, v in enumerate(equity):
            if v > peak:
                peak = v
            dd = (peak - v) / peak if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
                max_dd_idx = i
        max_dd_pct = max_dd * 100.0
        max_dd_abs = peak - (equity[max_dd_idx] if max_dd_idx < len(equity) else peak)
        # Restoration factor (Forex Tester): net profit / max drawdown.
        restoration = (total_pnl / max_dd_abs) if max_dd_abs > 0 else 0.0
        # Reliability factor (Forex Tester): wins/(wins+losses) weighted by size.
        reliability = (len(winners) / len(pnls)) if pnls else 0.0
        avg_trade = total_pnl / len(pnls) if pnls else 0.0

        return {
            "total_trades": len(self.closed_trades),
            "winning_trades": len(winners),
            "losing_trades": len(losers),
            "win_rate": round(win_rate, 4),
            "profit_factor": round(profit_factor, 4),
            "gross_profit": round(gross_win, 6),
            "gross_loss": round(gross_loss, 6),
            "net_profit": round(total_pnl, 6),
            "average_trade": round(avg_trade, 6),
            "average_winner": round(avg_winner, 6),
            "average_loser": round(avg_loser, 6),
            "reward_risk_ratio": round(reward_risk, 4),
            "max_win_streak": max_win_streak,
            "max_loss_streak": max_loss_streak,
            "restoration_factor": round(restoration, 4),
            "reliability_factor": round(reliability, 4),
            "max_trade_profit": round(max(winners) if winners else 0.0, 6),
            "max_trade_loss": round(abs(min(losers)) if losers else 0.0, 6),
            "total_commission": round(self.total_commission, 2),
            "total_swap": round(self.total_swap, 2),
            "sharpe_ratio": round(sharpe, 4),
            "max_drawdown_pct": round(max_dd_pct, 4),
            "total_pnl": round(total_pnl, 6),
            "final_balance": round(self.balance, 2),
            "recovery_bars": len(equity) - max_dd_idx,
        }
