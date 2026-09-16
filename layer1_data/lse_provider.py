"""
Layer 1 — LSE Data Provider (Phase 10G/Validation)

Integrates lse-data client (London Strategic Edge) with fallback to
data/cache/lse_provider/ and .env LSE_API_KEY.

Features:
- Historical OHLCV across 1m,5m,15m,1H,4H,1D for Forex/Crypto/Stocks
- UTC ISO-8601 normalization + Sunday off-market suppression (Sun 00:00–21:00 UTC)
- Macro series ingestion (rates, CPI, yield slopes) aligned to price timestamps
- Parquet/JSON caching under data/cache/lse_provider/ for offline backtesting
- Graceful fallback when no API key (cache-only)
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .providers.base import MarketDataProvider
from .schema import Tick
from state.replay_state import OHLCVBar

logger = logging.getLogger(__name__)

# Timeframe mapping: TrustLedger -> LSE vault
TF_MAP = {
    "1m": "1m", "1M": "1m",
    "5m": "5m", "5M": "5m",
    "15m": "15m", "15M": "15m",
    "1H": "1h", "1h": "1h", "60m": "1h",
    "4H": "4h", "4h": "4h",
    "1D": "1d", "1d": "1d", "1W": "1w", "1w": "1w",
}

# Valid LSE timeframes (vault 14 resolutions, we support 6 actionable)
SUPPORTED_TF = {"1m", "5m", "15m", "1h", "4h", "1d"}

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "lse_provider"


def _parse_to_utc(ts: Union[str, datetime]) -> datetime:
    """Parse any timestamp to UTC-aware datetime."""
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    s = str(ts).strip()
    # Handle Z and microseconds
    try:
        if s.endswith("Z"):
            # 2024-01-01T00:00:00.000000Z or 2024-01-01T00:00:00Z
            dt = datetime.fromisoformat(s[:-1] + "+00:00")
            return dt.astimezone(timezone.utc)
        # Try ISO with T
        if "T" in s:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        # Try space-separated
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s.split(".")[0], fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        # Fallback fromisoformat
        dt = datetime.fromisoformat(s.replace(" ", "T").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        # Last resort
        return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _format_iso8601(dt: datetime) -> str:
    """Format UTC datetime to ISO-8601 with Z."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_tradable(dt: datetime) -> bool:
    """Session normalization: suppress non-tradable Sunday 00:00–21:00 UTC."""
    # Ensure UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    # weekday 6 = Sunday
    if dt.weekday() == 6 and 0 <= dt.hour < 22:
        return False
    return True


def _normalize_timeframe(tf: str) -> str:
    tf = tf.strip()
    if tf in TF_MAP:
        return TF_MAP[tf]
    low = tf.lower()
    if low in SUPPORTED_TF:
        return low
    raise ValueError(f"Unsupported timeframe '{tf}', supported: {sorted(SUPPORTED_TF)}")


