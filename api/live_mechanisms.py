"""
Phase 8c — Live Mechanism Monitor & Live-Restart Warm-Up.

One MechanismChain per (symbol, timeframe) fed with REAL bars as they close and
a REAL feed health (measured bridge RTT + live bid/ask spread) on every
evaluation. The monitor:

  * detects newly CLOSED bars (a bar that is no longer the most recent one is
    treated as closed) and runs the full R-EECR -> P-CRC -> Guardian chain,
  * keeps a rolling window of the last `MAX_RECENT` evaluations for the drift
    chart,
  * pushes `mechanism_update` payloads (consumed over /ws/live and
    GET /api/v1/mechanisms/latest),
  * keeps the armed safety gate fed with the freshest REAL mechanism snapshot so
    a live gate/order is evaluated without recomputing on the click,
  * persists registered channels, open-position ENTRY-bar contexts, and settled
    trade outcomes via `LiveRiskStore` so server restarts preserve full
    `OnlineBayesMeta` + `WalkForwardIsotonicSizer` + 500-bar P-CRC warm state
    and never lose in-flight entry-bar features or double-count closes.

Pure orchestration — the examiner-validated layer2/3/4 implementations are
only invoked through MechanismChain.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Deque, Dict, List, Optional

from api.live_risk_store import (
    LiveRiskStore,
    canonical_symbol,
    canonical_timeframe,
    make_trade_key,
    scope_key,
)
from engine.mechanism_pipeline import MAX_LATENCY_MS, SETTLE_WINDOW, MechanismChain

logger = logging.getLogger("live_mechanisms")

NOMINAL_BRIDGE_URL = "http://localhost:8001"
HISTORY_COUNT = 600
WARMUP_BARS = SETTLE_WINDOW + 1  # 501 bars -> 500 settled P-CRC forecasts
MAX_RECENT = 200
POLL_INTERVAL_S = 5.0
RECENT_FOR_UPDATE = 40
NOMINAL_LATENCY_MS = 20.0
MT5_MISSING_POLLS_THRESHOLD = 2


@dataclass
class LiveBar:
    """Attribute-style bar expected by MechanismChain._features_for."""
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    @classmethod
    def from_dict(cls, d: Dict) -> "LiveBar":
        return cls(
            timestamp=str(d.get("timestamp", "")),
            open=float(d.get("open", 0.0) or 0.0),
            high=float(d.get("high", 0.0) or 0.0),
            low=float(d.get("low", 0.0) or 0.0),
            close=float(d.get("close", 0.0) or 0.0),
            volume=float(d.get("volume") or 0.0),
        )


@dataclass
class Channel:
    symbol: str
    timeframe: str
    chain: MechanismChain
    last_closed_ts: Optional[str] = None
    recent: Deque[Dict] = field(default_factory=lambda: deque(maxlen=MAX_RECENT))
    latest: Optional[Dict] = None
    last_emit_ts: Optional[str] = None
    final_feed: Optional[Dict] = None
    warmup_bars: int = 0
    warmup_done: bool = False
    replayed_outcomes: int = 0


class LiveMechanismMonitor:
    """Async-cloud-friendly monitor. `poll()` returns the list of
    `mechanism_update` payloads for channels that advanced since the last poll.

    Fetchers and stores are injectable so tests can script bars/ticks/positions
    and simulate restarts cleanly without a live bridge.
    """

    def __init__(
        self,
        bridge_url: str = NOMINAL_BRIDGE_URL,
        fetch_bars: Optional[Callable] = None,
        fetch_tick: Optional[Callable] = None,
        chain_factory: Optional[Callable] = None,
        gate: Optional[object] = None,
        history_count: int = HISTORY_COUNT,
        warmup_bars: int = WARMUP_BARS,
        poll_interval_s: float = POLL_INTERVAL_S,
        state_dir: Optional[str] = None,
        risk_store: Optional[LiveRiskStore] = None,
        fetch_positions: Optional[Callable[[], Optional[List[Dict]]]] = None,
        fetch_deals: Optional[Callable[[], Optional[List[Dict]]]] = None,
        reconcile_positions: bool = False,
    ) -> None:
        self._bridge_url = bridge_url
        self._fetch_bars = fetch_bars or self._default_fetch_bars
        self._fetch_tick = fetch_tick or self._default_fetch_tick
        self._fetch_positions = fetch_positions or (
            self._default_fetch_positions if reconcile_positions else None
        )
        self._fetch_deals = fetch_deals or (
            self._default_fetch_deals if reconcile_positions else None
        )
        self._reconcile_positions_enabled = bool(
            reconcile_positions or fetch_positions is not None
        )
        self._chain_factory = chain_factory or (
            lambda symbol, timeframe: MechanismChain(
                symbol=symbol, timeframe=timeframe,
                strategy_id=f"live_{symbol}"))
        self._gate = gate
        self._history_count = int(history_count)
        self._warmup_bars = int(warmup_bars)
        self._poll_interval_s = float(poll_interval_s)
        self._risk_store = risk_store or LiveRiskStore(state_dir=state_dir)
        self._channels: Dict[str, Channel] = {}
        self._lock = threading.RLock()
        self._restored = False

    # ------------------------------------------------------------------
    # Default bridge fetchers
    # ------------------------------------------------------------------
    def _default_fetch_bars(self, symbol: str, timeframe: str, count: int) -> List[Dict]:
        import httpx
        r = httpx.get(
            f"{self._bridge_url}/history",
            params={"symbol": symbol, "timeframe": timeframe, "count": count},
            timeout=15.0,
        )
        data = r.json()
        if not data.get("status") == "success":
            raise RuntimeError(
                data.get("detail") or data.get("message") or "bridge history failed")
        return data.get("bars", [])

    def _default_fetch_tick(self, symbol: str) -> Dict:
        import httpx
        t0 = time.monotonic()
        try:
            r = httpx.get(
                f"{self._bridge_url}/tick",
                params={"symbol": symbol},
                timeout=3.0,
            )
            data = r.json()
        except Exception as exc:
            return {
                "success": False, "bid": 0.0, "ask": 0.0, "last": 0.0,
                "latency_ms": MAX_LATENCY_MS + 1, "rtt_ms": 0.0,
                "error": str(exc),
            }
        rtt_ms = (time.monotonic() - t0) * 1000.0
        return {
            "success": data.get("status") == "success",
            "bid": float(data.get("bid", 0.0) or 0.0),
            "ask": float(data.get("ask", 0.0) or 0.0),
            "last": float(data.get("last", 0.0) or 0.0),
            "latency_ms": float(data.get("latency_ms") or 0.0),
            "rtt_ms": round(rtt_ms, 3),
        }

    def _default_fetch_positions(self) -> Optional[List[Dict]]:
        import httpx
        try:
            r = httpx.get(
                f"{self._bridge_url}/positions",
                params={"account_id": "acc_1"},
                timeout=2.0,
            )
            if r.status_code != 200:
                return None
            data = r.json()
            if data.get("status") != "success":
                return None
            positions = data.get("positions")
            return list(positions) if isinstance(positions, list) else None
        except Exception as exc:
            logger.debug("positions poll failed: %s", exc)
            return None

    def _default_fetch_deals(self) -> Optional[List[Dict]]:
        import httpx
        try:
            r = httpx.get(
                f"{self._bridge_url}/deals",
                params={"days": 7},
                timeout=2.5,
            )
            if r.status_code != 200:
                return None
            data = r.json()
            if data.get("status") != "success":
                return None
            deals = data.get("deals")
            return list(deals) if isinstance(deals, list) else None
        except Exception as exc:
            logger.debug("deals poll failed: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Feed health from a real tick
    # ------------------------------------------------------------------
    @staticmethod
    def _feed_health_from_tick(tick: Optional[Dict]) -> Dict:
        if not tick or not tick.get("success"):
            return {
                "latency_ms": MAX_LATENCY_MS + 1.0,
                "bid_ask_spread": 0.0,
                "normal_spread_baseline": 0.0,
                "is_stale": True,
            }
        bid = float(tick.get("bid") or 0.0)
        ask = float(tick.get("ask") or bid)
        spread = max(0.0, ask - bid)
        latency = float(tick.get("latency_ms") or tick.get("rtt_ms") or 0.0)
        price = float(tick.get("last") or bid)
        is_stale = price <= 0.0 or latency > MAX_LATENCY_MS
        return {
            "latency_ms": latency if latency > 0.0 else NOMINAL_LATENCY_MS,
            "bid_ask_spread": spread,
            "normal_spread_baseline": spread,
            "is_stale": is_stale,
        }

    # ------------------------------------------------------------------
    # Registry & startup restoration
    # ------------------------------------------------------------------
    def _channel_key(self, symbol: str, timeframe: str) -> str:
        return f"{symbol}|{timeframe}"

    def _find_channel_by_scope(self, symbol: str, timeframe: str) -> Optional[Channel]:
        skey = scope_key(symbol, timeframe)
        for ch in self._channels.values():
            if scope_key(ch.symbol, ch.timeframe) == skey:
                return ch
        return None

    def _replay_outcomes(self, ch: Channel) -> int:
        """Replay persisted settled outcomes in strict chronological order BEFORE bar warm-up."""
        recs = self._risk_store.outcomes_for(ch.symbol, ch.timeframe)
        count = 0
        for rec in recs:
            u_val = rec.get("epistemic_u")
            loss_val = bool(rec.get("loss"))
            feats = rec.get("meta_features")
            risk_val = rec.get("risk_ucb")
            ch.chain.record_trade_outcome(
                float(u_val) if u_val is not None else None,
                loss_val,
                entry_features=feats,
                risk_score=float(risk_val) if risk_val is not None else None,
            )
            count += 1
        ch.replayed_outcomes = count
        if count:
            logger.info(
                "[Mechanisms] Replayed %d settled trade outcomes for %s %s "
                "(meta_ready=%s, sizer_ready=%s)",
                count, ch.symbol, ch.timeframe,
                ch.chain.online_meta.ready(), ch.chain.meta_sizer.ready(),
            )
        return count

    def register(
        self,
        symbol: str,
        timeframe: str = "1m",
        persist: bool = True,
    ) -> Optional[Dict]:
        """Warm a fresh chain from persisted trade outcomes + recent closed
        history, then become live. Returns the warmed latest snapshot (or None)."""
        key = self._channel_key(symbol, timeframe)
        with self._lock:
            ch = self._channels.get(key)
            if ch is None:
                ch = Channel(
                    symbol=symbol,
                    timeframe=timeframe,
                    chain=self._chain_factory(symbol, timeframe),
                )
                self._channels[key] = ch
                if persist:
                    self._risk_store.save_channel(symbol, timeframe)
                # Replay trade outcomes FIRST so bar warm-up snapshots carry the
                # warmed OnlineBayesMeta / WalkForwardIsotonicSizer state.
                self._replay_outcomes(ch)
                self._warmup(ch)
                # Prime the armed gate with the warmed snapshot + a REAL tick
                # immediately so it is never empty right after registration.
                try:
                    tick = self._fetch_tick(symbol)
                    ch.final_feed = self._feed_health_from_tick(tick)
                    self._feed_gate(ch)
                except Exception as exc:
                    logger.debug("gate prime after warmup failed: %s", exc)
            return ch.latest

    def restore_channels(self) -> int:
        """Restore persisted channels on server startup (idempotent)."""
        with self._lock:
            self._restored = True
            saved = self._risk_store.list_channels()
            restored = 0
            for item in saved:
                sym = str(item.get("symbol") or "").strip()
                tf = str(item.get("timeframe") or "1m").strip() or "1m"
                if not sym:
                    continue
                if self._channel_key(sym, tf) not in self._channels:
                    self.register(sym, tf, persist=False)
                    restored += 1
            return restored

    def unregister(self, symbol: str, timeframe: str = "1m") -> bool:
        with self._lock:
            removed = self._channels.pop(
                self._channel_key(symbol, timeframe), None
            ) is not None
            if removed:
                # Keep historical settled outcomes intact; only remove active subscription.
                self._risk_store.remove_channel(symbol, timeframe)
            return removed

    def active_channels(self) -> List[Dict]:
        with self._lock:
            open_list = self._risk_store.list_open()
            return [
                {
                    "symbol": c.symbol,
                    "timeframe": c.timeframe,
                    "warmup_bars": c.warmup_bars,
                    "warmup_done": c.warmup_done,
                    "last_bar": (c.latest or {}).get("timestamp"),
                    "replayed_outcomes": c.replayed_outcomes,
                    "meta_samples": c.chain.online_meta.samples,
                    "meta_ready": c.chain.online_meta.ready(),
                    "meta_sizer_samples": c.chain.meta_sizer.samples,
                    "meta_sizer_ready": c.chain.meta_sizer.ready(),
                    "open_positions": sum(
                        1 for p in open_list
                        if p.get("canon_symbol") == canonical_symbol(c.symbol)
                    ),
                }
                for c in self._channels.values()
            ]

    def latest(self, symbol: Optional[str] = None, timeframe: str = "1m") -> List[Dict]:
        """Latest full chain snapshots for one channel or all channels."""
        with self._lock:
            if symbol:
                ch = self._channels.get(self._channel_key(symbol, timeframe))
                if ch is None:
                    ch = self._find_channel_by_scope(symbol, timeframe)
                chans = [ch] if ch else []
            else:
                chans = list(self._channels.values())
            return [self._update(c) for c in chans if c.latest is not None]

    def latest_price(self, symbol: str) -> Optional[float]:
        """Return latest closed bar price from any active channel matching symbol."""
        with self._lock:
            csym = canonical_symbol(symbol)
            for ch in self._channels.values():
                if canonical_symbol(ch.symbol) == csym and ch.latest is not None:
                    px = ch.latest.get("price")
                    if px is not None and float(px) > 0.0:
                        return float(px)
            return None

    def warm_state_summary(self) -> Dict:
        with self._lock:
            store_sum = self._risk_store.summary()
            store_sum["active_channels"] = self.active_channels()
            return store_sum

    # ------------------------------------------------------------------
    # Trade entry / close feedback & MT5 reconciliation
    # ------------------------------------------------------------------
    def capture_entry_contexts(self, symbol: str) -> Dict[str, Dict]:
        """Snapshot decision-bar features/risk from active channels matching symbol."""
        with self._lock:
            csym = canonical_symbol(symbol)
            contexts: Dict[str, Dict] = {}
            for ch in self._channels.values():
                if canonical_symbol(ch.symbol) != csym or ch.latest is None:
                    continue
                s = ch.latest
                skey = scope_key(ch.symbol, ch.timeframe)
                feats = s.get("meta_features")
                contexts[skey] = {
                    "symbol": ch.symbol,
                    "timeframe": ch.timeframe,
                    "canon_symbol": csym,
                    "canon_timeframe": canonical_timeframe(ch.timeframe),
                    "bar_timestamp": s.get("timestamp"),
                    "epistemic_u": s.get("epistemic_u"),
                    "meta_features": [float(x) for x in feats] if feats is not None else None,
                    "risk_ucb": s.get("meta_risk_ucb"),
                    "regime": s.get("regime"),
                    "m_t": s.get("m_t"),
                    "size_scale": s.get("size_scale"),
                    "price": s.get("price"),
                }
            return contexts

    def record_order_open(
        self,
        account_id: str,
        symbol: str,
        side: str,
        volume: float,
        ticket: int,
        entry_price: Optional[float] = None,
        execution_source: str = "simulation",
    ) -> Dict:
        """Persist a newly opened order alongside its exact entry-bar contexts."""
        with self._lock:
            contexts = self.capture_entry_contexts(symbol)
            if entry_price is None or float(entry_price) <= 0.0:
                px = self.latest_price(symbol)
                if px is not None:
                    entry_price = px
            return self._risk_store.record_open(
                account_id=account_id,
                symbol=symbol,
                side=side,
                volume=volume,
                ticket=ticket,
                entry_price=entry_price,
                execution_source=execution_source,
                contexts=contexts,
            )

    def _apply_settled_records_to_live_chains(self, records: List[Dict]) -> None:
        """Feed newly closed trade outcomes directly into matching active MechanismChains."""
        touched: List[Channel] = []
        for rec in records:
            ch = self._find_channel_by_scope(
                rec.get("canon_symbol") or rec.get("symbol") or "",
                rec.get("canon_timeframe") or rec.get("timeframe") or "1m",
            )
            if ch is None:
                continue
            ch.chain.record_trade_outcome(
                rec.get("epistemic_u"),
                bool(rec.get("loss")),
                entry_features=rec.get("meta_features"),
                risk_score=rec.get("risk_ucb"),
            )
            if ch not in touched:
                touched.append(ch)

        for ch in touched:
            if ch.latest is not None:
                feed = ch.final_feed or {}
                spread = float(feed.get("bid_ask_spread") or 0.0)
                snap = ch.chain.preview_current(spread=spread, feed_health=feed or None)
                if snap is not None:
                    ch.latest = snap
                    self._feed_gate(ch)

    def record_trade_close(
        self,
        account_id: Optional[str] = None,
        symbol: Optional[str] = None,
        ticket: Optional[int] = None,
        exit_price: Optional[float] = None,
        pnl: Optional[float] = None,
        close_source: str = "api_close",
    ) -> List[Dict]:
        """Settle matching open position(s), persist outcomes, and update live chains."""
        with self._lock:
            matches = self._risk_store.list_open(
                account_id=account_id,
                symbol=symbol,
                ticket=ticket,
            )
            if not matches:
                return []

            all_settled: List[Dict] = []
            for pos in matches:
                px_exit = exit_price
                if px_exit is None and pnl is None:
                    px_exit = self.latest_price(pos.get("symbol") or "")
                recs = self._risk_store.close_position_record(
                    trade_key=pos["trade_key"],
                    pnl=pnl,
                    exit_price=px_exit,
                    close_source=close_source,
                )
                all_settled.extend(recs)

            if all_settled:
                self._apply_settled_records_to_live_chains(all_settled)
            return all_settled

    def next_sim_ticket(self, existing_tickets: Optional[List[int]] = None) -> int:
        return self._risk_store.next_sim_ticket(existing_tickets=existing_tickets)

    def _reconcile_live_positions(self) -> List[Dict]:
        """Detect external closes (SL/TP or direct MT5 close) for tracked mt5_bridge trades."""
        if not self._reconcile_positions_enabled or self._fetch_positions is None:
            return []
        mt5_tracked = self._risk_store.list_open(execution_source="mt5_bridge")
        if not mt5_tracked:
            return []

        live_positions = self._fetch_positions()
        if live_positions is None:
            # Bridge momentarily unreachable — never close positions blindly.
            return []

        live_by_ticket: Dict[int, Dict] = {}
        for p in live_positions:
            try:
                tkt = int(p.get("ticket"))
                live_by_ticket[tkt] = p
            except (TypeError, ValueError):
                continue

        missing = []
        for pos in mt5_tracked:
            tkt = int(pos["ticket"])
            live_p = live_by_ticket.get(tkt)
            if live_p is not None:
                self._risk_store.update_open_observation(
                    pos["trade_key"],
                    entry_price=live_p.get("entryPrice"),
                    floating_pnl=live_p.get("floatingPnl"),
                    missing_polls=0,
                )
            else:
                missing.append(pos)

        if not missing:
            return []

        deals_by_pos: Dict[int, List[Dict]] = {}
        if self._fetch_deals is not None:
            deals = self._fetch_deals()
            if deals:
                for d in deals:
                    try:
                        pid = int(d.get("position_id") or d.get("ticket") or -1)
                    except (TypeError, ValueError):
                        continue
                    if pid > 0:
                        deals_by_pos.setdefault(pid, []).append(d)

        settled: List[Dict] = []
        for pos in missing:
            tkt = int(pos["ticket"])
            pos_deals = deals_by_pos.get(tkt)
            if pos_deals:
                realised_pnl = sum(
                    float(d.get("profit") or 0.0)
                    + float(d.get("commission") or 0.0)
                    + float(d.get("swap") or 0.0)
                    for d in pos_deals
                )
                last_deal = pos_deals[-1]
                exit_px = last_deal.get("price")
                recs = self._risk_store.close_position_record(
                    pos["trade_key"],
                    pnl=realised_pnl,
                    exit_price=float(exit_px) if exit_px else None,
                    close_source="mt5_deal_reconcile",
                )
                settled.extend(recs)
            else:
                misses = int(pos.get("missing_polls") or 0) + 1
                if misses >= MT5_MISSING_POLLS_THRESHOLD:
                    px_exit = self.latest_price(pos.get("symbol") or "")
                    # Prefer MT5 broker floatingPnl (account currency, includes contract size)
                    # over unit-less price delta when closing deal history is unavailable.
                    recs = self._risk_store.close_position_record(
                        pos["trade_key"],
                        pnl=pos.get("last_known_pnl"),
                        exit_price=px_exit,
                        close_source="mt5_absent_reconcile",
                    )
                    settled.extend(recs)
                else:
                    self._risk_store.update_open_observation(
                        pos["trade_key"],
                        missing_polls=misses,
                    )

        if settled:
            self._apply_settled_records_to_live_chains(settled)
        return settled

    # ------------------------------------------------------------------
    # Warm-up: evaluate recent closed history under nominal feed (no emit)
    # ------------------------------------------------------------------
    def _warmup(self, ch: Channel) -> None:
        try:
            bars = self._fetch_bars(ch.symbol, ch.timeframe, self._history_count)
        except Exception as exc:
            logger.warning("warmup fetch failed for %s: %s", ch.symbol, exc)
            return
        closed = bars[:-1] if len(bars) > 1 else bars
        for b in closed[-self._warmup_bars:]:
            bar = LiveBar.from_dict(b)
            snap = ch.chain.evaluate(bar, spread=0.0)
            ch.recent.append(self._mini(snap))
            ch.latest = snap
            ch.warmup_bars += 1
        if closed:
            ch.last_closed_ts = closed[-1]["timestamp"]
        ch.warmup_done = True

    # ------------------------------------------------------------------
    # Poll: detect newly closed bars, evaluate with REAL feed health
    # ------------------------------------------------------------------
    def poll(self) -> List[Dict]:
        updates: List[Dict] = []
        with self._lock:
            try:
                self._reconcile_live_positions()
            except Exception as exc:
                logger.debug("position reconciliation error: %s", exc)

            for ch in list(self._channels.values()):
                if not ch.warmup_done:
                    self._warmup(ch)
                    if not ch.warmup_done:
                        continue
                    try:
                        tick = self._fetch_tick(ch.symbol)
                        ch.final_feed = self._feed_health_from_tick(tick)
                        self._feed_gate(ch)
                    except Exception as exc:
                        logger.debug("delayed warmup gate prime failed for %s: %s", ch.symbol, exc)
                    continue

                try:
                    bars = self._fetch_bars(ch.symbol, ch.timeframe, self._history_count)
                    tick = self._fetch_tick(ch.symbol)
                except Exception as exc:
                    logger.debug("poll fetch failed for %s: %s", ch.symbol, exc)
                    continue
                feed = self._feed_health_from_tick(tick)
                closed = bars[:-1] if len(bars) > 1 else bars
                if not closed:
                    continue
                new_bars = [
                    b for b in closed
                    if ch.last_closed_ts is None
                    or str(b.get("timestamp")) > ch.last_closed_ts
                ]
                ch.last_closed_ts = closed[-1]["timestamp"]
                if not new_bars:
                    continue
                spread = feed["bid_ask_spread"]
                for b in new_bars:
                    bar = LiveBar.from_dict(b)
                    snap = ch.chain.evaluate(bar, spread=spread, feed_health=feed)
                    ch.recent.append(self._mini(snap))
                    ch.latest = snap
                ch.final_feed = feed
                if ch.latest is not None and ch.latest.get("timestamp") != ch.last_emit_ts:
                    ch.last_emit_ts = ch.latest["timestamp"]
                    self._feed_gate(ch)
                    updates.append(self._update(ch))
        return updates

    def _feed_gate(self, ch: Channel) -> None:
        gate = self._gate
        s = ch.latest
        feed = ch.final_feed or {}
        if gate is None or s is None:
            return
        try:
            gate.submit_snapshot({
                "strategy_id": str(ch.chain.strategy_id),
                "symbol": ch.symbol,
                "timestamp": s.get("timestamp"),
                "regime": s.get("regime"),
                "epistemic_uncertainty": s.get("epistemic_u"),
                # Radius is relative to price: P-CRC quantiles are in price
                # units, guardian's max_conformal_radius=0.02 is a ~2% bound.
                "conformal_radius": (
                    s.get("quantile_q") / max(float(s.get("price") or 0.0), 1e-12)
                    if s.get("quantile_q") is not None and s.get("price") else None
                ),
                "m_t": s.get("m_t"),
                "approved": s.get("gate_approved"),
                "refusal_reason": s.get("refusal_reason"),
                # Chain-computed flag, but attested ONLY when the chain's policy
                # enforces it. The expansion rule is advisory by default
                # (VOL_EXPANSION_VETO), so pushing the raw flag would make the
                # gate's re-inspection refuse an order the chain just approved.
                # None keeps the rule inactive, exactly like a missing
                # client-attested field.
                "vol_expansion_detected": (
                    s.get("vol_expansion_detected")
                    if s.get("vol_expansion_veto") else None
                ),
                "latency_ms": feed.get("latency_ms", NOMINAL_LATENCY_MS),
                "bid_ask_spread": feed.get("bid_ask_spread", 0.0),
                "normal_spread_baseline": feed.get("normal_spread_baseline", 0.0),
                "is_stale": bool(feed.get("is_stale", False)),
                # Predictive meta-risk & walk-forward isotonic sizing telemetry
                "meta_p_loss": s.get("meta_p_loss"),
                "meta_u_epi": s.get("meta_u_epi"),
                "meta_risk_ucb": s.get("meta_risk_ucb"),
                "predictive_risk_refused": s.get("predictive_risk_refused"),
                "size_scale": s.get("size_scale"),
                "size_scale_source": s.get("size_scale_source"),
                "meta_samples": s.get("meta_samples"),
                "meta_sizer_samples": s.get("meta_sizer_samples"),
            })
        except Exception as exc:
            logger.warning("gate snapshot push failed for %s: %s", ch.symbol, exc)

    # ------------------------------------------------------------------
    # Emit shapes
    # ------------------------------------------------------------------
    @staticmethod
    def _mini(snap: Dict) -> Dict:
        return {
            "ts": snap.get("timestamp"),
            "price": snap.get("price"),
            "prediction": snap.get("prediction"),
            "interval_lower": snap.get("interval_lower"),
            "interval_upper": snap.get("interval_upper"),
            "settled_outcome": snap.get("settled_outcome"),
            "covered": snap.get("settled_covered"),
            "refused": not bool(snap.get("gate_approved", True)),
        }

    def _update(self, ch: Channel) -> Dict:
        recent = list(ch.recent)[-RECENT_FOR_UPDATE:]
        s = ch.latest or {}
        return {
            "event": "mechanism_update",
            "mode": "live",
            "symbol": ch.symbol,
            "timeframe": ch.timeframe,
            "bar_timestamp": s.get("timestamp"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "chain": s,
            "recent": recent,
            "coverage": s.get("coverage"),
            "provenance_nodes": s.get("provenance_nodes"),
            "provenance_retained": s.get("provenance_retained"),
        }

    # ------------------------------------------------------------------
    # Background loop
    # ------------------------------------------------------------------
    def loop_forever(self, interval_s: Optional[float] = None) -> None:
        if not self._restored:
            try:
                self.restore_channels()
            except Exception as exc:
                logger.warning("[Mechanisms] startup channel restore error: %s", exc)
        interval = interval_s or self._poll_interval_s
        while True:
            try:
                updates = self.poll()
                for u in updates:
                    logger.info(
                        "[Mechanisms] %s %s bar %s -> m_t=%.4f approved=%s",
                        u["symbol"], u["timeframe"], u["bar_timestamp"],
                        (u["chain"] or {}).get("m_t") or 0.0,
                        (u["chain"] or {}).get("gate_approved"),
                    )
            except Exception as exc:
                logger.warning("[Mechanisms] poll error: %s", exc)
            time.sleep(interval)

    def start_background(self, interval_s: Optional[float] = None) -> threading.Thread:
        """Start the poll loop in a daemon thread. Returns the thread."""
        thread = threading.Thread(
            target=self.loop_forever, args=(interval_s,), daemon=True,
            name="live-mechanisms")
        thread.start()
        return thread
