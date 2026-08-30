#!/usr/bin/env python3
"""Download M1 data from Dukascopy and convert to Parquet.

Usage:
    python scripts/download_m1.py --symbol EURUSD --from 2003-01-01
    python scripts/download_m1.py --symbol EURUSD --from 2003-01-01 --to 2025-12-31
    python scripts/download_m1.py --symbol EURUSD GBPUSD USDJPY --from 2005-01-01

Requires: npx (Node.js) — installs dukascopy-node on first run.
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# project root (one level up from scripts/)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def download_m1(symbol: str, from_date: str, to_date: str, out_dir: str) -> Path:
    """Call dukascopy-node to download M1 CSV. Returns path to the CSV file."""
    sym = symbol.lower()
    cmd = [
        "npx", "-y", "dukascopy-node",
        "-i", sym,
        "-t", "m1",
        "-from", from_date,
        "-to", to_date,
        "-f", "csv",
        "-dir", out_dir,
        "-bs", "10",          # batch size: 10 files per request
        "-bp", "1500",        # pause between batches: 1.5s
    ]
    print(f"\n{'='*60}")
    print(f"Downloading {symbol} M1 from {from_date} to {to_date}")
    print(f"Command: {' '.join(cmd)}")
    print(f"{'='*60}\n")

    result = subprocess.run(cmd, capture_output=False, text=True)
    if result.returncode != 0:
        print(f"ERROR: dukascopy-node exited with code {result.returncode}", file=sys.stderr)
        sys.exit(1)

    # find the output CSV (dukascopy-node names it: {symbol}-m1-bid-{from}-{to}.csv)
    csv_path = Path(out_dir) / f"{sym}-m1-bid-{from_date}-{to_date}.csv"
    if not csv_path.exists():
        # try to find any CSV matching the symbol
        candidates = list(Path(out_dir).glob(f"{sym}*.csv"))
        if candidates:
            csv_path = candidates[0]
        else:
            print(f"ERROR: Expected CSV not found at {csv_path}", file=sys.stderr)
            sys.exit(1)

    size_mb = csv_path.stat().st_size / (1024 * 1024)
    print(f"\nDownloaded: {csv_path} ({size_mb:.1f} MB)")
    return csv_path


def convert_to_parquet(symbol: str, csv_path: Path) -> None:
    """Convert a downloaded CSV to Parquet via chunked streaming (OOM-safe)."""
    import time
    from datetime import datetime, timezone
    import pyarrow as pa
    import pyarrow.parquet as pq

    csv_path = Path(csv_path)
    out_path = Path(__file__).resolve().parent.parent / "data" / "m1" / f"{symbol.upper()}.parquet"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    CHUNK = 100_000
    writer = None
    ts_a, o_a, h_a, l_a, c_a, v_a = [], [], [], [], [], []
    total = 0
    t0 = time.time()

    def _parse_ms(s):
        v = float(s)
        if v > 1e12:
            v /= 1000.0
        # Timestamps in the Dukascopy CSV are true UTC epoch milliseconds.
        # Convert to UTC explicitly (datetime.fromtimestamp uses local tz and
        # would shift every stored row by the machine's UTC offset, e.g. +5:30).
        return datetime.fromtimestamp(v, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    with open(csv_path, "r") as f:
        header = f.readline()  # skip header
        for line in f:
            parts = line.strip().split(",")
            if len(parts) < 5:
                continue
            try:
                ts_a.append(_parse_ms(parts[0]))
                o_a.append(float(parts[1]))
                h_a.append(float(parts[2]))
                l_a.append(float(parts[3]))
                c_a.append(float(parts[4]))
                v_a.append(100.0)
            except (ValueError, OSError):
                continue
            total += 1

            if len(ts_a) >= CHUNK:
                tbl = pa.table({
                    "timestamp": pa.array(ts_a, type=pa.string()),
                    "open": pa.array(o_a, type=pa.float64()),
                    "high": pa.array(h_a, type=pa.float64()),
                    "low": pa.array(l_a, type=pa.float64()),
                    "close": pa.array(c_a, type=pa.float64()),
                    "volume": pa.array(v_a, type=pa.float64()),
                    "symbol": pa.array([symbol.upper()] * len(ts_a), type=pa.string()),
                })
                if writer is None:
                    writer = pq.ParquetWriter(str(out_path), tbl.schema, compression="zstd")
                writer.write_table(tbl)
                ts_a, o_a, h_a, l_a, c_a, v_a = [], [], [], [], [], []
                if total % 500_000 == 0:
                    print(f"  {total:,} rows written...")

    # flush remaining
    if ts_a:
        tbl = pa.table({
            "timestamp": pa.array(ts_a, type=pa.string()),
            "open": pa.array(o_a, type=pa.float64()),
            "high": pa.array(h_a, type=pa.float64()),
            "low": pa.array(l_a, type=pa.float64()),
            "close": pa.array(c_a, type=pa.float64()),
            "volume": pa.array(v_a, type=pa.float64()),
            "symbol": pa.array([symbol.upper()] * len(ts_a), type=pa.string()),
        })
        if writer is None:
            writer = pq.ParquetWriter(str(out_path), tbl.schema, compression="zstd")
        writer.write_table(tbl)

    if writer:
        writer.close()
    elapsed = time.time() - t0
    size_mb = out_path.stat().st_size / (1024 * 1024)
    print(f"Parquet: {total:,} rows → {out_path} ({size_mb:.1f} MB) in {elapsed:.1f}s")


def main():
    parser = argparse.ArgumentParser(description="Download M1 data from Dukascopy")
    parser.add_argument("--symbol", "-s", nargs="+", default=["EURUSD"],
                        help="Symbols to download (e.g. EURUSD GBPUSD USDJPY)")
    parser.add_argument("--from", dest="from_date", required=True,
                        help="Start date (YYYY-MM-DD)")
    parser.add_argument("--to", dest="to_date", default="2025-12-31",
                        help="End date (YYYY-MM-DD, default: 2025-12-31)")
    args = parser.parse_args()

    raw_dir = ROOT / "data" / "raw_m1"
    raw_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.time()
    for sym in args.symbol:
        csv_path = download_m1(sym, args.from_date, args.to_date, str(raw_dir))
        convert_to_parquet(sym, csv_path)

    elapsed = time.time() - t0
    print(f"\n{'='*60}")
    print(f"Done. {len(args.symbol)} symbol(s) processed in {elapsed:.0f}s.")
    print(f"Parquet files in: {ROOT / 'data' / 'm1'}")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
