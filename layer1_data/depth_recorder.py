"""
Layer 1 — Local Depth Recorder & Liquidity Heatmap History Engine
SRS refs: FR-1, FR-12, NFR-6, NFR-10 (Host RAM < 8GB constraint)

Provides an ultra-lightweight, two-tier circular ring buffer with local disk
persistence for historical Level 2 (Depth of Market) snapshots:
  - Tier 1 (High-res): Recent raw snapshots (default 500ms-1s cadence, up to 7,200 slices)
  - Tier 2 (1m Aggregated): 1-minute resting-wall bars (up to 2,880 bars = 48h continuous)

Design invariants:
1. Zero expensive cloud database subscriptions. Purely local Python & JSONL.
2. Memory bounded: Strictly bounded deques per symbol (< 8-12MB RAM total).
3. Disk bounded: Rolling file rotation caps each symbol's JSONL cache to < 5MB on disk.
4. Downsampling / Deduplication: Throttled to min_interval_ms intervals.
5. Level Bounds: Configurable max_levels (defaults to 25 for legacy unit tests).
"""

from collections import deque
import json
import logging
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Default storage limits
DEFAULT_MAX_IN_MEMORY = 7200  # Up to 2 hours of 1-sec slices
DEFAULT_MAX_MINUTE_IN_MEMORY = 2880  # 48 hours of continuous 1-minute depth bars
DEFAULT_MIN_INTERVAL_MS = 500  # Max 2 snapshots/sec per symbol
DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB per symbol disk limit
DEFAULT_MAX_LEVELS = 25
DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "depth"


