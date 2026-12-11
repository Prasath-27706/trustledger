"""
Layer 1 — Binance Level 2 Order Book & Depth of Market Provider
SRS refs: FR-1, FR-12, NFR-6, NFR-10 (Host RAM < 8GB constraint)

Provides Level 2 aggregated market depth, real-time order book snapshots,
and microstructural telemetry (Order Book Imbalance, microprice, spread)
using Binance's zero-credential public REST and WebSocket endpoints.

Heatmap Architecture (Zero-Ban Streaming Book):
  - Connects wss://stream.binance.com:9443/ws/<sym>@depth@1000ms (0 API weight)
  - Performs ONE initial REST /api/v3/depth?limit=5000 seed per symbol
  - Continuously maintains an in-memory 5,000+ level local book updated at 1s
    cadence with zero ongoing REST polling weight.
  - Condenses deep books into uniform inner density grids ($5 on BTC, $1 on
    ETH/PAXG, $0.10 on SOL) + outer wall buckets for artifact-free heatmaps.
"""

import asyncio
from datetime import datetime, timezone
import json
import logging
import math
import os
import re
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
import httpx

from ..schema import DataGranularity, OrderBookLevel, OrderBookSnapshot, Tick
from .base import MarketDataProvider

logger = logging.getLogger(__name__)

_BINANCE_VALID_LIMITS = (5, 10, 20, 50, 100, 500, 1000, 5000)


def _snap_binance_limit(limit: int) -> int:
    req = max(5, min(int(limit or 20), 5000))
    for valid in _BINANCE_VALID_LIMITS:
        if req <= valid:
            return valid
    return 5000


def _inner_heatmap_step(mid_price: float) -> float:
    """Institutional inner heatmap step matching canvas rung density."""
    if mid_price >= 20000:
        return 5.0
    if mid_price >= 1000:
        return 1.0
    if mid_price >= 20:
        return 0.10
    if mid_price >= 1.0:
        return 0.01
    return 0.001


def _mid_heatmap_step(inner_step: float, mid_price: float) -> float:
    """Clean mid-corridor step (4x-5x inner) preventing extreme outer bucket cliffs."""
    if mid_price >= 20000:
        return max(inner_step * 4.0, 20.0)
    return inner_step * 5.0


def _nice_bucket_step(span: float, target_buckets: int, mid_price: float) -> float:
    raw = max(1e-6, span / max(1, target_buckets))
    mag = 10.0 ** math.floor(math.log10(raw))
    norm = raw / mag
    if norm <= 1.25:
        mult = 1.0
    elif norm <= 2.25:
        mult = 2.0
    elif norm <= 3.5:
        mult = 2.5
    elif norm <= 7.0:
        mult = 5.0
    else:
        mult = 10.0
    step = mult * mag
    if mid_price >= 20000:
        step = max(10.0, step)
    elif mid_price >= 1000:
        step = max(1.0, step)
    elif mid_price >= 20:
        step = max(0.05, step)
    return step


def normalize_symbol(instrument: str) -> str:
    """Normalize trading instrument names like 'BTCUSD.m', 'BTC/USDT', 'BTC-USDT' to 'BTCUSDT'."""
    sym = instrument.upper().replace("/", "").replace("-", "").replace("_", "").strip()
    for suffix in [".M", ".STD", ".PRO", ".ECN", ".RAW", ".C", "#", "!"]:
        if sym.endswith(suffix):
            sym = sym[:-len(suffix)]
            break

    if sym in ("BTC", "BTCUSD", "BTCUSDT"):
        return "BTCUSDT"
    if sym in ("ETH", "ETHUSD", "ETHUSDT"):
        return "ETHUSDT"
    if sym in ("SOL", "SOLUSD", "SOLUSDT"):
        return "SOLUSDT"
    if sym in ("BNB", "BNBUSD", "BNBUSDT"):
        return "BNBUSDT"
    if sym in ("XRP", "XRPUSD", "XRPUSDT"):
        return "XRPUSDT"
    if sym in ("DOGE", "DOGEUSD", "DOGEUSDT"):
        return "DOGEUSDT"
    if sym in ("XAUUSD", "GOLD", "PAXG"):
        return "PAXGUSDT"
    return sym


