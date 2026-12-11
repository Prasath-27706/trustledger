"""
Layer 1 — Server-Side Real-Time Bar & Footprint Aggregator
SRS refs: FR-1, FR-12, NFR-6, NFR-10 (Host RAM < 8GB constraint)

Aggregates real-time ticks (cTrader FIX quote-delta/book-depletion, Bybit matched trades,
MT5 ticks) into canonical UTC-aligned 1m OHLCV bars with sparse price-rung footprints
(`{bucket_key: {"bid": float, "ask": float}}`).

Persists bounded recent bars+footprints per symbol to JSONL under `data/cache/bars/`
so browser refreshes and timeframe switches always recover identical forming-candle
and historical session footprint values instead of reverting to synthetic bell curves.
"""

from __future__ import annotations

from collections import deque
import copy
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
import time
from typing import Any, Deque, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_MAX_BARS = 2000
DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024
DEFAULT_BARS_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "bars"

TF_MS_MAP: Dict[str, int] = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
    "d": 86_400_000,
}


def normalize_bar_symbol(symbol: str) -> str:
    """Canonical symbol key matching DepthRecorder without aliasing XAUUSD to crypto."""
    s = (symbol or "").upper().replace("/", "").replace("-", "").replace("_", "").strip()
    for suffix in [".M", ".STD", ".PRO", ".ECN", ".RAW", ".C", "#", "!"]:
        if s.endswith(suffix):
            s = s[:-len(suffix)]
            break
    if s in ("GOLD", "XAU"):
        return "XAUUSD"
    if s in ("BTC", "BTCUSD", "BTCUSDT"):
        return "BTCUSDT"
    if s in ("ETH", "ETHUSD", "ETHUSDT"):
        return "ETHUSDT"
    if s in ("SOL", "SOLUSD", "SOLUSDT"):
        return "SOLUSDT"
    if s in ("EUR", "EURUSD"):
        return "EURUSD"
    return s


def parse_timestamp_ms(ts: Any) -> int:
    """Parse bar/tick timestamp cleanly as UTC epoch milliseconds."""
    if ts is None:
        return 0
    if isinstance(ts, (int, float)):
        val = float(ts)
        return int(val * 1000) if val < 1e11 else int(val)
    s = str(ts).strip()
    if not s:
        return 0
    if s.isdigit():
        val = int(s)
        return val * 1000 if val < 1e11 else val
    iso = s.replace(" ", "T")
    if iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"
    elif "+" not in iso and "-" not in iso[10:]:
        iso = iso + "+00:00"
    try:
        return int(datetime.fromisoformat(iso).timestamp() * 1000)
    except ValueError:
        return 0


def get_footprint_rung_step(symbol: str, price: float) -> float:
    """Matches OrderFlowChart._getFootprintRungStep price quantization."""
    sym = (symbol or "").upper()
    if "BTC" in sym or price >= 20000:
        return 5.0
    if "ETH" in sym or (1500 <= price < 20000):
        return 1.0
    if 10 <= price < 1500:
        return 0.10
    if "JPY" in sym:
        return 0.02
    return 0.0001


def to_footprint_bucket(price: float, step: float) -> str:
    """Matches OrderFlowChart._toFootprintBucket string bucket formatting."""
    s = step if step > 0 else 0.0001
    rounded = round(price / s) * s
    if price >= 1000:
        decimals = 0 if s >= 1 else 2
    elif price >= 1:
        decimals = 4
    else:
        decimals = 5
    return f"{rounded:.{decimals}f}"


def timeframe_to_ms(timeframe: str) -> int:
    tf = (timeframe or "1m").strip().lower()
    return TF_MS_MAP.get(tf, 60_000)


