"""
Layer 1 — Binance Level 2 Order Book & Depth of Market Provider
SRS refs: FR-1, FR-12, NFR-6

Provides Level 2 aggregated market depth, real-time order book snapshots,
and microstructural telemetry (Order Book Imbalance, microprice, spread)
using Binance's zero-credential public REST and WebSocket endpoints.
"""

from datetime import datetime, timezone
import json
import logging
from typing import Any, AsyncGenerator, Dict, List, Optional
import httpx

from ..schema import DataGranularity, OrderBookLevel, OrderBookSnapshot, Tick
from .base import MarketDataProvider

logger = logging.getLogger(__name__)


def normalize_symbol(instrument: str) -> str:
    """Normalize trading instrument names like 'BTCUSD.m', 'BTC/USDT', 'BTC-USDT' to 'BTCUSDT'."""
    sym = instrument.upper().replace("/", "").replace("-", "").replace("_", "").strip()
    # Strip broker suffixes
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
    Provides snapshot retrieval via REST and streaming via WebSocket.
    """

    name: str = "binance_l2"

    def __init__(self, rest_base_url: str = "https://api.binance.com/api/v3",
                 ws_base_url: str = "wss://stream.binance.com:9443/ws"):
        self.rest_base_url = rest_base_url.rstrip("/")
        self.ws_base_url = ws_base_url.rstrip("/")
        self._last_snapshot: Dict[str, OrderBookSnapshot] = {}

    def get_depth(self, instrument: str, limit: int = 20) -> OrderBookSnapshot | None:
        """
        Synchronously fetch an order book depth snapshot via public REST.
        Falls back to last cached snapshot or synthetic simulation if network fails.
        """
        sym = normalize_symbol(instrument)
        url = f"{self.rest_base_url}/depth"
        params = {"symbol": sym, "limit": min(max(limit, 5), 100)}

        try:
            with httpx.Client(timeout=4.0) as client:
                res = client.get(url, params=params)
                if res.status_code == 200:
                    payload = res.json()
                    snapshot = self.parse_depth_payload(payload, sym)
                    self._last_snapshot[sym] = snapshot
                    return snapshot
                else:
                    logger.warning(f"Binance depth returned status {res.status_code}: {res.text}")
        except Exception as e:
            logger.warning(f"Failed to fetch live Binance depth for {sym}: {e}")

        # Return cached snapshot if available
        if sym in self._last_snapshot:
            return self._last_snapshot[sym]

        # In offline/sandbox test mode, return a realistic synthetic L2 snapshot
        return self._generate_synthetic_depth(sym, limit=limit)

    async def get_depth_async(self, instrument: str, limit: int = 20) -> OrderBookSnapshot | None:
        """Asynchronously fetch an order book depth snapshot."""
        sym = normalize_symbol(instrument)
        url = f"{self.rest_base_url}/depth"
        params = {"symbol": sym, "limit": min(max(limit, 5), 100)}

        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                res = await client.get(url, params=params)
                if res.status_code == 200:
                    payload = res.json()
                    snapshot = self.parse_depth_payload(payload, sym)
                    self._last_snapshot[sym] = snapshot
                    return snapshot
        except Exception as e:
            logger.warning(f"Async Binance depth fetch failed for {sym}: {e}")

        if sym in self._last_snapshot:
            return self._last_snapshot[sym]

        return self._generate_synthetic_depth(sym, limit=limit)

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

        # Ensure correct sorting: bids descending, asks ascending
        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price, reverse=False)

        # Extract timestamp if available, else current UTC
        ts = datetime.now(timezone.utc)
        if "E" in payload:  # WebSocket event timestamp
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
        """
        Compute microstructure diagnostics:
        - Best Bid / Best Ask
        - Absolute Spread and Spread in Basis Points
        - Simple Mid-Price and Volume-Weighted Microprice
        - Order Book Imbalance (OBI) in [-1.0, +1.0]
        - Cumulative depth ladder for UI rendering
        """
        best_bid = snapshot.best_bid()
        best_ask = snapshot.best_ask()

        bb_price = best_bid.price if best_bid else 0.0
        ba_price = best_ask.price if best_ask else 0.0
        bb_size = best_bid.size if best_bid else 0.0
        ba_size = best_ask.size if best_ask else 0.0

        spread = max(0.0, ba_price - bb_price) if (best_bid and best_ask) else 0.0
        mid_price = (ba_price + bb_price) / 2.0 if (best_bid and best_ask) else (bb_price or ba_price)
        spread_bps = (spread / mid_price * 10_000.0) if mid_price > 0 else 0.0

        # Microprice (Volume-weighted top of book price)
        denom_top = bb_size + ba_size
        if denom_top > 0 and bb_price > 0 and ba_price > 0:
            microprice = (bb_size * ba_price + ba_size * bb_price) / denom_top
        else:
            microprice = mid_price

        # Cumulative depth calculation
        total_bid_depth = sum(lvl.size for lvl in snapshot.bids)
        total_ask_depth = sum(lvl.size for lvl in snapshot.asks)

        # Order Book Imbalance (OBI) across entire snapshot depth
        total_depth = total_bid_depth + total_ask_depth
        obi = (total_bid_depth - total_ask_depth) / total_depth if total_depth > 0 else 0.0

        # Top-5 level OBI
        top5_bids = sum(lvl.size for lvl in snapshot.bids[:5])
        top5_asks = sum(lvl.size for lvl in snapshot.asks[:5])
        top5_total = top5_bids + top5_asks
        obi_top5 = (top5_bids - top5_asks) / top5_total if top5_total > 0 else 0.0

        # Format cumulative levels for visual ladder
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
        """
        Connect to Binance WebSocket depth stream:
        wss://stream.binance.com:9443/ws/<symbol>@depth<depth>@<speed>
        Yields computed microstructure metrics dictionaries continuously.
        """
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
            # Yield cached/synthetic fallback so consumers don't abruptly terminate
            snap = self.get_depth(instrument, limit=depth)
            if snap:
                yield self.compute_microstructure_metrics(snap)

    def _generate_synthetic_depth(self, symbol: str, limit: int = 20) -> OrderBookSnapshot:
        """Generate high-fidelity synthetic Level 2 order book for testing/offline scenarios."""
        base_prices = {
            "BTCUSDT": 92500.0,
            "ETHUSDT": 2650.0,
            "SOLUSDT": 185.0,
            "BNBUSDT": 590.0,
            "XAUUSD": 2650.0,
        }
        center = base_prices.get(symbol, 100.0)
        tick_size = center * 0.0001
        step = round(tick_size, 2) if center > 10 else 0.01

        bids = []
        asks = []
        import random
        # Seed deterministic values based on symbol for consistent test baselines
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

    # Base class stubs
    def get_historical(self, instrument: str, start: datetime, end: datetime) -> List[Tick]:
        return []

    def stream_live(self, instrument: str):
        raise NotImplementedError("Use stream_depth_ws for real-time Level 2 streaming.")

