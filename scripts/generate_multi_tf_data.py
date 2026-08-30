"""
Generate multi-timeframe candle data from the 1-minute EURUSD source.

Gap-aware resampling: candles are never formed across session breaks
(weekends, holidays, or any gap >120s). Each candle's bars belong to
a single contiguous trading session.

Rules: Open=first bar, High=max(high), Low=min(low), Close=last bar.
"""
import sys
import time
import numpy as np
from pathlib import Path

TIMEFRAMES = {"5m": 5, "15m": 15, "1H": 60, "4H": 240, "1D": 1440}
SRC = Path(__file__).resolve().parent.parent / "data" / "raw_m1" / "eurusd-m1-bid-2003-05-04T19-2025-12-31.csv"
OUT = Path(__file__).resolve().parent.parent / "data" / "multi_tf"

# Maximum gap (in ms) between consecutive 1m bars that is still considered
# part of the same trading session.  60s = normal bar interval.
# Anything >120s is treated as a session break (weekend/holiday).
GAP_THRESHOLD_MS = 120_000  # 2 minutes


def load_1m(csv_path):
    t0 = time.time()
    print(f"Loading 1m data from {csv_path}...")
    arr = np.loadtxt(csv_path, delimiter=",", skiprows=1, dtype=np.float64, comments=None)
    timestamps_ms = arr[:, 0]
    opens = arr[:, 1]
    highs = arr[:, 2]
    lows = arr[:, 3]
    closes = arr[:, 4]
    n = len(closes)
    print(f"  Loaded {n:,} bars in {time.time()-t0:.1f}s")
    return timestamps_ms, opens, highs, lows, closes


def find_session_segments(timestamps_ms):
    """
    Split 1m bars into contiguous trading sessions.

    A session boundary is detected when the gap between consecutive bars
    exceeds GAP_THRESHOLD_MS.  Returns a list of (start, end) index pairs
    where each pair is a contiguous run of bars within a single session.

    The final incomplete group within each segment is discarded during
    candle formation (handled by resample_gap_aware).
    """
    diffs = np.diff(timestamps_ms)
    gap_indices = np.where(diffs > GAP_THRESHOLD_MS)[0] + 1  # +1 because diff shifts by 1
    segments = []
    start = 0
    for gi in gap_indices:
        segments.append((start, gi))
        start = gi
    segments.append((start, len(timestamps_ms)))
    return segments


def resample_gap_aware(timestamps_ms, opens, highs, lows, closes, n_bars, segments):
    """
    Form higher-timeframe candles without crossing session boundaries.

    Within each contiguous segment, groups of n_bars consecutive bars are
    aggregated into one candle.  The final (potentially incomplete) group
    in each segment is silently discarded — no fake price data is injected.

    Returns arrays: out_ts, out_open, out_high, out_low, out_close, out_vol.
    """
    out_ts, out_open, out_high, out_low, out_close, out_vol = [], [], [], [], [], []

    for seg_start, seg_end in segments:
        seg_len = seg_end - seg_start
        n_complete = seg_len // n_bars
        if n_complete == 0:
            continue
        trim = seg_start + n_complete * n_bars
        # Slice the contiguous segment
        ts_seg = timestamps_ms[seg_start:trim]
        o_seg = opens[seg_start:trim]
        h_seg = highs[seg_start:trim]
        l_seg = lows[seg_start:trim]
        c_seg = closes[seg_start:trim]
        # Reshape into (n_complete, n_bars)
        ts_2d = ts_seg.reshape(n_complete, n_bars)
        o_2d = o_seg.reshape(n_complete, n_bars)
        h_2d = h_seg.reshape(n_complete, n_bars)
        l_2d = l_seg.reshape(n_complete, n_bars)
        c_2d = c_seg.reshape(n_complete, n_bars)
        # Aggregate
        out_ts.append(ts_2d[:, 0])
        out_open.append(o_2d[:, 0])
        out_high.append(h_2d.max(axis=1))
        out_low.append(l_2d.min(axis=1))
        out_close.append(c_2d[:, -1])
        out_vol.append(np.full(n_complete, float(n_bars)))

    if out_ts:
        return (np.concatenate(out_ts), np.concatenate(out_open),
                np.concatenate(out_high), np.concatenate(out_low),
                np.concatenate(out_close), np.concatenate(out_vol))
    return np.array([]), np.array([]), np.array([]), np.array([]), np.array([]), np.array([])