class LseDataProvider(MarketDataProvider):
    """
    High-performance LSE vault provider.

    - Integrates lse-data client with fallback to Parquet/JSON cache
    - Reads LSE_API_KEY from constructor, env, or .env file
    - Caches under data/cache/lse_provider/<symbol>_<timeframe>_<start>_<end>.{parquet,json}
    - Normalizes timestamps to UTC ISO-8601 Z and filters Sunday off-market hours
    """
    name = "lse"

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_dir: Optional[Path] = None,
        enable_cache: bool = True,
        client: Optional[Any] = None,
        point: float = 0.0001,
    ) -> None:
        self._api_key = self._resolve_api_key(api_key)
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.enable_cache = enable_cache
        self.point = point
        self._client = client  # injectable mock for tests
        self._client_resolved = client is not None
        self.last_error: str = ""
        if self.enable_cache:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_api_key(self, api_key: Optional[str]) -> Optional[str]:
        if api_key:
            return api_key.strip()
        env_key = os.getenv("LSE_API_KEY", "").strip()
        if env_key:
            return env_key
        # Try .env file in project roots
        for env_path in [Path(".env"), Path(__file__).resolve().parent.parent / ".env", Path(__file__).resolve().parent.parent.parent / ".env"]:
            if env_path.exists():
                try:
                    text = env_path.read_text()
                    for line in text.splitlines():
                        line = line.strip()
                        if line.startswith("LSE_API_KEY"):
                            # LSE_API_KEY=xxx
                            parts = line.split("=", 1)
                            if len(parts) == 2:
                                val = parts[1].strip().strip('"').strip("'").strip()
                                if val:
                                    return val
                except Exception:
                    continue
        return None

    def _get_client(self) -> Optional[Any]:
        if self._client is not None:
            return self._client
        if self._client_resolved and self._client is None:
            return None
        if not self._api_key:
            logger.info("LSE_API_KEY not set — using cache-only mode")
            self._client_resolved = True
            self._client = None
            return None
        try:
            from lse import LSE
            self._client = LSE(api_key=self._api_key, timeout=60)
            self._client_resolved = True
            return self._client
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Failed to init LSE client: {e}")
            self._client_resolved = True
            self._client = None
            return None

    # -----------------------------------------------------------------------
    # Caching
    # -----------------------------------------------------------------------

    def _cache_key(self, symbol: str, timeframe: str, start: datetime, end: datetime, kind: str = "candles") -> Path:
        s = symbol.replace("/", "_").replace("-", "_")
        tf = _normalize_timeframe(timeframe)
        start_s = _parse_to_utc(start).strftime("%Y%m%dT%H%M%S")
        end_s = _parse_to_utc(end).strftime("%Y%m%dT%H%M%S")
        base = f"{kind}_{s}_{tf}_{start_s}_{end_s}"
        # Prefer parquet if pandas available, else json
        try:
            import pandas  # noqa
            import pyarrow  # noqa
            return self.cache_dir / f"{base}.parquet"
        except Exception:
            return self.cache_dir / f"{base}.json"

    def _cache_write(self, path: Path, rows: List[Dict[str, Any]]) -> None:
        if not self.enable_cache:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".parquet":
                try:
                    import pandas as pd
                    df = pd.DataFrame(rows)
                    # Ensure timestamp is string
                    if "timestamp" in df.columns:
                        df["timestamp"] = df["timestamp"].astype(str)
                    df.to_parquet(path, index=False)
                    return
                except Exception as e:
                    logger.debug(f"Parquet write failed, falling back to JSON: {e}")
                    path = path.with_suffix(".json")
            # JSON fallback
            with open(path.with_suffix(".json"), "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2, default=str)
        except Exception as e:
            logger.warning(f"Cache write failed {path}: {e}")

    def _cache_read(self, path: Path) -> Optional[List[Dict[str, Any]]]:
        if not self.enable_cache or not path.exists():
            # Try alternate suffix
            alt = path.with_suffix(".json") if path.suffix == ".parquet" else path.with_suffix(".parquet")
            if alt.exists():
                path = alt
            else:
                return None
        try:
            if path.suffix == ".parquet":
                import pandas as pd
                df = pd.read_parquet(path)
                return df.to_dict(orient="records")
            else:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    # Handle wrapped payload from validate script
                    if isinstance(data, dict) and "rows" in data:
                        return data["rows"]
                    return data if isinstance(data, list) else None
        except Exception as e:
            logger.debug(f"Cache read failed {path}: {e}")
            return None

    # -----------------------------------------------------------------------
    # Historical candles — primary API
    # -----------------------------------------------------------------------

    def get_candles(
        self,
        symbol: str,
        timeframe: str,
        start: Union[str, datetime],
        end: Union[str, datetime],
        limit: int = 5000,
        use_cache: bool = True,
        normalize_session: bool = True,
    ) -> List[OHLCVBar]:
        """
        Fetch OHLCV bars for Forex/Crypto/Stocks.

        Args:
            symbol: e.g. "EUR/USD", "BTC/USD", "AAPL"
            timeframe: 1m,5m,15m,1H,4H,1D (mapped to LSE 1m..1d)
            start/end: datetime or ISO string (inclusive)
            limit: page size (LSE hard cap 5000)
            use_cache: if True, check Parquet/JSON cache first
            normalize_session: if True, filter Sunday off-market hours

        Returns:
            List[OHLCVBar] sorted ascending, UTC ISO-8601 Z timestamps, session-normalized
        """
        tf = _normalize_timeframe(timeframe)
        start_dt = _parse_to_utc(start)
        end_dt = _parse_to_utc(end)
        if start_dt > end_dt:
            raise ValueError(f"start {start_dt} > end {end_dt}")

        # Try cache first
        cache_path = self._cache_key(symbol, tf, start_dt, end_dt, kind="candles")
        if use_cache and self.enable_cache:
            cached = self._cache_read(cache_path)
            if cached is not None:
                logger.info(f"LSE cache hit {cache_path.name} ({len(cached)} rows)")
                return self._rows_to_bars(cached, symbol, tf, normalize_session)

        client = self._get_client()
        if client is None:
            # No key and no cache -> graceful fallback
            if cached is not None:
                return self._rows_to_bars(cached, symbol, tf, normalize_session)
            logger.warning(f"No LSE_API_KEY and no cache for {symbol} {tf} {start_dt}→{end_dt} — returning empty")
            return []

        # Paged fetch for ranges >5000
        all_rows: List[Dict[str, Any]] = []
        cursor = start_dt
        # LSE vault end is exclusive on date-only strings; we treat end inclusive by querying up to end_dt + 1h
        # For hourly data, use end_dt as inclusive via requesting end_dt + 1 second and filtering
        # Simpler: page with start/end and handle last page < limit
        # We use the provider's documented behavior: end is exclusive when date-only, but our start_dt/end_dt are precise
        # So we page with explicit start/end and advance cursor
        from datetime import timedelta
        page = 0
        while True:
            page += 1
            # For last page, request remaining range
            try:
                start_s = cursor.strftime("%Y-%m-%d")
                end_s = end_dt.strftime("%Y-%m-%d")
                rows = client.candles(symbol, tf, start=start_s, end=end_s, limit=min(limit, 5000), order="asc")
            except Exception as e:
                self.last_error = str(e)
                logger.warning(f"LSE candles fetch failed page {page}: {e}")
                rows = []

            if not rows:
                break
            all_rows.extend(rows)
            if len(rows) < min(limit, 5000):
                break
            # Advance cursor past last timestamp to avoid infinite loop
            try:
                last_ts = rows[-1].get("timestamp") or rows[-1].get("ts") or ""
                last_dt = _parse_to_utc(last_ts)
                cursor = last_dt + timedelta(days=1)
                if cursor > end_dt:
                    break
            except Exception:
                break
            if page > 50:
                logger.warning("Paging guard >50 pages, stopping")
                break

        # Deduplicate and sort
        # Normalize rows: ensure timestamp field exists (vault uses ts -> timestamp)
        normalized: List[Dict[str, Any]] = []
        seen = set()
        for r in all_rows:
            ts_raw = r.get("timestamp") or r.get("ts") or r.get("minute") or ""
            if not ts_raw:
                continue
            # Normalize timestamp to ISO Z
            try:
                dt = _parse_to_utc(ts_raw)
            except Exception:
                continue
            ts_norm = _format_iso8601(dt)
            # Filter to requested range inclusive
            if dt < start_dt or dt > end_dt:
                continue
            # Session filter early for cache key? Keep all for cache, filter later for return
            key = (ts_norm, r.get("open"), r.get("high"), r.get("low"), r.get("close"))
            if key in seen:
                continue
            seen.add(key)
            # Ensure volume field
            r2 = dict(r)
            r2["timestamp"] = ts_norm
            r2.setdefault("volume", r.get("volume", 0.0))
            # Ensure numeric
            for fld in ("open", "high", "low", "close", "volume"):
                try:
                    r2[fld] = float(r2.get(fld, 0.0))
                except Exception:
                    r2[fld] = 0.0
            normalized.append(r2)

        normalized.sort(key=lambda x: x["timestamp"])

        # Write cache
        if self.enable_cache and normalized:
            self._cache_write(cache_path, normalized)

        # Convert to bars with session normalization
        return self._rows_to_bars(normalized, symbol, tf, normalize_session)

    def _rows_to_bars(self, rows: List[Dict[str, Any]], symbol: str, timeframe: str, normalize_session: bool) -> List[OHLCVBar]:
        bars: List[OHLCVBar] = []
        for r in rows:
            ts_raw = r.get("timestamp") or r.get("ts") or ""
            try:
                dt = _parse_to_utc(ts_raw)
            except Exception:
                continue
            if normalize_session and not _is_tradable(dt):
                continue
            ts_iso = _format_iso8601(dt)
            try:
                o = float(r.get("open", r.get("o", 0)))
                h = float(r.get("high", r.get("h", 0)))
                l = float(r.get("low", r.get("l", 0)))
                c = float(r.get("close", r.get("c", 0)))
                v = float(r.get("volume", 0.0))
            except Exception:
                continue
            # Guard high >= low, else swap
            if h < l:
                h, l = l, h
            # Ensure OHLC consistency: high >= max(open,close), low <= min(open,close)
            h = max(h, o, c)
            l = min(l, o, c)
            bars.append(OHLCVBar(timestamp=ts_iso, open=o, high=h, low=l, close=c, volume=v, symbol=symbol))
        # Ensure sorted
        bars.sort(key=lambda b: b.timestamp)
        return bars

    # -----------------------------------------------------------------------
    # MarketDataProvider interface — historical ticks
    # -----------------------------------------------------------------------

    def get_historical(self, instrument: str, start: datetime, end: datetime) -> List[Tick]:
        """
        Implements MarketDataProvider.get_historical for backtesting.

        Fetches 1m candles and converts to Tick (close price as bid/ask proxy).
        """
        bars = self.get_candles(instrument, "1m", start, end)
        ticks: List[Tick] = []
        for b in bars:
            dt = _parse_to_utc(b.timestamp)
            ticks.append(Tick(instrument=instrument, timestamp=dt, bid=b.close, ask=b.close + self.point, source=self.name, open_val=b.open, high_val=b.high, low_val=b.low, close_val=b.close))
        return ticks

    def stream_live(self, instrument: str):
        raise NotImplementedError("LSE streaming via websocket not implemented in this provider — use lse.client stream")

    # -----------------------------------------------------------------------
    # Macro ingestion
    # -----------------------------------------------------------------------

    def get_macro_series(
        self,
        series: str,
        start: Union[str, datetime],
        end: Union[str, datetime],
        use_cache: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Pull macro series (rates, CPI, yield slopes) from LSE vault.

        Supported series examples (vault dependent):
          - "cpi_yoy", "fdtr" (Fed funds), "DE10Y", "US10Y", "DGS10"
          - central bank rates, yield curve slopes, CPI

        Returns list of {date, value} dicts sorted ascending, date ISO Z.
        """
        start_dt = _parse_to_utc(start)
        end_dt = _parse_to_utc(end)

        # Cache key for macro
        cache_path = self._cache_key(f"macro_{series}", "1d", start_dt, end_dt, kind="macro")

        if use_cache and self.enable_cache:
            cached = self._cache_read(cache_path)
            if cached is not None:
                return cached

        client = self._get_client()
        if client is None:
            if use_cache:
                cached = self._cache_read(cache_path)
                if cached is not None:
                    return cached
            logger.warning(f"No LSE key and no macro cache for {series} — returning empty")
            return []

        rows: List[Dict[str, Any]] = []
        try:
            # Try series API (vault)
            if hasattr(client, "series"):
                rows = client.series(series, start=start_dt.strftime("%Y-%m-%d"), end=end_dt.strftime("%Y-%m-%d"))
            elif hasattr(client, "economics"):
                rows = client.economics(series, start=start_dt.strftime("%Y-%m-%d"), end=end_dt.strftime("%Y-%m-%d"))
            else:
                logger.warning(f"LSE client has no series/economics method for {series}")
                rows = []
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Macro fetch failed {series}: {e}")
            rows = []

        # Normalize: ensure date/value keys, sorted, ISO Z dates
        normalized: List[Dict[str, Any]] = []
        for r in rows:
            # vault returns various shapes: {date, value} or {timestamp, value}
            d = r.get("date") or r.get("timestamp") or r.get("ts") or ""
            v = r.get("value", r.get("close", r.get("price")))
            if d == "" or v is None:
                continue
            try:
                dt = _parse_to_utc(d)
                iso = _format_iso8601(dt)
                normalized.append({"date": iso, "value": float(v), "timestamp": iso})
            except Exception:
                continue
        normalized.sort(key=lambda x: x["date"])
        # Filter to range
        normalized = [r for r in normalized if start_dt <= _parse_to_utc(r["date"]) <= end_dt]

        if self.enable_cache and normalized:
            self._cache_write(cache_path, normalized)
        return normalized

    def align_macro_to_bars(
        self,
        bars: List[OHLCVBar],
        macro_series: List[Dict[str, Any]],
        forward_fill: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        Align macro series to price timestamps as exogenous features.

        For each bar timestamp, find the most recent macro observation <= bar time
        (forward-fill). Returns list of {timestamp, close, macro_value} aligned.

        If macro_series empty, returns bars with macro_value=None.
        """
        if not bars:
            return []
        if not macro_series:
            return [{"timestamp": b.timestamp, "close": b.close, "macro_value": None} for b in bars]

        # Ensure macro sorted
        macro_sorted = sorted(macro_series, key=lambda x: x.get("date") or x.get("timestamp", ""))
        # Build datetime list
        macro_times = []
        for m in macro_sorted:
            d = m.get("date") or m.get("timestamp", "")
            try:
                macro_times.append((_parse_to_utc(d), float(m.get("value", 0.0))))
            except Exception:
                continue
        macro_times.sort(key=lambda x: x[0])

        aligned: List[Dict[str, Any]] = []
        idx = 0
        last_val: Optional[float] = None
        for b in bars:
            bt = _parse_to_utc(b.timestamp)
            # Advance macro pointer to latest <= bt
            while idx < len(macro_times) and macro_times[idx][0] <= bt:
                last_val = macro_times[idx][1]
                idx += 1
            # If before first macro, last_val is None
            val = last_val if forward_fill else (macro_times[idx][1] if idx < len(macro_times) else last_val)
            aligned.append({"timestamp": b.timestamp, "close": b.close, "macro_value": val})
        return aligned

    # -----------------------------------------------------------------------
    # Utilities
    # -----------------------------------------------------------------------

    def clear_cache(self, older_than_days: Optional[int] = None) -> int:
        """Clear cache files; if older_than_days set, only delete older."""
        if not self.cache_dir.exists():
            return 0
        import time
        now = time.time()
        removed = 0
        for p in self.cache_dir.glob("*"):
            if p.is_file():
                if older_than_days is not None:
                    age_days = (now - p.stat().st_mtime) / 86400
                    if age_days < older_than_days:
                        continue
                try:
                    p.unlink()
                    removed += 1
                except Exception:
                    pass
        return removed

    def get_last_error(self) -> str:
        return self.last_error