class BarFootprintAggregator:
    """
    Thread-safe live tick -> 1m bar + footprint aggregator with bounded RAM/disk state.
    """

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        max_bars_per_symbol: int = DEFAULT_MAX_BARS,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        flush_interval_s: float = 2.0,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_BARS_CACHE_DIR
        self.max_bars = max_bars_per_symbol
        self.max_file_bytes = max_file_bytes
        self.flush_interval_s = flush_interval_s
        self._lock = threading.RLock()

        # {norm_sym: deque([bar_dict, ...])} kept chronologically sorted by timestamp_ms
        self._bars: Dict[str, Deque[Dict[str, Any]]] = {}
        self._dirty: set[str] = set()
        self._last_flush_s: Dict[str, float] = {}

        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.warning("[BarFootprintAggregator] Could not create cache dir %s: %s", self.cache_dir, e)

        self._bootstrap_from_disk()

    def _bootstrap_from_disk(self) -> None:
        if not self.cache_dir.exists():
            return
        try:
            for fp in self.cache_dir.glob("*_1m.jsonl"):
                sym = fp.stem[:-3].upper()
                loaded: Deque[Dict[str, Any]] = deque(maxlen=self.max_bars)
                with open(fp, "r", encoding="utf-8") as f:
                    lines = f.readlines()
                for line in lines[-self.max_bars:]:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        bar = json.loads(line)
                        if "timestamp_ms" in bar and isinstance(bar.get("footprint"), dict):
                            loaded.append(bar)
                    except Exception:
                        continue
                if loaded:
                    with self._lock:
                        self._bars[sym] = loaded
                    logger.info("[BarFootprintAggregator] Bootstrapped %d 1m bars for %s", len(loaded), sym)
        except Exception as e:
            logger.warning("[BarFootprintAggregator] Disk bootstrap failed: %s", e)

    def _flush_symbol(self, norm_sym: str, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_flush_s.get(norm_sym, 0.0)) < self.flush_interval_s:
            return
        bars = self._bars.get(norm_sym)
        if not bars:
            return
        try:
            file_path = self.cache_dir / f"{norm_sym}_1m.jsonl"
            tmp_path = self.cache_dir / f"{norm_sym}_1m.jsonl.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                for b in list(bars)[-self.max_bars:]:
                    f.write(json.dumps(b, separators=(",", ":")) + "\n")
            tmp_path.replace(file_path)
            self._last_flush_s[norm_sym] = now
            self._dirty.discard(norm_sym)
        except Exception as e:
            logger.debug("[BarFootprintAggregator] Flush failed for %s: %s", norm_sym, e)

    def ingest_tick(
        self,
        symbol: str,
        price: float,
        size: float,
        side: str,
        timestamp_ms: Optional[int] = None,
        source: str = "ctrader_fix_quote_delta",
    ) -> Optional[Dict[str, Any]]:
        """
        Aggregates a single price/size/side print into the matching UTC 1m bar and
        accumulates its bid/ask footprint bucket. Returns a copy of the updated 1m bar.
        """
        try:
            px = float(price)
            sz = float(size)
        except (TypeError, ValueError):
            return None
        if px <= 0 or sz <= 0:
            return None

        norm_sym = normalize_bar_symbol(symbol)
        if not norm_sym:
            return None

        ts_ms = int(timestamp_ms) if timestamp_ms and timestamp_ms > 0 else int(time.time() * 1000)
        bucket_ms = (ts_ms // 60_000) * 60_000
        ts_str = datetime.fromtimestamp(bucket_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        side_norm = (side or "BUY").upper()
        is_buy = side_norm in ("BUY", "ASK")

        step = get_footprint_rung_step(norm_sym, px)
        bucket_key = to_footprint_bucket(px, step)

        with self._lock:
            buf = self._bars.setdefault(norm_sym, deque(maxlen=self.max_bars))
            last_bar = buf[-1] if buf else None
            rolled_over = False

            if last_bar is None or bucket_ms > int(last_bar["timestamp_ms"]):
                if last_bar is not None:
                    rolled_over = True
                bar = {
                    "timestamp": ts_str,
                    "timestamp_ms": bucket_ms,
                    "open": px,
                    "high": px,
                    "low": px,
                    "close": px,
                    "volume": 0.0,
                    "bid_volume": 0.0,
                    "ask_volume": 0.0,
                    "delta": 0.0,
                    "tick_count": 0,
                    "poc": bucket_key,
                    "source": source,
                    "footprint": {},
                }
                buf.append(bar)
            elif bucket_ms == int(last_bar["timestamp_ms"]):
                bar = last_bar
                bar["high"] = max(float(bar["high"]), px)
                bar["low"] = min(float(bar["low"]), px)
                bar["close"] = px
                if source:
                    bar["source"] = source
            else:
                # Out-of-order older tick: update matching bar in recent tail if present
                target = None
                for cand in reversed(buf):
                    if int(cand["timestamp_ms"]) == bucket_ms:
                        target = cand
                        break
                if target is None:
                    return None
                bar = target
                bar["high"] = max(float(bar["high"]), px)
                bar["low"] = min(float(bar["low"]), px)
                bar["close"] = px

            fp: Dict[str, Dict[str, float]] = bar["footprint"]
            cell = fp.get(bucket_key)
            if cell is None:
                cell = {"bid": 0.0, "ask": 0.0}
                fp[bucket_key] = cell

            if is_buy:
                cell["ask"] = round(float(cell["ask"]) + sz, 3)
                bar["ask_volume"] = round(float(bar.get("ask_volume", 0.0)) + sz, 3)
            else:
                cell["bid"] = round(float(cell["bid"]) + sz, 3)
                bar["bid_volume"] = round(float(bar.get("bid_volume", 0.0)) + sz, 3)

            bar["volume"] = round(float(bar["bid_volume"]) + float(bar["ask_volume"]), 3)
            bar["delta"] = round(float(bar["ask_volume"]) - float(bar["bid_volume"]), 3)
            bar["tick_count"] = int(bar.get("tick_count", 0)) + 1

            # Update Point of Control (highest total volume bucket)
            poc_key = bucket_key
            poc_vol = -1.0
            for k, v in fp.items():
                tot = float(v.get("bid", 0.0)) + float(v.get("ask", 0.0))
                if tot > poc_vol:
                    poc_vol = tot
                    poc_key = k
            bar["poc"] = poc_key

            self._dirty.add(norm_sym)
            self._flush_symbol(norm_sym, force=rolled_over)
            return copy.deepcopy(bar)

    def flush_all(self) -> None:
        with self._lock:
            for sym in list(self._dirty):
                self._flush_symbol(sym, force=True)

    @staticmethod
    def _resample_1m_bars(bars_1m: List[Dict[str, Any]], tf_ms: int) -> List[Dict[str, Any]]:
        if tf_ms <= 60_000 or not bars_1m:
            return [copy.deepcopy(b) for b in bars_1m]

        out: List[Dict[str, Any]] = []
        cur: Optional[Dict[str, Any]] = None
        cur_bucket = -1

        for b in bars_1m:
            t_ms = int(b["timestamp_ms"])
            bkt = (t_ms // tf_ms) * tf_ms
            if cur is None or bkt != cur_bucket:
                if cur is not None:
                    out.append(cur)
                cur_bucket = bkt
                ts_str = datetime.fromtimestamp(bkt / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                cur = {
                    "timestamp": ts_str,
                    "timestamp_ms": bkt,
                    "open": float(b["open"]),
                    "high": float(b["high"]),
                    "low": float(b["low"]),
                    "close": float(b["close"]),
                    "volume": float(b.get("volume", 0.0)),
                    "bid_volume": float(b.get("bid_volume", 0.0)),
                    "ask_volume": float(b.get("ask_volume", 0.0)),
                    "delta": float(b.get("delta", 0.0)),
                    "tick_count": int(b.get("tick_count", 0)),
                    "poc": b.get("poc", ""),
                    "source": b.get("source", "ctrader_fix_quote_delta"),
                    "footprint": copy.deepcopy(b.get("footprint", {})),
                }
            else:
                cur["high"] = max(float(cur["high"]), float(b["high"]))
                cur["low"] = min(float(cur["low"]), float(b["low"]))
                cur["close"] = float(b["close"])
                cur["bid_volume"] = round(float(cur["bid_volume"]) + float(b.get("bid_volume", 0.0)), 3)
                cur["ask_volume"] = round(float(cur["ask_volume"]) + float(b.get("ask_volume", 0.0)), 3)
                cur["volume"] = round(cur["bid_volume"] + cur["ask_volume"], 3)
                cur["delta"] = round(cur["ask_volume"] - cur["bid_volume"], 3)
                cur["tick_count"] = int(cur["tick_count"]) + int(b.get("tick_count", 0))
                fp = cur["footprint"]
                for k, v in (b.get("footprint") or {}).items():
                    cell = fp.setdefault(k, {"bid": 0.0, "ask": 0.0})
                    cell["bid"] = round(float(cell["bid"]) + float(v.get("bid", 0.0)), 3)
                    cell["ask"] = round(float(cell["ask"]) + float(v.get("ask", 0.0)), 3)

        if cur is not None:
            out.append(cur)

        # Recompute POC for each resampled bar
        for bar in out:
            fp = bar.get("footprint") or {}
            best_k, best_v = bar.get("poc", ""), -1.0
            for k, v in fp.items():
                tot = float(v.get("bid", 0.0)) + float(v.get("ask", 0.0))
                if tot > best_v:
                    best_v = tot
                    best_k = k
            bar["poc"] = best_k
        return out

    def get_bars(self, symbol: str, timeframe: str = "1m", limit: int = 1500) -> List[Dict[str, Any]]:
        norm_sym = normalize_bar_symbol(symbol)
        with self._lock:
            buf = list(self._bars.get(norm_sym, ()))
        if not buf:
            return []
        tf_ms = timeframe_to_ms(timeframe)
        bars = self._resample_1m_bars(buf, tf_ms)
        if limit > 0 and len(bars) > limit:
            bars = bars[-limit:]
        return bars

    def get_current_bar(self, symbol: str, timeframe: str = "1m") -> Optional[Dict[str, Any]]:
        bars = self.get_bars(symbol, timeframe=timeframe, limit=1)
        if not bars:
            return None
        b = bars[-1]
        b["_isLive"] = True
        b["time"] = b["timestamp"]
        return b

    def merge_into_history(
        self,
        symbol: str,
        timeframe: str,
        hist_bars: List[Dict[str, Any]],
        hist_source: str = "",
        live_spot_price: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """
        Overlays persisted & live real-tick footprint bars onto `/api/v1/history` responses:
          1. If `hist_source == "yahoo_finance"` for `XAUUSD` (`GC=F` COMEX futures proxy)
             and a live spot anchor is available, translates historical OHLC by the
             futures->spot basis offset so historical candles connect smoothly to live
             spot quotes without an artificial ~$16 cliff.
          2. Injects real stored `footprint` profiles onto matching historical bars and
             appends any newer live bars formed since the upstream history snapshot.
        """
        norm_sym = normalize_bar_symbol(symbol)
        live_bars = self.get_bars(norm_sym, timeframe=timeframe, limit=2000)

        # Basis-align COMEX futures proxy (GC=F) -> XAUUSD Spot when live spot anchor exists
        if hist_source == "yahoo_finance" and norm_sym == "XAUUSD" and hist_bars:
            anchor = live_bars[-1]["close"] if live_bars else live_spot_price
            last_hist_close = float(hist_bars[-1].get("close") or 0.0)
            if anchor and anchor > 0 and last_hist_close > 0:
                basis_offset = float(anchor) - last_hist_close
                if 0.50 < abs(basis_offset) < (float(anchor) * 0.05):
                    # Prefer overlap match if timestamps intersect
                    if live_bars:
                        live_by_ms = {int(b["timestamp_ms"]): b for b in live_bars}
                        for hb in reversed(hist_bars[-50:]):
                            hb_ms = parse_timestamp_ms(hb.get("timestamp"))
                            tf_ms = timeframe_to_ms(timeframe)
                            bkt = (hb_ms // tf_ms) * tf_ms if hb_ms > 0 else 0
                            if bkt in live_by_ms:
                                basis_offset = float(live_by_ms[bkt]["close"]) - float(hb["close"])
                                break
                    if abs(basis_offset) < (float(anchor) * 0.05):
                        for hb in hist_bars:
                            hb["open"] = round(float(hb["open"]) + basis_offset, 2)
                            hb["high"] = round(float(hb["high"]) + basis_offset, 2)
                            hb["low"] = round(float(hb["low"]) + basis_offset, 2)
                            hb["close"] = round(float(hb["close"]) + basis_offset, 2)
                            hb["poc"] = f"{hb['close']:.2f}"
                            hb["basis_adjusted"] = True

        if not live_bars:
            return hist_bars

        tf_ms = timeframe_to_ms(timeframe)
        live_map: Dict[int, Dict[str, Any]] = {}
        for lb in live_bars:
            bkt = (int(lb["timestamp_ms"]) // tf_ms) * tf_ms
            live_map[bkt] = lb

        merged: List[Dict[str, Any]] = []
        last_hist_bkt = -1

        for hb in hist_bars:
            hb_copy = dict(hb)
            hb_ms = parse_timestamp_ms(hb_copy.get("timestamp"))
            bkt = (hb_ms // tf_ms) * tf_ms if hb_ms > 0 else -1
            if bkt > last_hist_bkt:
                last_hist_bkt = bkt

            lb = live_map.get(bkt)
            if lb is not None:
                # Merge real live bar OHLC + footprint cleanly
                hb_copy["open"] = float(lb["open"]) if hb_copy.get("open") is None else float(hb_copy["open"])
                hb_copy["high"] = max(float(hb_copy.get("high") or lb["high"]), float(lb["high"]))
                hb_copy["low"] = min(float(hb_copy.get("low") or lb["low"]), float(lb["low"]))
                hb_copy["close"] = float(lb["close"])
                hb_copy["volume"] = max(float(hb_copy.get("volume") or 0.0), float(lb.get("volume") or 0.0))
                if lb.get("footprint"):
                    hb_copy["footprint"] = copy.deepcopy(lb["footprint"])
                    hb_copy["poc"] = lb.get("poc") or hb_copy.get("poc")
                    hb_copy["delta"] = lb.get("delta", 0.0)
                    hb_copy["footprint_source"] = lb.get("source", "server_aggregator")
            merged.append(hb_copy)

        # Append any live bars strictly newer than the last historical bar
        for lb in live_bars:
            bkt = (int(lb["timestamp_ms"]) // tf_ms) * tf_ms
            if bkt > last_hist_bkt:
                merged.append({
                    "timestamp": lb["timestamp"],
                    "open": float(lb["open"]),
                    "high": float(lb["high"]),
                    "low": float(lb["low"]),
                    "close": float(lb["close"]),
                    "volume": float(lb.get("volume", 0.0)),
                    "bid_volume": float(lb.get("bid_volume", 0.0)),
                    "ask_volume": float(lb.get("ask_volume", 0.0)),
                    "delta": float(lb.get("delta", 0.0)),
                    "poc": lb.get("poc", ""),
                    "footprint": copy.deepcopy(lb.get("footprint", {})),
                    "footprint_source": lb.get("source", "server_aggregator"),
                    "_isLive": True,
                })
                last_hist_bkt = bkt

        return merged


_AGGREGATOR_INSTANCE: Optional[BarFootprintAggregator] = None
_AGGREGATOR_LOCK = threading.Lock()


def get_bar_footprint_aggregator() -> BarFootprintAggregator:
    """Returns thread-safe global singleton BarFootprintAggregator."""
    global _AGGREGATOR_INSTANCE
    with _AGGREGATOR_LOCK:
        if _AGGREGATOR_INSTANCE is None:
            _AGGREGATOR_INSTANCE = BarFootprintAggregator()
        return _AGGREGATOR_INSTANCE
