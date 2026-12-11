"""
Layer 1 — Bybit Centralized Level 2 Order Book & Depth of Market Provider
SRS refs: FR-1, FR-12, NFR-6

Provides 100% centralized Level 2 aggregated market depth, real-time order book
snapshots, and Time & Sales trade prints (aggressor side, volume, execution time)
using Bybit's public zero-key v5 REST endpoints with connection pooling and
micro-TTL caching to prevent TLS socket exhaustion.
"""

from datetime import datetime, timezone
import logging
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
import httpx

from ..schema import DataGranularity, OrderBookLevel, OrderBookSnapshot, Tick
from .base import MarketDataProvider
from ..circuit_breaker import CircuitBreaker

logger = logging.getLogger(__name__)


def normalize_crypto_symbol(instrument: str) -> str:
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


class BybitLevel2Provider(MarketDataProvider):
    """
    Public zero-key Bybit Centralized Level 2 Depth of Market and Tape Provider.
    Supplies real centralized limit order book ladders and Time & Sales trades.
    """

    name: str = "bybit_l2"

    def __init__(self, rest_base_url: str = "https://api.bybit.com/v5"):
        self.rest_base_url = rest_base_url.rstrip("/")
        self._last_snapshot: Dict[str, OrderBookSnapshot] = {}
        self._depth_cache: Dict[str, Tuple[float, int, OrderBookSnapshot]] = {}
        self._trades_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self._http_client: Optional[httpx.AsyncClient] = None
        self.circuit_breaker = CircuitBreaker("bybit_l2", failure_threshold=5, recovery_timeout=20.0)

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=3.5,
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=6),
            )
        return self._http_client

    def get_circuit_status(self) -> dict:
        return self.circuit_breaker.get_status()

    def get_depth(self, instrument: str, limit: int = 25) -> OrderBookSnapshot | None:
        """Synchronously fetch order book depth snapshot via Bybit v5 REST."""
        sym = normalize_crypto_symbol(instrument)
        url = f"{self.rest_base_url}/market/orderbook"
        params = {"category": "spot", "symbol": sym, "limit": min(max(limit, 5), 200)}

        try:
            with httpx.Client(timeout=3.0) as client:
                res = client.get(url, params=params)
                if res.status_code == 200:
                    payload = res.json()
                    if payload.get("retCode") == 0:
                        snapshot = self.parse_depth_payload(payload.get("result", {}), sym)
                        self._last_snapshot[sym] = snapshot
                        self.circuit_breaker.record_success()
                        return snapshot
                self.circuit_breaker.record_failure()
        except Exception as e:
            self.circuit_breaker.record_failure()
            logger.warning(f"Failed to fetch live Bybit depth for {sym}: {e}")

        return self._last_snapshot.get(sym) or self._generate_synthetic_depth(sym, limit=min(limit, 50))

    async def get_depth_async(
        self,
        instrument: str,
        limit: int = 25,
        allow_synthetic: bool = True,
        cache_ttl_s: float = 0.8,
    ) -> OrderBookSnapshot | None:
        """Asynchronously fetch order book depth snapshot via Bybit v5 REST."""
        sym = normalize_crypto_symbol(instrument)
        req_limit = min(max(limit, 5), 200)
        now_mono = time.monotonic()
        cached = self._depth_cache.get(sym)
        if cached and (now_mono - cached[0]) < cache_ttl_s and cached[1] >= req_limit:
            return cached[2]

        url = f"{self.rest_base_url}/market/orderbook"
        params = {"category": "spot", "symbol": sym, "limit": req_limit}

        try:
            client = self._get_http_client()
            res = await client.get(url, params=params)
            if res.status_code == 200:
                payload = res.json()
                if payload.get("retCode") == 0:
                    snapshot = self.parse_depth_payload(payload.get("result", {}), sym)
                    self._last_snapshot[sym] = snapshot
                    self._depth_cache[sym] = (now_mono, req_limit, snapshot)
                    self.circuit_breaker.record_success()
                    return snapshot
            self.circuit_breaker.record_failure()
        except Exception as e:
            self.circuit_breaker.record_failure()
            logger.debug(f"Async Bybit depth fetch failed for {sym}: {e}")

        if sym in self._last_snapshot:
            return self._last_snapshot[sym]
        if allow_synthetic:
            return self._generate_synthetic_depth(sym, limit=min(limit, 50))
        return None

    def get_recent_trades(self, instrument: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Synchronously fetch recent trades (Time & Sales) for volume bubbles."""
        sym = normalize_crypto_symbol(instrument)
        url = f"{self.rest_base_url}/market/recent-trade"
        params = {"category": "spot", "symbol": sym, "limit": min(max(limit, 5), 60)}

        try:
            with httpx.Client(timeout=3.0) as client:
                res = client.get(url, params=params)
                if res.status_code == 200:
                    payload = res.json()
                    if payload.get("retCode") == 0:
                        raw_list = payload.get("result", {}).get("list", [])
                        trades = []
                        for t in raw_list:
                            trades.append({
                                "price": float(t.get("price", 0.0)),
                                "size": float(t.get("size", 0.0)),
                                "side": t.get("side", "Buy").upper(),
                                "timestamp": int(t.get("time", 0)),
                                "is_block": bool(t.get("isBlockTrade", False)),
                            })
                        return trades
        except Exception as e:
            logger.warning(f"Failed to fetch Bybit trades for {sym}: {e}")
        return []

    async def get_recent_trades_async(
        self,
        instrument: str,
        limit: int = 50,
        cache_ttl_s: float = 0.45,
    ) -> List[Dict[str, Any]]:
        """Asynchronously fetch recent trades (Time & Sales) with pooled HTTP + micro-cache."""
        sym = normalize_crypto_symbol(instrument)
        now_mono = time.monotonic()
        cached = self._trades_cache.get(sym)
        if cached and (now_mono - cached[0]) < cache_ttl_s:
            return cached[1]

        url = f"{self.rest_base_url}/market/recent-trade"
        params = {"category": "spot", "symbol": sym, "limit": min(max(limit, 5), 60)}

        try:
            client = self._get_http_client()
            res = await client.get(url, params=params)
            if res.status_code == 200:
                payload = res.json()
                if payload.get("retCode") == 0:
                    raw_list = payload.get("result", {}).get("list", [])
                    trades = []
                    for t in raw_list:
                        trades.append({
                            "price": float(t.get("price", 0.0)),
                            "size": float(t.get("size", 0.0)),
                            "side": t.get("side", "Buy").upper(),
                            "timestamp": int(t.get("time", 0)),
                            "is_block": bool(t.get("isBlockTrade", False)),
                        })
                    self._trades_cache[sym] = (now_mono, trades)
                    return trades
        except Exception as e:
            logger.debug(f"Async Bybit trades fetch failed for {sym}: {e}")
        return cached[1] if cached else []

    async def stream_depth_ws(
        self, instrument: str, depth: int = 20, speed: str = "100ms"
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Continuously yields computed microstructure metrics dictionaries."""
        import asyncio
        interval = 0.25 if speed == "100ms" else 0.5
        while True:
            try:
                snapshot = await self.get_depth_async(instrument, limit=depth)
                if snapshot:
                    yield self.compute_microstructure_metrics(snapshot)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Error streaming Bybit depth for {instrument}: {e}")
            await asyncio.sleep(interval)

    @classmethod
    def parse_depth_payload(cls, result: dict, instrument: str) -> OrderBookSnapshot:
        """
        Parse raw Bybit v5 depth result:
        {"s": "BTCUSDT", "b": [["82800.5", "1.5"], ...], "a": [["82801.0", "2.1"], ...]}
        """
        raw_bids = result.get("b", [])
        raw_asks = result.get("a", [])

        bids: List[OrderBookLevel] = []
        for row in raw_bids:
            try:
                bids.append(OrderBookLevel(price=float(row[0]), size=float(row[1]), order_count=1))
            except (ValueError, IndexError):
                continue

        asks: List[OrderBookLevel] = []
        for row in raw_asks:
            try:
                asks.append(OrderBookLevel(price=float(row[0]), size=float(row[1]), order_count=1))
            except (ValueError, IndexError):
                continue

        best_bid = bids[0].price if bids else 0.0
        best_ask = asks[0].price if asks else 0.0
        spread = round(max(0.0, best_ask - best_bid), 5)
        microprice = round((best_bid + best_ask) / 2.0, 5) if (best_bid and best_ask) else best_bid

        bid_vol = sum(b.size for b in bids[:10])
        ask_vol = sum(a.size for a in asks[:10])
        denom = bid_vol + ask_vol
        obi = round((bid_vol - ask_vol) / denom, 4) if denom > 0 else 0.0

        return OrderBookSnapshot(
            instrument=instrument,
            timestamp=datetime.now(timezone.utc),
            granularity=DataGranularity.L2_AGGREGATED_DEPTH,
            bids=bids,
            asks=asks,
            source="bybit_l2",
            spread=spread,
            microprice=microprice,
            obi=obi,
        )

    @classmethod
    def compute_microstructure_metrics(cls, snapshot: OrderBookSnapshot) -> dict:
        """Compute top-of-book metrics, cumulative depth percentage, and OBI."""
        if not snapshot.bids or not snapshot.asks:
            return {}

        best_bid = float(snapshot.bids[0].price)
        best_ask = float(snapshot.asks[0].price)
        spread = round(max(0.0, best_ask - best_bid), 5)
        mid = (best_bid + best_ask) / 2.0
        spread_bps = round((spread / mid) * 10000, 2) if mid > 0 else 0.0

        total_bid_size = sum(b.size for b in snapshot.bids)
        total_ask_size = sum(a.size for a in snapshot.asks)

        bids_out = []
        cum_bid = 0.0
        for b in snapshot.bids:
            cum_bid += b.size
            bids_out.append({
                "price": b.price,
                "size": b.size,
                "cum_size": round(cum_bid, 4),
                "cum_pct": round((cum_bid / total_bid_size) * 100, 1) if total_bid_size > 0 else 0.0,
            })

        asks_out = []
        cum_ask = 0.0
        for a in snapshot.asks:
            cum_ask += a.size
            asks_out.append({
                "price": a.price,
                "size": a.size,
                "cum_size": round(cum_ask, 4),
                "cum_pct": round((cum_ask / total_ask_size) * 100, 1) if total_ask_size > 0 else 0.0,
            })

        denom = total_bid_size + total_ask_size
        obi = round((total_bid_size - total_ask_size) / denom, 4) if denom > 0 else 0.0

        top5_bid = sum(b.size for b in snapshot.bids[:5])
        top5_ask = sum(a.size for a in snapshot.asks[:5])
        top5_denom = top5_bid + top5_ask
        obi_top5 = round((top5_bid - top5_ask) / top5_denom, 4) if top5_denom > 0 else 0.0

        return {
            "instrument": snapshot.instrument,
            "timestamp": snapshot.timestamp.isoformat(),
            "best_bid": best_bid,
            "best_ask": best_ask,
            "mid_price": round(mid, 5),
            "microprice": snapshot.microprice,
            "spread": spread,
            "spread_bps": spread_bps,
            "total_bid_depth": round(total_bid_size, 4),
            "total_ask_depth": round(total_ask_size, 4),
            "order_book_imbalance": obi,
            "obi_top5": obi_top5,
            "bids": bids_out,
            "asks": asks_out,
            "granularity": "L2",
            "source": snapshot.source,
        }

    def _generate_synthetic_depth(self, instrument: str, limit: int = 20) -> OrderBookSnapshot:
        """Synthetic fallback when offline."""
        mid = 82800.0 if "BTC" in instrument else (2700.0 if "ETH" in instrument else 1.0850)
        step = 0.5 if "BTC" in instrument else (0.1 if "ETH" in instrument else 0.0001)
        bids = [OrderBookLevel(price=round(mid - (i * step), 2), size=float(1.0 + i * 0.2), order_count=1) for i in range(1, limit + 1)]
        asks = [OrderBookLevel(price=round(mid + (i * step), 2), size=float(0.9 + i * 0.2), order_count=1) for i in range(1, limit + 1)]
        return OrderBookSnapshot(
            instrument=instrument,
            timestamp=datetime.now(timezone.utc),
            granularity=DataGranularity.L2_AGGREGATED_DEPTH,
            bids=bids,
            asks=asks,
            source="synthetic_bybit",
            spread=step,
            microprice=mid,
            obi=0.05,
        )

    def get_historical(self, instrument: str, start: datetime, end: datetime) -> List[Tick]:
        """Historical tick download not supported via L2 snapshot provider; use api/history."""
        return []

    def stream_live(self, instrument: str):
        raise NotImplementedError("Use stream_depth_ws for real-time Level 2 streaming.")
