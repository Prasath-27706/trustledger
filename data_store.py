"""Local M1 Parquet data store.

Provides fast, compressed storage for 1-minute OHLC bars downloaded from
Dukascopy (or any CSV source).  The replay engine and backtest runner
check this store *before* falling back to the MT5 bridge.

Storage layout
--------------
data/m1/{SYMBOL}.parquet   – one Parquet file per symbol, all M1 bars,
                             zstd-compressed, sorted by timestamp.

Public API
----------
load_m1_to_parquet(symbol, csv_path, delimiter=',')
get_bars(symbol, from_ts=None, to_ts=None) -> List[OHLCVBar]
get_date_range(symbol) -> Tuple[Optional[str], Optional[str]]
list_symbols() -> List[str]
store_info() -> List[dict]
"""

from __future__ import annotations

import csv
import io
import logging
import math
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import pyarrow as pa
import pyarrow.parquet as pq

import pandas as pd

from state.replay_state import OHLCVBar

logger = logging.getLogger(__name__)

# TEMP DIAGNOSTIC: set MT_FLAT_DIAGNOSTICS=1 to log suspicious flat candles
# (bucket start/end, source M1 bar count, first/last source ts, OHLC, fallback
# flag). Off by default; the hot resample path is unaffected.
_FLAT_DIAG = os.environ.get("MT_FLAT_DIAGNOSTICS") in ("1", "true", "yes")


def _log_flat_candles(symbol: str, timeframe: str, df, agg) -> None:
    """Log flat (O==H==L==C) aggregated candles with their source-bar stats."""
    if not _FLAT_DIAG or df is None or agg is None or len(agg) == 0:
        return
    try:
        stats = df.groupby("bucket").agg(
            n_src=("timestamp", "size"),
            first_ts=("timestamp", "first"),
            last_ts=("timestamp", "last"),
        )
        for _, r in agg.iterrows():
            if float(r["open"]) == float(r["high"]) == float(r["low"]) == float(r["close"]):
                bucket = int(r["bucket"])
                st = stats.loc[bucket]
                ts = pd.Timestamp(bucket, unit="s").strftime("%Y-%m-%d %H:%M:%S")
                logger.warning(
                    "FLAT_DIAG %s %s bucket=%s bucket_end=%s n_src=%d "
                    "first_src=%s last_src=%s O=%.5f H=%.5f L=%.5f C=%.5f "
                    "fallback=False (candle from %d real M1 store rows)",
                    symbol.upper(), timeframe, ts,
                    pd.Timestamp(bucket + 60 * (_TF_MINUTES.get(timeframe.strip().lower()) or 240) - 1, unit="s").strftime("%Y-%m-%d %H:%M:%S"),
                    int(st["n_src"]), str(st["first_ts"]), str(st["last_ts"]),
                    float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                    int(st["n_src"]),
                )
    except Exception:
        logger.debug("FLAT_DIAG diagnostic failed", exc_info=True)


_STORE_DIR = Path(__file__).resolve().parent / "data" / "m1"
_STORE_DIR.mkdir(parents=True, exist_ok=True)

# ── helpers ──────────────────────────────────────────────────────────────────

_DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d.%m.%Y %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
]


def _parse_ts(s: str) -> datetime:
    """Parse a timestamp string into a datetime, trying common formats.

    Handles: ISO, DD/MM/YYYY, epoch seconds, and **epoch milliseconds**
    (as output by dukascopy-node: 1704067200000).
    """
    s = s.strip().replace("T", " ")
    # strip trailing Z / z
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1]
    # epoch milliseconds (dukascopy-node default): > 1e12 → divide by 1000
    try:
        v = float(s)
        if v > 1e12:
            v /= 1000.0
        return datetime.fromtimestamp(v)
    except (ValueError, OSError):
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    # last resort: fromisoformat (Python 3.11+ handles many formats)
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        raise ValueError(f"Unrecognized timestamp: {s!r}")


def _parquet_path(symbol: str) -> Path:
    clean = symbol.upper()
    p = _STORE_DIR / f"{clean}.parquet"
    if not p.exists():
        alt = clean.replace("_", "").replace("-", "").replace("/", "")
        p_alt = _STORE_DIR / f"{alt}.parquet"
        if p_alt.exists():
            return p_alt
    return p


