"""
Phase 8c — Live Mechanism Monitor.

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
    a live gate/order is evaluated without recomputing on the click.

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

from engine.mechanism_pipeline import MAX_LATENCY_MS, MechanismChain

logger = logging.getLogger("live_mechanisms")

NOMINAL_BRIDGE_URL = "http://localhost:8001"
HISTORY_COUNT = 200
WARMUP_BARS = 60
MAX_RECENT = 200
POLL_INTERVAL_S = 5.0
RECENT_FOR_UPDATE = 40
NOMINAL_LATENCY_MS = 20.0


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


class LiveMechanismMonitor:
    """Async-cloud-friendly monitor. `poll()` returns the list of
    `mechanism_update` payloads for channels that advanced since the last poll.

    Fetchers are injectable so tests can script bars/ticks without a bridge.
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
    ) -> None:
        self._bridge_url = bridge_url
        self._fetch_bars = fetch_bars or self._default_fetch_bars
        self._fetch_tick = fetch_tick or self._default_fetch_tick
        self._chain_factory = chain_factory or (
            lambda symbol, timeframe: MechanismChain(
                symbol=symbol, timeframe=timeframe,
                strategy_id=f"live_{symbol}"))
        self._gate = gate
        self._history_count = int(history_count)
        self._warmup_bars = int(warmup_bars)
        self._poll_interval_s = float(poll_interval_s)
        self._channels: Dict[str, Channel] = {}
        self._lock = threading.Lock()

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
    # Registry
    # ------------------------------------------------------------------
    def _channel_key(self, symbol: str, timeframe: str) -> str:
        return f"{symbol}|{timeframe}"

    def register(self, symbol: str, timeframe: str = "1m") -> Optional[Dict]:
        """Warm a fresh chain from the recent closed history, then become live.
        Returns the warmed latest snapshot (or None if no bars yet)."""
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

    def unregister(self, symbol: str, timeframe: str = "1m") -> bool:
        with self._lock:
            return self._channels.pop(self._channel_key(symbol, timeframe), None) is not None

    def active_channels(self) -> List[Dict]:
        with self._lock:
            return [
                {"symbol": c.symbol, "timeframe": c.timeframe,
                 "warmup_bars": c.warmup_bars,
                 "last_bar": (c.latest or {}).get("timestamp")}
                for c in self._channels.values()
            ]

    def latest(self, symbol: Optional[str] = None, timeframe: str = "1m") -> List[Dict]:
        """Latest full chain snapshots for one channel or all channels."""
        with self._lock:
            if symbol:
                ch = self._channels.get(self._channel_key(symbol, timeframe))
                chans = [ch] if ch else []
            else:
                chans = list(self._channels.values())
            return [self._update(c) for c in chans if c.latest is not None]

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
            for ch in list(self._channels.values()):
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
                "regime": s.get("regime"),
                "epistemic_uncertainty": s.get("epistemic_u"),
                "conformal_radius": s.get("quantile_q"),
                "m_t": s.get("m_t"),
                "approved": s.get("gate_approved"),
                "refusal_reason": s.get("refusal_reason"),
                "latency_ms": feed.get("latency_ms", NOMINAL_LATENCY_MS),
                "bid_ask_spread": feed.get("bid_ask_spread", 0.0),
                "normal_spread_baseline": feed.get("normal_spread_baseline", 0.0),
                "is_stale": bool(feed.get("is_stale", False)),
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