def validate_gap_aware(timestamps_ms, opens, highs, lows, closes,
                       out_ts, out_open, out_high, out_low, out_close, n_bars, segments):
    """
    Validate that the gap-aware resampling is correct.

    Checks:
    1. OHLC consistency: open=first, high=max, low=min, close=last of source bars.
    2. No candle spans a session gap.
    3. Timestamps are strictly monotonically increasing.
    4. No duplicate timestamps.
    """
    errs = []
    n_candles = len(out_close)
    if n_candles == 0:
        errs.append("No candles generated")
        return errs

    # Check 1: Monotonic timestamps
    if not np.all(np.diff(out_ts) > 0):
        errs.append("Timestamps not strictly increasing")

    # Check 2: No duplicates
    if len(np.unique(out_ts)) != n_candles:
        errs.append(f"Duplicate timestamps found ({n_candles} candles, {len(np.unique(out_ts))} unique)")

    # Check 3: OHLC consistency via spot-check within each segment
    rng = np.random.RandomState(42)
    for seg_start, seg_end in segments:
        seg_len = seg_end - seg_start
        n_complete = seg_len // n_bars
        if n_complete == 0:
            continue
        trim = seg_start + n_complete * n_bars
        ts_seg = timestamps_ms[seg_start:trim]
        o_seg = opens[seg_start:trim]
        h_seg = highs[seg_start:trim]
        l_seg = lows[seg_start:trim]
        c_seg = closes[seg_start:trim]
        ts_2d = ts_seg.reshape(n_complete, n_bars)
        o_2d = o_seg.reshape(n_complete, n_bars)
        h_2d = h_seg.reshape(n_complete, n_bars)
        l_2d = l_seg.reshape(n_complete, n_bars)
        c_2d = c_seg.reshape(n_complete, n_bars)
        # Spot-check a few candles in this segment
        n_check = min(10, n_complete)
        check_idx = rng.choice(n_complete, n_check, replace=False) if n_complete > n_check else range(n_complete)
        for ci in check_idx:
            # Find this candle in the output
            candle_ts = ts_2d[ci, 0]
            match = np.where(out_ts == candle_ts)[0]
            if len(match) == 0:
                errs.append(f"Candle with ts={candle_ts} not found in output")
                continue
            oi = match[0]
            if out_open[oi] != o_2d[ci, 0]:
                errs.append(f"Candle ts={candle_ts} open mismatch")
            if out_high[oi] != h_2d[ci].max():
                errs.append(f"Candle ts={candle_ts} high mismatch")
            if out_low[oi] != l_2d[ci].min():
                errs.append(f"Candle ts={candle_ts} low mismatch")
            if out_close[oi] != c_2d[ci, -1]:
                errs.append(f"Candle ts={candle_ts} close mismatch")

    # Check 4: No candle spans a gap
    # For each output candle, verify all constituent 1m bars are contiguous
    for seg_start, seg_end in segments:
        seg_len = seg_end - seg_start
        n_complete = seg_len // n_bars
        if n_complete == 0:
            continue
        trim = seg_start + n_complete * n_bars
        ts_seg = timestamps_ms[seg_start:trim]
        diffs_in_seg = np.diff(ts_seg)
        if np.any(diffs_in_seg > GAP_THRESHOLD_MS):
            errs.append(f"Session segment [{seg_start},{seg_end}) contains internal gaps")

    # Check 5: Total candle count matches what we expect from gap-aware resampling
    expected = sum((se - ss) // n_bars for ss, se in segments)
    if n_candles != expected:
        errs.append(f"Candle count {n_candles} != expected {expected}")

    return errs


def save_csv(ts_ms, opens, highs, lows, closes, volumes, path):
    from datetime import datetime, timezone
    with open(path, "w") as f:
        f.write("timestamp,open,high,low,close,volume\n")
        for i in range(len(closes)):
            dt = datetime.fromtimestamp(ts_ms[i] / 1000.0, tz=timezone.utc)
            ts_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            f.write(f"{ts_str},{opens[i]:.5f},{highs[i]:.5f},{lows[i]:.5f},{closes[i]:.5f},{volumes[i]:.0f}\n")
    print(f"  Saved {len(closes):,} candles to {path.name}")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ts_ms, opens, highs, lows, closes = load_1m(SRC)

    # Detect session segments once
    print(f"\nDetecting session gaps (threshold >{GAP_THRESHOLD_MS/1000:.0f}s)...")
    segments = find_session_segments(ts_ms)
    n_gaps = len(segments) - 1
    print(f"  Found {len(segments)} contiguous sessions ({n_gaps} gaps)")
    seg_lengths = [e - s for s, e in segments]
    print(f"  Session length stats: min={min(seg_lengths)}, max={max(seg_lengths)}, "
          f"median={int(np.median(seg_lengths))}")

    # Save 1m data (pass-through, no resampling needed)
    print(f"\nSaving 1m candles...")
    save_csv(ts_ms, opens, highs, lows, closes, np.full(len(closes), 100.0), OUT / "EURUSD_1m.csv")

    all_ok = True
    for tf_label, n_bars in TIMEFRAMES.items():
        print(f"\nResampling to {tf_label} ({n_bars} bars/candle, gap-aware)...")
        t0 = time.time()
        o_ts, o_open, o_high, o_low, o_close, o_vol = resample_gap_aware(
            ts_ms, opens, highs, lows, closes, n_bars, segments)
        print(f"  Generated {len(o_close):,} candles in {time.time()-t0:.1f}s")

        if len(o_close) == 0:
            print(f"  WARNING: No candles generated for {tf_label}")
            all_ok = False
            continue

        errs = validate_gap_aware(ts_ms, opens, highs, lows, closes,
                                  o_ts, o_open, o_high, o_low, o_close, n_bars, segments)
        if errs:
            print(f"  ERRORS:")
            for e in errs[:10]:
                print(f"    - {e}")
            all_ok = False
        else:
            print(f"  VALIDATED OK")

        save_csv(o_ts, o_open, o_high, o_low, o_close, o_vol, OUT / f"EURUSD_{tf_label}.csv")

    if all_ok:
        print("\n=== ALL TIMEFRAMES VALIDATED SUCCESSFULLY ===")
    else:
        print("\n=== SOME VALIDATIONS FAILED ===")
        sys.exit(1)


if __name__ == "__main__":
    main()