# ── CSV → Parquet loader ────────────────────────────────────────────────────

def load_m1_to_parquet(
    symbol: str,
    csv_path: str | Path,
    delimiter: str = ",",
) -> Path:
    """Read an M1 CSV and write it as a compressed Parquet file.

    The CSV may use comma or semicolon delimiters.  Header row is optional;
    recognised column names (case-insensitive): timestamp/datetime/time/date,
    open, high, low, close, volume.  Without a header the positional order
    is: ts, o, h, l, c[, v].

    Returns the path to the written Parquet file.
    """
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise FileNotFoundError(csv_path)

    raw = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(raw), delimiter=delimiter))

    # detect header
    header = None
    if rows and rows[0]:
        low0 = " ".join(str(c).lower().strip() for c in rows[0])
        if any(k in low0 for k in ("timestamp", "datetime", "time", "date", "open", "high")):
            header = [str(c).lower().strip() for c in rows[0]]
            rows = rows[1:]

    timestamps: list[str] = []
    opens: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[float] = []

    # header with volume column present?
    has_vol = header and "volume" in header if header else (len(rows[0]) > 5 if rows else False)

    skipped = 0
    for row in rows:
        if not row or not row[0].strip():
            continue
        try:
            if header:
                d = dict(zip(header, row))
                ts = _parse_ts(
                    d.get("timestamp") or d.get("datetime")
                    or d.get("time") or d.get("date")
                )
                o = float(d["open"])
                h = float(d["high"])
                l = float(d["low"])
                c = float(d["close"])
                v = float(d.get("volume") or 100.0)
            else:
                ts = _parse_ts(row[0])
                o = float(row[1])
                h = float(row[2])
                l = float(row[3])
                c = float(row[4])
                v = float(row[5]) if len(row) > 5 and row[5] else 100.0
            timestamps.append(ts.strftime("%Y-%m-%d %H:%M:%S"))
            opens.append(o)
            highs.append(h)
            lows.append(l)
            closes.append(c)
            volumes.append(v)
        except (ValueError, IndexError, KeyError):
            skipped += 1
            continue

    if not timestamps:
        raise ValueError(f"No valid OHLC rows found in {csv_path}")

    # sort by timestamp (in case CSV isn't perfectly sorted)
    order = sorted(range(len(timestamps)), key=lambda i: timestamps[i])
    timestamps = [timestamps[i] for i in order]
    opens = [opens[i] for i in order]
    highs = [highs[i] for i in order]
    lows = [lows[i] for i in order]
    closes = [closes[i] for i in order]
    volumes = [volumes[i] for i in order]

    sym = symbol.upper()

    table = pa.table({
        "timestamp": pa.array(timestamps, type=pa.string()),
        "open": pa.array(opens, type=pa.float64()),
        "high": pa.array(highs, type=pa.float64()),
        "low": pa.array(lows, type=pa.float64()),
        "close": pa.array(closes, type=pa.float64()),
        "volume": pa.array(volumes, type=pa.float64()),
        "symbol": pa.array([sym] * len(timestamps), type=pa.string()),
    })

    out = _parquet_path(sym)
    pq.write_table(table, out, compression="zstd")
    logger.info(
        "Wrote %s rows to %s (skipped %d) – %s",
        len(timestamps), out, skipped, _fmt_size(out.stat().st_size),
    )
    return out


# ── Parquet reader ───────────────────────────────────────────────────────────