class DepthRecorder:
    """
    Lightweight, thread-safe depth recorder for high-fidelity order book replay and liquidity heatmaps.
    """

    def __init__(
        self,
        cache_dir: Optional[Path] = None,
        max_in_memory: int = DEFAULT_MAX_IN_MEMORY,
        min_interval_ms: int = DEFAULT_MIN_INTERVAL_MS,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_levels: int = DEFAULT_MAX_LEVELS,
        max_minute_in_memory: int = DEFAULT_MAX_MINUTE_IN_MEMORY,
    ):
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.max_in_memory = max_in_memory
        self.min_interval_ms = min_interval_ms
        self.max_file_bytes = max_file_bytes
        self.max_levels = max(5, int(max_levels or DEFAULT_MAX_LEVELS))
        self.max_minute_in_memory = max(60, int(max_minute_in_memory or DEFAULT_MAX_MINUTE_IN_MEMORY))
        self._lock = threading.Lock()

        # Tier 1: High-res in-memory ring buffers per normalized symbol
        self._buffers: Dict[str, deque] = {}
        # Tier 2: 1-minute aggregated depth bars per normalized symbol
        self._minute_buffers: Dict[str, deque] = {}
        self._current_minute: Dict[str, Dict[str, Any]] = {}
        # Last recorded timestamp (in ms) per symbol for throttling
        self._last_ts_ms: Dict[str, int] = {}
        # Unwritten append counter for periodic sync
        self._write_counts: Dict[str, int] = {}

        # Ensure directory exists safely
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            logger.warning("[DepthRecorder] Failed to create cache dir %s: %s", self.cache_dir, e)

        # Pre-load recent cached depth from disk on initialization
        self._bootstrap_cache_from_disk()

    @staticmethod
    def normalize_symbol(symbol: str) -> str:
        """Sanitize symbol to uppercase alphanumeric without delimiters."""
        s = symbol.upper().replace("/", "").replace("-", "").replace("_", "").strip()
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

    def _bootstrap_cache_from_disk(self) -> None:
        """Load the most recent snapshots from local disk into memory upon startup."""
        if not self.cache_dir.exists():
            return

        try:
            for file_path in self.cache_dir.glob("*.jsonl"):
                stem = file_path.stem.upper()
                if stem.endswith("_1M"):
                    symbol = self.normalize_symbol(stem[:-3])
                    self._load_symbol_from_disk(symbol, file_path, is_minute_tier=True)
                else:
                    symbol = self.normalize_symbol(stem)
                    self._load_symbol_from_disk(symbol, file_path, is_minute_tier=False)
        except Exception as e:
            logger.warning("[DepthRecorder] Error bootstrapping depth from disk: %s", e)

    def _load_symbol_from_disk(self, symbol: str, file_path: Path, is_minute_tier: bool = False) -> None:
        """Read up to `maxlen` trailing valid snapshots from JSONL file."""
        if not file_path.exists():
            return

        cap = self.max_minute_in_memory if is_minute_tier else self.max_in_memory
        loaded_snaps: deque = deque(maxlen=cap)
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for line in lines[-cap:]:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        snap = json.loads(line)
                        if "timestamp" in snap and ("bids" in snap or "asks" in snap):
                            loaded_snaps.append(snap)
                    except Exception:
                        continue

            with self._lock:
                if is_minute_tier:
                    self._minute_buffers[symbol] = loaded_snaps
                else:
                    self._buffers[symbol] = loaded_snaps
                    if loaded_snaps:
                        self._last_ts_ms[symbol] = loaded_snaps[-1]["timestamp"]
            logger.info(
                "[DepthRecorder] Bootstrapped %d %s snapshots for %s from %s",
                len(loaded_snaps),
                "1m" if is_minute_tier else "raw",
                symbol,
                file_path.name,
            )
        except Exception as e:
            logger.warning("[DepthRecorder] Failed to load %s cache: %s", symbol, e)

    @staticmethod
    def _finalize_minute_bucket(bucket: Dict[str, Any], max_levels: int) -> Dict[str, Any]:
        """Convert in-progress minute price maps into sorted, bounded [price, size] lists."""
        bids_sorted = sorted(bucket["bid_map"].items(), key=lambda kv: kv[0], reverse=True)[:max_levels]
        asks_sorted = sorted(bucket["ask_map"].items(), key=lambda kv: kv[0], reverse=False)[:max_levels]
        return {
            "timestamp": int(bucket["timestamp"]),
            "bids": [[p, s] for p, s in bids_sorted],
            "asks": [[p, s] for p, s in asks_sorted],
        }

    def _update_minute_tier(self, norm_sym: str, timestamp_ms: int, clean_bids: List[List[float]], clean_asks: List[List[float]]) -> None:
        """Aggregate snapshot into continuous 1-minute resting-wall bars."""
        minute_ts = (int(timestamp_ms) // 60000) * 60000
        cur = self._current_minute.get(norm_sym)

        if cur is not None and cur["timestamp"] != minute_ts:
            finalized = self._finalize_minute_bucket(cur, self.max_levels)
            if finalized["bids"] or finalized["asks"]:
                if norm_sym not in self._minute_buffers:
                    self._minute_buffers[norm_sym] = deque(maxlen=self.max_minute_in_memory)
                self._minute_buffers[norm_sym].append(finalized)
                self._append_to_disk(norm_sym, finalized, suffix="_1m", keep_lines_cap=self.max_minute_in_memory)
            cur = None

        if cur is None:
            cur = {
                "timestamp": minute_ts,
                "bid_map": {},
                "ask_map": {},
            }
            self._current_minute[norm_sym] = cur

        bid_map = cur["bid_map"]
        for p, s in clean_bids:
            prev = bid_map.get(p, 0.0)
            if s > prev:
                bid_map[p] = s

        ask_map = cur["ask_map"]
        for p, s in clean_asks:
            prev = ask_map.get(p, 0.0)
            if s > prev:
                ask_map[p] = s

        # Guard against intra-minute unbounded drift if price spikes heavily
        max_map = self.max_levels * 3
        if len(bid_map) > max_map:
            cur["bid_map"] = dict(sorted(bid_map.items(), key=lambda kv: kv[0], reverse=True)[: self.max_levels * 2])
        if len(ask_map) > max_map:
            cur["ask_map"] = dict(sorted(ask_map.items(), key=lambda kv: kv[0], reverse=False)[: self.max_levels * 2])

    def record_snapshot(
        self,
        symbol: str,
        timestamp_ms: int,
        bids: List[Any],
        asks: List[Any],
    ) -> bool:
        """
        Records a single L2 depth snapshot. Returns True if recorded, False if throttled or invalid.
        """
        if not symbol or timestamp_ms <= 0:
            return False

        norm_sym = self.normalize_symbol(symbol)
        with self._lock:
            # 1. Throttling Gate: Enforce minimum interval
            last_ts = self._last_ts_ms.get(norm_sym, 0)
            if (timestamp_ms - last_ts) < self.min_interval_ms:
                return False

            # 2. Level Sanitization: Up to self.max_levels bids / asks preserving 5-digit FX precision
            clean_bids = []
            for b in bids[: self.max_levels]:
                try:
                    p = round(float(b[0]), 5)
                    s = round(float(b[1]), 4)
                    if p > 0 and s > 0:
                        clean_bids.append([p, s])
                except (ValueError, TypeError, IndexError):
                    continue

            clean_asks = []
            for a in asks[: self.max_levels]:
                try:
                    p = round(float(a[0]), 5)
                    s = round(float(a[1]), 4)
                    if p > 0 and s > 0:
                        clean_asks.append([p, s])
                except (ValueError, TypeError, IndexError):
                    continue

            if not clean_bids and not clean_asks:
                return False

            snapshot = {
                "timestamp": int(timestamp_ms),
                "bids": clean_bids,
                "asks": clean_asks,
            }

            # 3. Append to Tier 1 High-Res Circular Buffer
            if norm_sym not in self._buffers:
                self._buffers[norm_sym] = deque(maxlen=self.max_in_memory)
            self._buffers[norm_sym].append(snapshot)
            self._last_ts_ms[norm_sym] = timestamp_ms

            # 4. Fold into Tier 2 1m Depth Timeline
            self._update_minute_tier(norm_sym, int(timestamp_ms), clean_bids, clean_asks)

            # 5. Append to Disk File
            self._append_to_disk(norm_sym, snapshot, suffix="", keep_lines_cap=self.max_in_memory)
            return True

    def _append_to_disk(self, symbol: str, snapshot: Dict[str, Any], suffix: str = "", keep_lines_cap: Optional[int] = None) -> None:
        """Appends one snapshot line to the symbol's JSONL cache with rolling rotation."""
        try:
            key = f"{symbol}{suffix}"
            file_path = self.cache_dir / f"{key}.jsonl"
            cnt = self._write_counts.get(key, 0) + 1
            self._write_counts[key] = cnt
            if cnt >= 100:
                self._write_counts[key] = 0
                if file_path.exists() and file_path.stat().st_size > self.max_file_bytes:
                    self._rotate_disk_file(key, file_path, keep_lines_cap or self.max_in_memory)

            with open(file_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(snapshot, separators=(",", ":")) + "\n")
        except Exception as e:
            logger.debug("[DepthRecorder] Failed writing snapshot to disk for %s: %s", symbol, e)

    def _rotate_disk_file(self, file_key: str, file_path: Path, keep_cap: int) -> None:
        """Prunes the JSONL file to enforce the < 5MB cap."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            keep_lines = lines[-keep_cap:]
            temp_path = self.cache_dir / f"{file_key}.jsonl.tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                f.writelines(keep_lines)
            temp_path.replace(file_path)
            logger.info("[DepthRecorder] Rotated %s depth file (kept %d snapshots)", file_key, len(keep_lines))
        except Exception as e:
            logger.warning("[DepthRecorder] Rotation failed for %s: %s", file_key, e)

    def get_history(
        self,
        symbol: str,
        since_ms: Optional[int] = None,
        limit: int = 2000,
        resolution: str = "raw",
    ) -> List[Dict[str, Any]]:
        """
        Retrieves historical snapshots.
          - resolution="raw": Tier-1 high-res snapshots only (legacy default)
          - resolution="1m":  Tier-2 1-minute aggregated depth bars (+ live open minute)
          - resolution="auto": Tier-2 1m history older than Tier-1 stitched seamlessly with Tier-1 raw
        """
        norm_sym = self.normalize_symbol(symbol)
        res_mode = (resolution or "raw").lower().strip()
        with self._lock:
            raw_buf = self._buffers.get(norm_sym)
            min_buf = self._minute_buffers.get(norm_sym)
            cur_min = self._current_minute.get(norm_sym)

            if res_mode == "1m":
                res = list(min_buf) if min_buf else []
                if cur_min is not None:
                    live_min = self._finalize_minute_bucket(cur_min, self.max_levels)
                    if live_min["bids"] or live_min["asks"]:
                        if not res or res[-1]["timestamp"] < live_min["timestamp"]:
                            res.append(live_min)
                        else:
                            res[-1] = live_min
            elif res_mode == "auto":
                raw_list = list(raw_buf) if raw_buf else []
                min_list = list(min_buf) if min_buf else []
                if raw_list and min_list:
                    # Preserve older Tier-2 1m bars even when Tier-1 raw buffer exceeds half of `limit`
                    if limit > 0 and (len(min_list) + len(raw_list)) > limit:
                        raw_cap = max(min(len(raw_list), limit // 2), limit - len(min_list))
                        raw_slice = raw_list[-raw_cap:] if raw_cap > 0 else []
                    else:
                        raw_slice = raw_list
                    if raw_slice:
                        oldest_raw_min = (int(raw_slice[0]["timestamp"]) // 60000) * 60000
                        older_mins = [m for m in min_list if int(m["timestamp"]) < oldest_raw_min]
                        res = older_mins + raw_slice
                    else:
                        res = min_list
                elif raw_list:
                    res = raw_list
                else:
                    res = min_list
                    if cur_min is not None:
                        live_min = self._finalize_minute_bucket(cur_min, self.max_levels)
                        if live_min["bids"] or live_min["asks"]:
                            res.append(live_min)
            else:
                if not raw_buf:
                    return []
                res = list(raw_buf)

            if since_ms is not None and since_ms > 0:
                res = [s for s in res if s["timestamp"] >= since_ms]

            if limit > 0 and len(res) > limit:
                return res[-limit:]
            return res

    def get_active_symbols(self) -> List[str]:
        """Returns symbols currently held in memory."""
        with self._lock:
            keys = set(self._buffers.keys()) | set(self._minute_buffers.keys())
            return sorted(keys)

    def get_stats(self) -> Dict[str, Any]:
        """Returns snapshot counts and memory estimates."""
        with self._lock:
            stats = {}
            all_syms = set(self._buffers.keys()) | set(self._minute_buffers.keys())
            for sym in all_syms:
                buf = self._buffers.get(sym)
                mbuf = self._minute_buffers.get(sym)
                cnt = len(buf) if buf else 0
                mcnt = len(mbuf) if mbuf else 0
                est_ram_kb = round(((cnt + mcnt) * 512) / 1024, 1)
                stats[sym] = {
                    "count": cnt,
                    "minute_count": mcnt,
                    "est_ram_kb": est_ram_kb,
                    "oldest_ts": buf[0]["timestamp"] if cnt else (mbuf[0]["timestamp"] if mcnt else None),
                    "newest_ts": buf[-1]["timestamp"] if cnt else (mbuf[-1]["timestamp"] if mcnt else None),
                }
            return stats


# Global Singleton Instance
_RECORDER_INSTANCE: Optional[DepthRecorder] = None
_RECORDER_LOCK = threading.Lock()


def get_depth_recorder(max_levels: Optional[int] = None) -> DepthRecorder:
    """Returns thread-safe global singleton DepthRecorder."""
    global _RECORDER_INSTANCE
    with _RECORDER_LOCK:
        if _RECORDER_INSTANCE is None:
            _RECORDER_INSTANCE = DepthRecorder(
                max_levels=max_levels if max_levels is not None else DEFAULT_MAX_LEVELS
            )
        elif max_levels is not None and max_levels > _RECORDER_INSTANCE.max_levels:
            _RECORDER_INSTANCE.max_levels = int(max_levels)
        return _RECORDER_INSTANCE