class BinanceLevel2Provider(MarketDataProvider):
    """
    Public zero-key Binance Level 2 Depth of Market provider.
    Uses continuous WebSocket diff streams + single-shot REST seeding to maintain
    wide-corridor 5,000-level books in RAM with zero ongoing rate-limit weight.
    """

    name: str = "binance_l2"

    def __init__(
        self,
        rest_base_url: str = "https://api.binance.com/api/v3",
        ws_base_url: str = "wss://stream.binance.com:9443/ws",
    ):
        self.rest_base_url = rest_base_url.rstrip("/")
        self.ws_base_url = ws_base_url.rstrip("/")
        self._last_snapshot: Dict[str, OrderBookSnapshot] = {}
        self._heatmap_cache: Dict[str, Tuple[float, OrderBookSnapshot]] = {}
        self._http_client: Optional[httpx.AsyncClient] = None
        self._rest_banned_until: float = 0.0
        self._last_rest_attempt: Dict[str, float] = {}
        self._rest_seed_lock: Optional[asyncio.Lock] = None
        self._ws_books: Dict[str, Dict[str, Any]] = {}
        self._ws_tasks: Dict[str, asyncio.Task] = {}

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=5.0,
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=6),
            )
        return self._http_client

    def _handle_rate_limit_response(self, status_code: int, body_text: str, headers: Any = None) -> None:
        if status_code not in (418, 429):
            return
        now = time.time()
        banned_until = now + 65.0
        match = re.search(r"banned until (\d{10,16})", body_text or "")
        if match:
            try:
                raw_ts = int(match.group(1))
                parsed_until = raw_ts / 1000.0 if raw_ts > 1e12 else float(raw_ts)
                if parsed_until > now:
                    banned_until = parsed_until + 2.0
            except Exception:
                pass
        elif headers and "retry-after" in headers:
            try:
                banned_until = now + max(10.0, float(headers["retry-after"]))
            except Exception:
                pass
        if banned_until > self._rest_banned_until:
            self._rest_banned_until = banned_until
            logger.warning(
                "[BinanceL2] REST rate-limit backoff active for %.0fs (HTTP %d)",
                max(0.0, banned_until - now),
                status_code,
            )

    def _is_rest_allowed(self) -> bool:
        return time.time() >= self._rest_banned_until

    def ensure_ws_book_stream(self, instrument: str) -> None:
        """Lazily launches background WebSocket order-book maintenance for `instrument`."""
        if os.getenv("TRUSTLEDGER_OFFLINE", "").strip() == "1":
            return
        sym = normalize_symbol(instrument)
        task = self._ws_tasks.get(sym)
        if task is not None and not task.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self._ws_tasks[sym] = loop.create_task(self._maintain_ws_book(sym))
        except RuntimeError:
            pass

    async def _fetch_seed_payload(self, sym: str, limit: int = 5000) -> Optional[dict]:
        """Single-shot REST snapshot seed guarded by global lock & 418/429 backoff."""
        if not self._is_rest_allowed():
            return None
        if self._rest_seed_lock is None:
            self._rest_seed_lock = asyncio.Lock()
        async with self._rest_seed_lock:
            if not self._is_rest_allowed():
                return None
            now_mono = time.monotonic()
            last_try = self._last_rest_attempt.get(sym, 0.0)
            if (now_mono - last_try) < 8.0:
                return None
            self._last_rest_attempt[sym] = now_mono
            try:
                client = self._get_http_client()
                res = await client.get(
                    f"{self.rest_base_url}/depth",
                    params={"symbol": sym, "limit": _snap_binance_limit(limit)},
                )
                if res.status_code == 200:
                    return res.json()
                self._handle_rate_limit_response(res.status_code, res.text, res.headers)
            except Exception as exc:
                logger.debug(f"[BinanceL2] Seed REST fetch failed for {sym}: {exc}")
        return None

    async def _maintain_ws_book(self, sym: str) -> None:
        """
        Maintains an exact live local order book for `sym` via Binance WS diff stream
        (`@depth@1000ms`) seeded once from REST (`limit=5000`). Falls back cleanly to
        `@depth20@1000ms` (0 REST weight) if REST is temporarily rate-limited.
        """
        try:
            import websockets
        except ImportError:
            return

        sym_lower = sym.lower()
        while True:
            # If REST seed is in cooldown, use zero-weight partial WS stream temporarily
            if not self._is_rest_allowed():
                partial_url = f"{self.ws_base_url}/{sym_lower}@depth20@1000ms"
                try:
                    async with websockets.connect(
                        partial_url, ping_interval=20, ping_timeout=10, open_timeout=6
                    ) as ws:
                        while True:
                            if self._is_rest_allowed():
                                break
                            try:
                                raw_msg = await asyncio.wait_for(ws.recv(), timeout=1.5)
                            except asyncio.TimeoutError:
                                continue
                            payload = json.loads(raw_msg)
                            bids_raw = payload.get("bids", [])
                            asks_raw = payload.get("asks", [])
                            if bids_raw and asks_raw:
                                self._ws_books[sym] = {
                                    "bids": {float(p): float(s) for p, s in bids_raw if float(s) > 0},
                                    "asks": {float(p): float(s) for p, s in asks_raw if float(s) > 0},
                                    "last_update_id": int(payload.get("lastUpdateId", 0)),
                                    "updated_ts": time.time(),
                                    "source": "binance_l2_ws20",
                                }
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    logger.debug(f"[BinanceL2] Partial WS fallback error for {sym}: {exc}")
                    await asyncio.sleep(3.0)
                continue

            diff_url = f"{self.ws_base_url}/{sym_lower}@depth@1000ms"
            try:
                async with websockets.connect(
                    diff_url,
                    ping_interval=20,
                    ping_timeout=10,
                    open_timeout=6,
                    max_size=4 * 1024 * 1024,
                ) as ws:
                    buffered: List[dict] = []
                    # Collect initial 1-2 diff frames while launching REST snapshot
                    first_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    buffered.append(json.loads(first_raw))

                    seed_task = asyncio.create_task(self._fetch_seed_payload(sym, limit=5000))
                    while not seed_task.done():
                        try:
                            frame = await asyncio.wait_for(ws.recv(), timeout=1.5)
                            buffered.append(json.loads(frame))
                            if len(buffered) > 60:
                                buffered = buffered[-60:]
                        except asyncio.TimeoutError:
                            continue

                    seed_payload = await seed_task
                    if not seed_payload or not seed_payload.get("bids") or not seed_payload.get("asks"):
                        await asyncio.sleep(2.0)
                        continue

                    last_uid = int(seed_payload.get("lastUpdateId", 0))
                    bids_map: Dict[float, float] = {
                        float(p): float(s)
                        for p, s in seed_payload.get("bids", [])
                        if float(s) > 0
                    }
                    asks_map: Dict[float, float] = {
                        float(p): float(s)
                        for p, s in seed_payload.get("asks", [])
                        if float(s) > 0
                    }

                    def _apply_diff(ev: dict) -> int:
                        for p_str, s_str in ev.get("b", []):
                            p = float(p_str)
                            s = float(s_str)
                            if s <= 0:
                                bids_map.pop(p, None)
                            else:
                                bids_map[p] = s
                        for p_str, s_str in ev.get("a", []):
                            p = float(p_str)
                            s = float(s_str)
                            if s <= 0:
                                asks_map.pop(p, None)
                            else:
                                asks_map[p] = s
                        return int(ev.get("u", 0))

                    # Sync buffered diffs onto initial snapshot
                    for ev in buffered:
                        u = int(ev.get("u", 0))
                        if u <= last_uid:
                            continue
                        last_uid = _apply_diff(ev)

                    self._ws_books[sym] = {
                        "bids": bids_map,
                        "asks": asks_map,
                        "last_update_id": last_uid,
                        "updated_ts": time.time(),
                        "source": "binance_l2_ws",
                    }

                    prune_counter = 0
                    async for raw_msg in ws:
                        ev = json.loads(raw_msg)
                        u = int(ev.get("u", 0))
                        big_u = int(ev.get("U", 0))
                        if u <= last_uid:
                            continue
                        if big_u > last_uid + 1:
                            # Continuity gap detected -> resync cleanly
                            logger.debug(
                                f"[BinanceL2] WS sequence gap for {sym} ({last_uid} -> {big_u}), resyncing"
                            )
                            break
                        last_uid = _apply_diff(ev)
                        prune_counter += 1
                        if prune_counter >= 30:
                            prune_counter = 0
                            if bids_map and asks_map:
                                bb_cur = max(bids_map.keys())
                                ba_cur = min(asks_map.keys())
                                mid_cur = (bb_cur + ba_cur) * 0.5
                                min_keep = mid_cur * 0.80
                                max_keep = mid_cur * 1.25
                                if len(bids_map) > 5500 or min(bids_map.keys()) < min_keep:
                                    top_b = sorted(
                                        ((k, v) for k, v in bids_map.items() if k >= min_keep),
                                        key=lambda kv: kv[0],
                                        reverse=True,
                                    )[:5500]
                                    bids_map.clear()
                                    bids_map.update(top_b)
                                if len(asks_map) > 5500 or max(asks_map.keys()) > max_keep:
                                    top_a = sorted(
                                        ((k, v) for k, v in asks_map.items() if k <= max_keep),
                                        key=lambda kv: kv[0],
                                        reverse=False,
                                    )[:5500]
                                    asks_map.clear()
                                    asks_map.update(top_a)

                        self._ws_books[sym] = {
                            "bids": bids_map,
                            "asks": asks_map,
                            "last_update_id": last_uid,
                            "updated_ts": time.time(),
                            "source": "binance_l2_ws",
                        }
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.debug(f"[BinanceL2] WS diff stream reconnecting for {sym}: {exc}")
                await asyncio.sleep(2.5)

    def _snapshot_from_ws_book(self, sym: str, max_age_s: float = 12.0) -> Optional[OrderBookSnapshot]:
        book = self._ws_books.get(sym)
        if not book:
            return None
        age = time.time() - float(book.get("updated_ts", 0.0))
        if age > max_age_s:
            return None
        bids_map = book.get("bids")
        asks_map = book.get("asks")
        if not bids_map or not asks_map:
            return None

        # Copy dicts safely before sorting
        bids = [
            OrderBookLevel(price=p, size=s)
            for p, s in sorted(list(bids_map.items()), key=lambda kv: kv[0], reverse=True)
            if p > 0 and s > 0
        ]
        asks = [
            OrderBookLevel(price=p, size=s)
            for p, s in sorted(list(asks_map.items()), key=lambda kv: kv[0], reverse=False)
            if p > 0 and s > 0
        ]
        if not bids or not asks:
            return None

        # Crossed book sanity check (drop crossed outliers if any)
        bb = bids[0].price
        ba = asks[0].price
        if bb >= ba:
            mid = (bb + ba) * 0.5
            bids = [lvl for lvl in bids if lvl.price <= mid]
            asks = [lvl for lvl in asks if lvl.price >= mid]
            if not bids or not asks:
                return None

        ts = datetime.fromtimestamp(float(book["updated_ts"]), tz=timezone.utc)
        return OrderBookSnapshot(
            instrument=sym,
            timestamp=ts,
            granularity=DataGranularity.L2_AGGREGATED_DEPTH,
            bids=bids,
            asks=asks,
            source=str(book.get("source", "binance_l2_ws")),
        )

    def get_depth(self, instrument: str, limit: int = 20) -> OrderBookSnapshot | None:
        """
        Synchronously fetch an order book depth snapshot via public REST (or live WS book).
        Falls back to last cached snapshot or synthetic simulation if network fails.
        """
        sym = normalize_symbol(instrument)
        ws_snap = self._snapshot_from_ws_book(sym, max_age_s=15.0)
        if ws_snap:
            lim = max(5, int(limit or 20))
            return OrderBookSnapshot(
                instrument=ws_snap.instrument,
                timestamp=ws_snap.timestamp,
                granularity=ws_snap.granularity,
                bids=ws_snap.bids[:lim],
                asks=ws_snap.asks[:lim],
                source=ws_snap.source,
            )

        if self._is_rest_allowed():
            url = f"{self.rest_base_url}/depth"
            params = {"symbol": sym, "limit": _snap_binance_limit(limit)}
            try:
                with httpx.Client(timeout=4.0) as client:
                    res = client.get(url, params=params)
                    if res.status_code == 200:
                        payload = res.json()
                        snapshot = self.parse_depth_payload(payload, sym)
                        lim = max(5, int(limit or 20))
                        snapshot.bids = snapshot.bids[:lim]
                        snapshot.asks = snapshot.asks[:lim]
                        self._last_snapshot[sym] = snapshot
                        return snapshot
                    self._handle_rate_limit_response(res.status_code, res.text, res.headers)
            except Exception as e:
                logger.warning(f"Failed to fetch live Binance depth for {sym}: {e}")

        if sym in self._last_snapshot:
            return self._last_snapshot[sym]

        return self._generate_synthetic_depth(sym, limit=min(limit, 100))

    async def get_depth_async(self, instrument: str, limit: int = 20) -> OrderBookSnapshot | None:
        """Asynchronously fetch an order book depth snapshot (prefers live WS book)."""
        sym = normalize_symbol(instrument)
        self.ensure_ws_book_stream(sym)
        ws_snap = self._snapshot_from_ws_book(sym, max_age_s=15.0)
        if ws_snap:
            lim = max(5, int(limit or 20))
            return OrderBookSnapshot(
                instrument=ws_snap.instrument,
                timestamp=ws_snap.timestamp,
                granularity=ws_snap.granularity,
                bids=ws_snap.bids[:lim],
                asks=ws_snap.asks[:lim],
                source=ws_snap.source,
            )

        if self._is_rest_allowed():
            url = f"{self.rest_base_url}/depth"
            params = {"symbol": sym, "limit": _snap_binance_limit(limit)}
            try:
                client = self._get_http_client()
                res = await client.get(url, params=params)
                if res.status_code == 200:
                    payload = res.json()
                    snapshot = self.parse_depth_payload(payload, sym)
                    lim = max(5, int(limit or 20))
                    snapshot.bids = snapshot.bids[:lim]
                    snapshot.asks = snapshot.asks[:lim]
                    self._last_snapshot[sym] = snapshot
                    return snapshot
                self._handle_rate_limit_response(res.status_code, res.text, res.headers)
            except Exception as e:
                logger.warning(f"Async Binance depth fetch failed for {sym}: {e}")

        if sym in self._last_snapshot:
            return self._last_snapshot[sym]

        return self._generate_synthetic_depth(sym, limit=min(limit, 100))

    async def get_heatmap_depth_async(
        self,
        instrument: str,
        limit: int = 5000,
        fine_levels: int = 0,
        bucket_levels: int = 160,
        cache_ttl_s: float = 1.5,
    ) -> OrderBookSnapshot | None:
        """
        Return a wide-corridor depth snapshot from the zero-weight live WS local
        order book (falling back cleanly to rate-guarded REST once if uninitialized)
        and condense it onto uniform heatmap grid buckets (`fine_levels=0` eliminates
        raw-tick-vs-bucket volume cliffs).
        """
        sym = normalize_symbol(instrument)
        self.ensure_ws_book_stream(sym)

        ws_snap = self._snapshot_from_ws_book(sym, max_age_s=15.0)
        if ws_snap:
            condensed = self.aggregate_snapshot_for_heatmap(
                ws_snap,
                fine_levels=fine_levels,
                bucket_levels=bucket_levels,
            )
            self._heatmap_cache[sym] = (time.monotonic(), condensed)
            self._last_snapshot[sym] = ws_snap
            return condensed

        now_mono = time.monotonic()
        cached = self._heatmap_cache.get(sym)
        if cached and (now_mono - cached[0]) < cache_ttl_s:
            return cached[1]

        ws_task = self._ws_tasks.get(sym)
        if ws_task is not None and not ws_task.done():
            # Let the dedicated WS maintainer perform the single REST seed cleanly
            # without lock contention or alternating Bybit/Binance flip-flops.
            return cached[1] if cached else None

        if not self._is_rest_allowed():
            return cached[1] if cached else None

        payload = await self._fetch_seed_payload(sym, limit=limit)
        if payload:
            raw_snap = self.parse_depth_payload(payload, sym)
            if raw_snap and raw_snap.bids and raw_snap.asks:
                condensed = self.aggregate_snapshot_for_heatmap(
                    raw_snap,
                    fine_levels=fine_levels,
                    bucket_levels=bucket_levels,
                )
                self._heatmap_cache[sym] = (now_mono, condensed)
                self._last_snapshot[sym] = raw_snap
                return condensed
        return None

    async def get_dom_and_heatmap_pair_async(
        self,
        instrument: str,
        dom_limit: int = 25,
        bucket_levels: int = 160,
    ) -> Tuple[Optional[OrderBookSnapshot], Optional[OrderBookSnapshot]]:
        """Returns exact touch DOM snapshot + uniform heatmap snapshot in <1ms from RAM."""
        sym = normalize_symbol(instrument)
        self.ensure_ws_book_stream(sym)
        ws_snap = self._snapshot_from_ws_book(sym, max_age_s=15.0)
        if ws_snap:
            dom_snap = OrderBookSnapshot(
                instrument=ws_snap.instrument,
                timestamp=ws_snap.timestamp,
                granularity=ws_snap.granularity,
                bids=ws_snap.bids[:dom_limit],
                asks=ws_snap.asks[:dom_limit],
                source=ws_snap.source,
            )
            hm_snap = self.aggregate_snapshot_for_heatmap(
                ws_snap,
                fine_levels=0,
                bucket_levels=bucket_levels,
            )
            return dom_snap, hm_snap

        hm_snap = await self.get_heatmap_depth_async(
            sym, limit=5000, fine_levels=0, bucket_levels=bucket_levels
        )
        raw_snap = self._last_snapshot.get(sym)
        if raw_snap and raw_snap.bids and raw_snap.asks:
            dom_snap = OrderBookSnapshot(
                instrument=raw_snap.instrument,
                timestamp=raw_snap.timestamp,
                granularity=raw_snap.granularity,
                bids=raw_snap.bids[:dom_limit],
                asks=raw_snap.asks[:dom_limit],
                source=raw_snap.source,
            )
            return dom_snap, hm_snap
        return hm_snap, hm_snap

    @classmethod
    def aggregate_snapshot_for_heatmap(
        cls,
        snapshot: OrderBookSnapshot,
        fine_levels: int = 25,
        bucket_levels: int = 95,
    ) -> OrderBookSnapshot:
        """
        Aggregate wide order book corridors onto a continuous inner price grid
        (`_inner_heatmap_step`: e.g. $5 on BTC, $1 on ETH/PAXG) for the near-price
        visible zone (~+-0.75% of mid), plus coarser outer wall buckets beyond.
        When `fine_levels=0`, ALL levels from touch outward share uniform bin widths
        with zero touch-vs-tail density cliffs.
        """
        bids = snapshot.bids or []
        asks = snapshot.asks or []
        if len(bids) <= max(fine_levels, 10) + 5 and len(asks) <= max(fine_levels, 10) + 5:
            return snapshot
        if fine_levels == 0 and len(bids) <= 35 and len(asks) <= 35:
            return snapshot

        bb = bids[0].price if bids else 0.0
        ba = asks[0].price if asks else 0.0
        mid = (bb + ba) / 2.0 if (bb > 0 and ba > 0) else (bb or ba or 1.0)

        inner_step = _inner_heatmap_step(mid)
        mid_step = _mid_heatmap_step(inner_step, mid)
        # Clamp extreme far-OTM dust (e.g. $32k/$120k on BTC) to +-6% corridor so
        # intraday outer buckets stay crisp ($20 / $100) instead of collapsing into $2,000 gaps.
        max_corridor = max(mid * 0.06, inner_step * 40.0)
        in_bids = [lvl.price for lvl in bids if abs(mid - lvl.price) <= max_corridor]
        in_asks = [lvl.price for lvl in asks if abs(lvl.price - mid) <= max_corridor]
        min_bid_p = min(in_bids) if in_bids else max(0.0, mid - max_corridor)
        max_ask_p = max(in_asks) if in_asks else (mid + max_corridor)
        half_span = min(max_corridor, max(abs(mid - min_bid_p), abs(max_ask_p - mid), mid * 0.005))

        # 3-Zone seamless grid: ~55% inner ($5), ~30% mid-corridor ($20), ~15% outer ($100)
        inner_cap = max(12, int(bucket_levels * 0.55))
        mid_cap = max(10, int(bucket_levels * 0.30))
        outer_cap = max(6, bucket_levels - inner_cap - mid_cap - 4)
        inner_half_span = min(half_span, inner_step * inner_cap)
        mid_half_span = min(half_span, inner_half_span + mid_step * mid_cap)
        rem_span = max(mid_step * 2.0, half_span - mid_half_span)
        outer_step = max(
            mid_step * 2.0,
            _nice_bucket_step(rem_span, max(4, int(outer_cap * 0.72)), mid),
        )

        def _zone_step(dist: float) -> float:
            if dist <= inner_half_span:
                return inner_step
            if dist <= mid_half_span:
                return mid_step
            return outer_step

        def _condense_side(levels: List[OrderBookLevel], descending: bool) -> List[OrderBookLevel]:
            head = list(levels[:fine_levels]) if fine_levels > 0 else []
            tail = levels[fine_levels:] if fine_levels > 0 else levels
            if not tail:
                return head

            buckets: Dict[float, float] = {}
            head_prices = {lvl.price for lvl in head}
            for lvl in tail:
                dist = abs(lvl.price - mid)
                if dist > max_corridor:
                    continue
                step = _zone_step(dist)
                bp = round(round(lvl.price / step) * step, 5)
                if bp <= 0:
                    continue
                if bp in head_prices:
                    # Merge into exact head level without creating duplicate price
                    continue
                buckets[bp] = buckets.get(bp, 0.0) + lvl.size

            # Ensure inner head collision didn't drop volume from tail
            if head:
                head_map: Dict[float, OrderBookLevel] = {lvl.price: lvl for lvl in head}
                for lvl in tail:
                    dist = abs(lvl.price - mid)
                    if dist > max_corridor:
                        continue
                    step = _zone_step(dist)
                    bp = round(round(lvl.price / step) * step, 5)
                    if bp in head_map:
                        h = head_map[bp]
                        head_map[bp] = OrderBookLevel(
                            price=h.price,
                            size=round(h.size + lvl.size, 4),
                            order_count=h.order_count,
                        )
                head = sorted(head_map.values(), key=lambda x: x.price, reverse=descending)

            tail_levels = [
                OrderBookLevel(price=p, size=round(sz, 4), order_count=1)
                for p, sz in sorted(buckets.items(), key=lambda x: x[0], reverse=descending)
            ]
            return head + tail_levels[:bucket_levels]

        return OrderBookSnapshot(
            instrument=snapshot.instrument,
            timestamp=snapshot.timestamp,
            granularity=snapshot.granularity,
            bids=_condense_side(bids, descending=True),
            asks=_condense_side(asks, descending=False),
            source=snapshot.source,
            spread=snapshot.spread,
            microprice=snapshot.microprice,
            obi=snapshot.obi,
        )

    @classmethod
    def parse_depth_payload(cls, payload: dict, instrument: str) -> OrderBookSnapshot:
        """
        Parse raw Binance depth JSON:
        {"lastUpdateId": 12345, "bids": [["90000.00", "1.5"], ...], "asks": [["90000.50", "2.1"], ...]}
        """
        raw_bids = payload.get("bids", [])
        raw_asks = payload.get("asks", [])

        bids = [
            OrderBookLevel(price=float(item[0]), size=float(item[1]))
            for item in raw_bids
            if float(item[1]) > 0
        ]
        asks = [
            OrderBookLevel(price=float(item[0]), size=float(item[1]))
            for item in raw_asks
            if float(item[1]) > 0
        ]

        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price, reverse=False)

        ts = datetime.now(timezone.utc)
        if "E" in payload:
            ts = datetime.fromtimestamp(payload["E"] / 1000.0, tz=timezone.utc)

        return OrderBookSnapshot(
            instrument=instrument,
            timestamp=ts,
            granularity=DataGranularity.L2_AGGREGATED_DEPTH,
            bids=bids,
            asks=asks,
            source="binance_l2",
        )

    @classmethod
    def compute_microstructure_metrics(cls, snapshot: OrderBookSnapshot) -> Dict[str, Any]:
        """Compute microstructure diagnostics and cumulative depth ladder."""
        best_bid = snapshot.best_bid()
        best_ask = snapshot.best_ask()

        bb_price = best_bid.price if best_bid else 0.0
        ba_price = best_ask.price if best_ask else 0.0
        bb_size = best_bid.size if best_bid else 0.0
        ba_size = best_ask.size if best_ask else 0.0

        spread = max(0.0, ba_price - bb_price) if (best_bid and best_ask) else 0.0
        mid_price = (ba_price + bb_price) / 2.0 if (best_bid and best_ask) else (bb_price or ba_price)
        spread_bps = (spread / mid_price * 10_000.0) if mid_price > 0 else 0.0

        denom_top = bb_size + ba_size
        if denom_top > 0 and bb_price > 0 and ba_price > 0:
            microprice = (bb_size * ba_price + ba_size * bb_price) / denom_top
        else:
            microprice = mid_price

        total_bid_depth = sum(lvl.size for lvl in snapshot.bids)
        total_ask_depth = sum(lvl.size for lvl in snapshot.asks)

        total_depth = total_bid_depth + total_ask_depth
        obi = (total_bid_depth - total_ask_depth) / total_depth if total_depth > 0 else 0.0

        top5_bids = sum(lvl.size for lvl in snapshot.bids[:5])
        top5_asks = sum(lvl.size for lvl in snapshot.asks[:5])
        top5_total = top5_bids + top5_asks
        obi_top5 = (top5_bids - top5_asks) / top5_total if top5_total > 0 else 0.0

        bids_cum = []
        running_bid = 0.0
        max_cum = max(total_bid_depth, total_ask_depth, 0.0001)
        for lvl in snapshot.bids:
            running_bid += lvl.size
            bids_cum.append({
                "price": lvl.price,
                "size": lvl.size,
                "cum_size": round(running_bid, 4),
                "cum_pct": min(100.0, round((running_bid / max_cum) * 100.0, 1)),
            })

        asks_cum = []
        running_ask = 0.0
        for lvl in snapshot.asks:
            running_ask += lvl.size
            asks_cum.append({
                "price": lvl.price,
                "size": lvl.size,
                "cum_size": round(running_ask, 4),
                "cum_pct": min(100.0, round((running_ask / max_cum) * 100.0, 1)),
            })

        return {
            "instrument": snapshot.instrument,
            "timestamp": snapshot.timestamp.isoformat(),
            "best_bid": bb_price,
            "best_ask": ba_price,
            "mid_price": round(mid_price, 4),
            "microprice": round(microprice, 4),
            "spread": round(spread, 4),
            "spread_bps": round(spread_bps, 2),
            "total_bid_depth": round(total_bid_depth, 4),
            "total_ask_depth": round(total_ask_depth, 4),
            "order_book_imbalance": round(obi, 4),
            "obi_top5": round(obi_top5, 4),
            "bids": bids_cum,
            "asks": asks_cum,
            "granularity": snapshot.granularity.value,
            "source": snapshot.source,
        }

    async def stream_depth_ws(
        self, instrument: str, depth: int = 20, speed: str = "100ms"
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Connect to Binance WebSocket partial depth stream."""
        import websockets
        sym = normalize_symbol(instrument).lower()
        ws_url = f"{self.ws_base_url}/{sym}@depth{depth}@{speed}"

        logger.info(f"Connecting to Binance Level 2 WS: {ws_url}")
        try:
            async with websockets.connect(ws_url, ping_interval=20, ping_timeout=10) as ws:
                async for msg in ws:
                    try:
                        payload = json.loads(msg)
                        snapshot = self.parse_depth_payload(payload, instrument.upper())
                        self._last_snapshot[normalize_symbol(instrument)] = snapshot
                        metrics = self.compute_microstructure_metrics(snapshot)
                        yield metrics
                    except Exception as parse_err:
                        logger.debug(f"Error parsing Binance L2 stream frame: {parse_err}")
        except Exception as ws_err:
            logger.warning(f"Binance Level 2 WS connection closed for {sym}: {ws_err}")
            snap = self.get_depth(instrument, limit=depth)
            if snap:
                yield self.compute_microstructure_metrics(snap)

    def _generate_synthetic_depth(self, symbol: str, limit: int = 20) -> OrderBookSnapshot:
        """Generate synthetic Level 2 order book for offline unit tests."""
        base_prices = {
            "BTCUSDT": 92500.0,
            "ETHUSDT": 2650.0,
            "SOLUSDT": 185.0,
            "BNBUSDT": 590.0,
            "PAXGUSDT": 2650.0,
            "XAUUSD": 2650.0,
        }
        center = base_prices.get(symbol, 100.0)
        tick_size = center * 0.0001
        step = round(tick_size, 2) if center > 10 else 0.01

        bids = []
        asks = []
        import random
        rng = random.Random(abs(hash(symbol)) % 100000)

        for i in range(1, limit + 1):
            bid_p = round(center - (i * step), 2)
            bid_s = round(rng.uniform(0.5, 5.0) * (1.0 + i * 0.1), 4)
            bids.append(OrderBookLevel(price=bid_p, size=bid_s))

            ask_p = round(center + (i * step), 2)
            ask_s = round(rng.uniform(0.5, 5.0) * (1.0 + i * 0.1), 4)
            asks.append(OrderBookLevel(price=ask_p, size=ask_s))

        return OrderBookSnapshot(
            instrument=symbol,
            timestamp=datetime.now(timezone.utc),
            granularity=DataGranularity.L2_AGGREGATED_DEPTH,
            bids=bids,
            asks=asks,
            source="binance_l2_simulated",
        )

    def get_historical(self, instrument: str, start: datetime, end: datetime) -> List[Tick]:
        return []

    def stream_live(self, instrument: str):
        raise NotImplementedError("Use stream_depth_ws for real-time Level 2 streaming.")