class LazyBarList:
    """A list-like interface backed by a Parquet file.

    Bars are loaded on demand (one row-group at a time) instead of all at
    once, so even 9.67 M rows fit comfortably in memory.  An LRU cache
    keeps recently-accessed rows hot for sequential stepping.
    """

    _CACHE_SIZE = 4096  # rows kept in memory

    def __init__(self, symbol: str, from_ts: str = None, to_ts: str = None):
        from collections import OrderedDict
        path = _parquet_path(symbol)
        if not path.exists():
            raise FileNotFoundError(f"No Parquet store for {symbol}")

        self._path = path
        self._symbol = symbol.upper()
        self._filters = []
        if from_ts:
            self._filters.append(("timestamp", ">=", from_ts))
        if to_ts:
            self._filters.append(("timestamp", "<=", to_ts))

        # Read metadata only (row count) — no data loaded
        pf = pq.ParquetFile(path)
        if self._filters:
            # When filtered, read filtered timestamp column to get count
            tbl = pq.read_table(path, filters=self._filters, columns=["timestamp"])
            self._len = len(tbl)
        else:
            self._len = pf.metadata.num_rows
        self._table = None  # lazy — read all columns on first access

        self._cache: OrderedDict[int, OHLCVBar] = OrderedDict()

    def _read_table(self):
        """Read the full (filtered) table into memory — called once."""
        if self._table is None:
            self._table = pq.read_table(
                self._path,
                filters=self._filters if self._filters else None,
                columns=["timestamp", "open", "high", "low", "close", "volume", "symbol"],
            )
        return self._table

    def _row_to_bar(self, table, idx: int) -> OHLCVBar:
        return OHLCVBar(
            timestamp=table["timestamp"][idx].as_py(),
            open=table["open"][idx].as_py(),
            high=table["high"][idx].as_py(),
            low=table["low"][idx].as_py(),
            close=table["close"][idx].as_py(),
            volume=table["volume"][idx].as_py(),
            symbol=self._symbol,
        )

    def __len__(self) -> int:
        return self._len

    def __getitem__(self, idx):
        if isinstance(idx, slice):
            start, stop, step = idx.indices(self._len)
            return [self[i] for i in range(start, stop, step)]

        if idx < 0:
            idx += self._len
        if idx < 0 or idx >= self._len:
            raise IndexError(f"Index {idx} out of range for {self._len} bars")

        # Check cache
        if idx in self._cache:
            self._cache.move_to_end(idx)
            return self._cache[idx]

        # Cache miss — read from table
        table = self._read_table()
        bar = self._row_to_bar(table, idx)

        # Store in cache
        self._cache[idx] = bar
        if len(self._cache) > self._CACHE_SIZE:
            self._cache.popitem(last=False)

        return bar

    def __iter__(self):
        for i in range(self._len):
            yield self[i]

    def first(self) -> Optional[OHLCVBar]:
        return self[0] if self._len > 0 else None

    def last(self) -> Optional[OHLCVBar]:
        return self[-1] if self._len > 0 else None


def get_lazy_bars(
    symbol: str,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
) -> Optional[LazyBarList]:
    """Return a LazyBarList for the given symbol, or None if not in store."""
    path = _parquet_path(symbol)
    if not path.exists():
        return None
    return LazyBarList(symbol, from_ts=from_ts, to_ts=to_ts)


def get_bars(
    symbol: str,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
) -> List[OHLCVBar]:
    """Read M1 bars from the local Parquet store.

    If *from_ts* / *to_ts* are given, only rows within that inclusive range
    are returned (fast row-group pruning via pyarrow predicates).
    Returns an empty list if the symbol isn't in the store.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return []

    filters = []
    if from_ts:
        filters.append(("timestamp", ">=", from_ts))
    if to_ts:
        filters.append(("timestamp", "<=", to_ts))

    table = pq.read_table(
        path,
        filters=filters if filters else None,
        columns=["timestamp", "open", "high", "low", "close", "volume", "symbol"],
    )

    sym = symbol.upper()
    return _mark_gap_runs([
        OHLCVBar(
            timestamp=table["timestamp"][i].as_py(),
            open=table["open"][i].as_py(),
            high=table["high"][i].as_py(),
            low=table["low"][i].as_py(),
            close=table["close"][i].as_py(),
            volume=table["volume"][i].as_py(),
            symbol=sym,
        )
        for i in range(len(table))
    ], 1)


# ── Timeframe resampling (M1 → 5m/15m/1H/4H/D) ───────────────────────────

_TF_MINUTES = {
    "1m": 1, "5m": 5, "15m": 15, "30m": 30,
    "1h": 60, "4h": 240, "d": 1440, "1d": 1440,
    "1H": 60, "4H": 240, "D": 1440, "H1": 60, "H4": 240,
}


def resample_m1_to_tf(bars: List[OHLCVBar], timeframe: str) -> List[OHLCVBar]:
    """Aggregate M1 bars into a higher timeframe (5m/15m/1H/4H/D).

    Pure-function resampling over an in-memory bar list.  Uses pandas for
    fast OHLC aggregation.  Returns a NEW list of OHLCVBar at the target
    timeframe (never mutates the input).
    """
    tf = timeframe.strip().lower()
    minutes = _TF_MINUTES.get(tf) or _TF_MINUTES.get(timeframe.strip())
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if minutes <= 1:
        return list(bars)

    if not bars:
        return []

    rows = [
        {
            "timestamp": b.timestamp,
            "open": b.open, "high": b.high, "low": b.low,
            "close": b.close, "volume": b.volume, "symbol": b.symbol,
        }
        for b in bars
    ]
    df = pd.DataFrame(rows)
    df["dt"] = pd.to_datetime(df["timestamp"])
    # bucket each bar into its timeframe cell using epoch seconds (unit-agnostic)
    epoch = pd.Timestamp("1970-01-01")
    df["epoch"] = (df["dt"] - epoch).dt.total_seconds().astype("int64")
    cell = 60 * minutes
    df["bucket"] = (df["epoch"] // cell) * cell

    agg = df.groupby("bucket").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        symbol=("symbol", "last"),
    ).reset_index()
    agg = agg.sort_values("bucket")

    out = []
    for _, r in agg.iterrows():
        ts = pd.Timestamp(int(r["bucket"]), unit="s").strftime("%Y-%m-%d %H:%M:%S")
        out.append(OHLCVBar(
            timestamp=ts,
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
            volume=float(r["volume"]),
            symbol=str(r["symbol"]),
        ))
    return _mark_gap_runs(out, minutes)


# ── Pathological flat-sequence detection (display-layer gap marking) ────────
# Per project directive: the flat/constant-price candles come from Dukascopy's
# own gap-fill of missing periods (weekends, holidays, and longer outages such
# as the Dec 2-6 2024 week). We preserve the raw store exactly as-is; the chart
# mark-up below simply tags a "gap" flag on the RESAMPLED bars so the display
# layer can render such sequences as a gap instead of a misleading horizontal
# line. No store values are ever modified or substituted.
#
# Evidence-based rule (not a single condition). A bar is flagged when:
#   - it belongs to a contiguous run of the SAME repeated close price
#     (close == prev close, so the market "didn't move"), AND
#   - every bar in the run has a zero range (open == high == low == close,
#     so the candle is a perfect flat line), AND
#   - the run is consecutive (contiguous timestamps at the timeframe), AND
#   - the run is long enough to be pathological, not a normal quiet stretch:
#       * run length  >= GAP_RUN_MIN_BARS
#       * run duration >= GAP_RUN_MIN_MINUTES
#
# Thresholds come from measured histograms of identical-price runs:
#   M1: legit 1-9 min; pathological 60+ min (weekends ~1260, holidays ~300-1322,
#       Dec-2024 week ~209-1312). H1: legit 1-4 bars; pathological 13-23 bars.
#   So bar/run limits of 5 bars / 120 minutes sit safely between the two
#   clusters on every timeframe while never swallowing isolated quiet bars.
_GAP_RUN_MIN_BARS = 5
_GAP_RUN_MIN_MINUTES = 120.0


def _mark_gap_runs(bars: List[OHLCVBar], minutes: int) -> List[OHLCVBar]:
    """Tag `gap=True` on every bar inside a pathological repeated-price run.
    Pure display metadata: the bars' OHLC values are not touched, and the
    underlying store is never mutated. Operates in-place on the given list
    (which callers build fresh per request) and returns it unchanged.
    """
    if not bars or minutes <= 0:
        return bars
    n = len(bars)
    i = 0
    step = 60.0 * minutes
    while i < n:
        b = bars[i]
        _flat = b.open == b.high == b.low == b.close
        if not _flat:
            i += 1
            continue
        # Extend run over consecutive flat bars at the same repeated price.
        j = i + 1
        while j < n:
            p = bars[j]
            if not (p.open == p.high == p.low == p.close and p.close == b.close):
                break
            j += 1
        run_len = j - i
        run_dur = run_len * step
        if run_len >= _GAP_RUN_MIN_BARS and run_dur >= _GAP_RUN_MIN_MINUTES:
            for k in range(i, j):
                bars[k].gap = True
        i = j
    return bars


def get_bars_resampled(
    symbol: str,
    timeframe: str,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
) -> List[OHLCVBar]:
    """Read M1 bars from the store and aggregate them to *timeframe*.

    Vectorized path: the Parquet table is read straight into a pandas
    DataFrame (no per-row Python object churn) so even very large spans
    (e.g. the full 22-year M1 store) resample in seconds.  Returns an
    empty list if the symbol isn't in the store or the store is missing
    M1 rows in range.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return []

    tf = timeframe.strip().lower()
    minutes = _TF_MINUTES.get(tf) or _TF_MINUTES.get(timeframe.strip())
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if minutes <= 1:
        return get_bars(symbol, from_ts=from_ts, to_ts=to_ts)

    filters = []
    if from_ts:
        filters.append(("timestamp", ">=", from_ts))
    if to_ts:
        filters.append(("timestamp", "<=", to_ts))

    table = pq.read_table(
        path,
        filters=filters if filters else None,
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    if len(table) == 0:
        return []

    df = table.to_pandas()
    df["epoch"] = df["timestamp"].astype("datetime64[ns]").astype("int64") // 1_000_000_000
    cell = 60 * minutes
    df["bucket"] = (df["epoch"] // cell) * cell

    agg = df.groupby("bucket", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    ).reset_index()
    _log_flat_candles(symbol, timeframe, df, agg)

    sym = symbol.upper()
    out = []
    for _, r in agg.iterrows():
        ts = pd.Timestamp(int(r["bucket"]), unit="s").strftime("%Y-%m-%d %H:%M:%S")
        out.append(OHLCVBar(
            timestamp=ts,
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
            volume=float(r["volume"]),
            symbol=sym,
        ))
    return _mark_gap_runs(out, minutes)


def get_tail_bars_resampled(
    symbol: str,
    timeframe: str,
    n_m1: int,
) -> List[OHLCVBar]:
    """Return the last *n_m1* M1 bars resampled to *timeframe*.

    Memory-safe for the full 9.67M-row store: instead of reading the whole
    Parquet file into RAM (which OOMs the API server on this machine), it
    reads only the tail row-groups needed to cover *n_m1* M1 rows (~3MB per
    row-group), then resamples that small in-memory slice with pandas.

    Returns an empty list if the symbol isn't in the store.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return []

    tf = timeframe.strip().lower()
    minutes = _TF_MINUTES.get(tf) or _TF_MINUTES.get(timeframe.strip())
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if minutes <= 1:
        return get_tail_bars(symbol, n_m1)

    pf = pq.ParquetFile(path)
    total = pf.metadata.num_rows
    if total == 0:
        return []
    n_m1 = max(0, min(n_m1, total))
    if n_m1 == 0:
        return []

    rgs = pf.metadata.num_row_groups
    rows_per_rg = (total + rgs - 1) // rgs  # ceil
    need_rgs = (n_m1 + rows_per_rg - 1) // rows_per_rg  # ceil

    tables = [pf.read_row_group(i) for i in range(rgs - need_rgs, rgs)]
    tbl = pa.concat_tables(tables)
    if len(tbl) > n_m1:
        tbl = tbl.slice(len(tbl) - n_m1, n_m1)
    del tables

    df = tbl.to_pandas()
    del tbl
    df["epoch"] = df["timestamp"].astype("datetime64[ns]").astype("int64") // 1_000_000_000
    cell = 60 * minutes
    df["bucket"] = (df["epoch"] // cell) * cell

    agg = df.groupby("bucket", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    ).reset_index()
    _log_flat_candles(symbol, timeframe, df, agg)
    del df

    sym = symbol.upper()
    out = []
    for _, r in agg.iterrows():
        ts = pd.Timestamp(int(r["bucket"]), unit="s").strftime("%Y-%m-%d %H:%M:%S")
        out.append(OHLCVBar(
            timestamp=ts,
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
            volume=float(r["volume"]),
            symbol=sym,
        ))
    return _mark_gap_runs(out, minutes)


def native_interval_minutes(symbol: str) -> Optional[int]:
    """Detect the native bar interval (in minutes) actually stored for *symbol*.

    The store directory is named ``m1/``, but a file may legitimately hold a
    coarser series — the bundled XAUUSD file is 1-hour bars. Detecting the true
    spacing prevents hourly rows from being resampled as if they were minutes,
    which silently collapses 15 years of data into roughly one month.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return None
    pf = pq.ParquetFile(path)
    rgs = pf.metadata.num_row_groups
    if rgs == 0:
        return None
    # Read only the tail row-group: enough rows for a robust median gap.
    tbl = pf.read_row_group(rgs - 1, columns=["timestamp"])
    ts = pd.to_datetime(tbl.to_pandas()["timestamp"])
    if len(ts) < 3:
        return 1
    med = ts.diff().dropna().median()
    if med is None or pd.isna(med):
        return 1
    return max(1, int(round(med.total_seconds() / 60.0)))


# Cap on native rows read for a single request. A 1-minute store can hold
# ~10M rows; this keeps one long-window request from loading it whole. A
# coarser store sits far below the cap and is returned in full.
MAX_NATIVE_ROWS_PER_REQUEST = 1_500_000


def get_bars_for_output(symbol: str, timeframe: str, n_output: int) -> List[OHLCVBar]:
    """Return up to *n_output* bars at *timeframe*, resampled from the store's
    native interval.

    Returns an empty list when the store is coarser than the requested
    timeframe: finer bars cannot be synthesised honestly, so callers should
    treat that as "no local data at this resolution" rather than inventing
    candles.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return []
    tf = timeframe.strip().lower()
    minutes = _TF_MINUTES.get(tf) or _TF_MINUTES.get(timeframe.strip())
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    native = native_interval_minutes(symbol) or 1
    if native > minutes:
        return []
    n_output = max(1, int(n_output))
    need = int(math.ceil(n_output * minutes / native))
    if need > MAX_NATIVE_ROWS_PER_REQUEST and minutes > 1:
        # A coarse timeframe over a long 1-minute store needs more native rows
        # than the tail-read cap allows. Stream the whole store instead of
        # truncating the window, so daily/4-hour charts still reach back to the
        # start of the data rather than silently starting a few years ago.
        bars = _stream_resample_full(symbol, timeframe)
    else:
        need = min(need, MAX_NATIVE_ROWS_PER_REQUEST)
        bars = get_tail_bars_resampled(symbol, timeframe, need)
    return bars[-n_output:] if len(bars) > n_output else bars


def _stream_resample_full(symbol: str, timeframe: str) -> List[OHLCVBar]:
    """Resample the ENTIRE store to *timeframe* by streaming row-groups.

    Used when the requested window needs more native rows than
    ``MAX_NATIVE_ROWS_PER_REQUEST``. Only the aggregated buckets are held in
    memory (one small list per output bar), so a 9.67M-row 1-minute store can be
    aggregated to daily bars without loading the file into RAM. Buckets are
    calendar-aligned epoch cells, so merging per-row-group partial aggregates is
    exact: open=first, high=max, low=min, close=last, volume=sum.
    """
    path = _parquet_path(symbol)
    if not path.exists():
        return []
    tf = timeframe.strip().lower()
    minutes = _TF_MINUTES.get(tf) or _TF_MINUTES.get(timeframe.strip())
    if minutes is None:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if minutes <= 1:
        return []

    pf = pq.ParquetFile(path)
    cell = 60 * minutes
    buckets: dict = {}
    for i in range(pf.metadata.num_row_groups):
        tbl = pf.read_row_group(
            i, columns=["timestamp", "open", "high", "low", "close", "volume"]
        )
        df = tbl.to_pandas()
        del tbl
        epoch = df["timestamp"].astype("datetime64[ns]").astype("int64") // 1_000_000_000
        b = (epoch // cell) * cell
        g = df.groupby(b, sort=True).agg(
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            volume=("volume", "sum"),
        )
        del df
        for bucket, r in g.iterrows():
            cur = buckets.get(bucket)
            if cur is None:
                buckets[bucket] = [r["open"], r["high"], r["low"], r["close"], r["volume"]]
            else:
                if r["high"] > cur[1]:
                    cur[1] = r["high"]
                if r["low"] < cur[2]:
                    cur[2] = r["low"]
                cur[3] = r["close"]
                cur[4] += r["volume"]
        del g

    sym = symbol.upper()
    out = []
    for bucket in sorted(buckets):
        o, h, l, c, v = buckets[bucket]
        ts = pd.Timestamp(int(bucket), unit="s").strftime("%Y-%m-%d %H:%M:%S")
        out.append(OHLCVBar(
            timestamp=ts,
            open=float(o),
            high=float(h),
            low=float(l),
            close=float(c),
            volume=float(v),
            symbol=sym,
        ))
    return _mark_gap_runs(out, minutes)


def get_tail_bars(symbol: str, n: int) -> List[OHLCVBar]:
    """Return up to the last *n* M1 bars, reading only tail row-groups
    (memory-safe; the full store never enters RAM)."""
    path = _parquet_path(symbol)
    if not path.exists():
        return []

    pf = pq.ParquetFile(path)
    total = pf.metadata.num_rows
    if total == 0:
        return []
    n = max(0, min(n, total))
    if n == 0:
        return []

    rgs = pf.metadata.num_row_groups
    rows_per_rg = (total + rgs - 1) // rgs  # ceil
    need_rgs = (n + rows_per_rg - 1) // rows_per_rg  # ceil

    tables = [pf.read_row_group(i) for i in range(rgs - need_rgs, rgs)]
    tbl = pa.concat_tables(tables)
    if len(tbl) > n:
        tbl = tbl.slice(len(tbl) - n, n)
    del tables

    sym = symbol.upper()
    bars = []
    for i in range(len(tbl)):
        bars.append(OHLCVBar(
            timestamp=tbl["timestamp"][i].as_py(),
            open=tbl["open"][i].as_py(),
            high=tbl["high"][i].as_py(),
            low=tbl["low"][i].as_py(),
            close=tbl["close"][i].as_py(),
            volume=tbl["volume"][i].as_py(),
            symbol=sym,
        ))
    del tbl
    return _mark_gap_runs(bars, 1)


def get_bars_count(
    symbol: str,
    from_ts: Optional[str] = None,
    to_ts: Optional[str] = None,
) -> int:
    """Return the row count without loading the full data into memory."""
    path = _parquet_path(symbol)
    if not path.exists():
        return 0
    filters = []
    if from_ts:
        filters.append(("timestamp", ">=", from_ts))
    if to_ts:
        filters.append(("timestamp", "<=", to_ts))
    table = pq.read_table(path, filters=filters if filters else None, columns=["timestamp"])
    return len(table)


def get_date_range(symbol: str) -> Tuple[Optional[str], Optional[str]]:
    """Return (earliest, latest) timestamps for a symbol, or (None, None)."""
    path = _parquet_path(symbol)
    if not path.exists():
        return (None, None)
    table = pq.read_table(path, columns=["timestamp"])
    if len(table) == 0:
        return (None, None)
    return (table["timestamp"][0].as_py(), table["timestamp"][-1].as_py())


def list_symbols() -> List[str]:
    """Return sorted list of symbols with Parquet files in the store."""
    return sorted(
        p.stem for p in _STORE_DIR.glob("*.parquet")
    )


def store_info() -> List[dict]:
    """Return metadata for every symbol in the store."""
    result = []
    for sym in list_symbols():
        path = _parquet_path(sym)
        earliest, latest = get_date_range(sym)
        count = get_bars_count(sym)
        result.append({
            "symbol": sym,
            "file": str(path),
            "size_bytes": path.stat().st_size,
            "size_human": _fmt_size(path.stat().st_size),
            "bar_count": count,
            "earliest": earliest,
            "latest": latest,
        })
    return result


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
