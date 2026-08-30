#!/usr/bin/env python3
"""
Data Validation Experiment — lse-data vs TrustLedger (SMALL SAMPLE).

PURPOSE
  Determine whether Phase 10D's 161,153-bar / 103-trade result is a genuine
  strategy characteristic or a data/configuration artifact, by comparing a
  small independent EUR/USD H1 sample from lse-data against the same window
  from TrustLedger's data/multi_tf/EURUSD_1H.csv.

CONSTRAINTS
  - DO NOT integrate lse-data into production.
  - DO NOT modify Phase 10 strategy logic / thresholds.
  - Read-only validation; STOP after producing the plan + this script.
  - Strategy replay uses frozen TopBottomStrategy defaults via BacktestRunner.

USAGE
  python3 scripts/validate_lse_data.py                  # structural + OHLC only
  python3 scripts/validate_lse_data.py --run-strategy   # + strategy replay
  python3 scripts/validate_lse_data.py --mock           # offline demo (no API key)
  python3 scripts/validate_lse_data.py --help

EXIT CODES
  0 success, 2 misconfiguration (missing key / bad window), 3 lse fetch error
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple, Optional

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = REPO_ROOT / "data" / "validation" / "lse_EURUSD_1H_2024-01.json"
TL_CSV = REPO_ROOT / "data" / "multi_tf" / "EURUSD_1H.csv"
sys.path.insert(0, str(REPO_ROOT))

# ---------------------------------------------------------------------------
# Timestamp helpers — normalize both sources to UTC-aware datetime
# ---------------------------------------------------------------------------

def parse_ts(s: str) -> datetime:
    """Parse either 'YYYY-MM-DD HH:MM:SS' or ISO-8601 with Z/+00:00 to UTC-aware."""
    raw = s.strip()
    # lse: "2024-01-02T00:00:00Z" or "2024-01-02 00:00:00Z" after isoify
    try:
        # handle Z
        if raw.endswith("Z"):
            raw_iso = raw[:-1] + "+00:00"
            dt = datetime.fromisoformat(raw_iso.replace(" ", "T"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        # handle +00:00 already
        if "+" in raw or raw.count("-") > 2:  # crude tz check
            dt = datetime.fromisoformat(raw.replace(" ", "T"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        # naive "YYYY-MM-DD HH:MM:SS" — assume UTC (document the assumption)
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw.split(".")[0], fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        dt = datetime.fromisoformat(raw.replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception as e:
        raise ValueError(f"Cannot parse timestamp {s!r}: {e}")


def normalize_key(dt: datetime) -> str:
    """Canonical join key: UTC ISO with Z, minute precision kept."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# LSE fetch (paged) + cache
# ---------------------------------------------------------------------------

def fetch_lse_candles_paged(
    symbol: str = "EUR/USD",
    timeframe: str = "1h",
    start: str = "2024-01-01",
    end: str = "2024-01-31",
    verbose: bool = True,
) -> List[Dict]:
    """Fetch candles from lse, paging with start/end to stay under 5000-row cap."""
    try:
        from lse import LSE, LSEError  # type: ignore
    except ImportError:
        raise ImportError("lse-data not installed. Run: pip install lse-data")

    api_key = os.environ.get("LSE_API_KEY")
    if not api_key:
        # also check REPO_ROOT/.env
        env_path = REPO_ROOT / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.strip().startswith("LSE_API_KEY"):
                    try:
                        api_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    except Exception:
                        pass
        if not api_key:
            raise RuntimeError(
                "LSE_API_KEY not set. Set env var LSE_API_KEY or add to .env. "
                "Get a key at https://londonstrategicedge.com/data — "
                "or run with --mock for offline demo."
            )

    client = LSE(api_key=api_key, timeout=60)
    all_rows: List[Dict] = []
    cursor = start
    page = 0
    while True:
        page += 1
        if verbose:
            print(f"  [lse] page {page}: candles({symbol!r}, {timeframe!r}, start={cursor!r}, end={end!r}) ...", flush=True)
        try:
            rows = client.candles(symbol, timeframe, start=cursor, end=end, limit=5000, order="asc")
        except Exception as e:  # LSEError
            raise RuntimeError(f"lse candles() failed on page {page}: {e}") from e
        if not rows:
            break
        all_rows.extend(rows)
        if len(rows) < 5000:
            break
        # advance cursor past last timestamp to avoid infinite loop
        last_ts = rows[-1].get("timestamp") or rows[-1].get("ts") or ""
        try:
            last_dt = parse_ts(str(last_ts))
            nxt = last_dt + timedelta(hours=1)
            cursor = nxt.strftime("%Y-%m-%dT%H:%M:%SZ")
            # safety: if cursor >= end, stop
            if parse_ts(cursor) > parse_ts(end):
                break
        except Exception:
            break
        if page > 50:
            print("  [lse] paging guard: >50 pages, stopping.", file=sys.stderr)
            break
    if verbose:
        print(f"  [lse] total rows fetched: {len(all_rows)}")
    return all_rows


def load_cached_lse(path: Path) -> Optional[List[Dict]]:
    if path.exists():
        try:
            data = json.loads(path.read_text())
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and "rows" in data:
                return data["rows"]
        except Exception:
            return None
    return None


def save_cached_lse(path: Path, rows: List[Dict], start: str, end: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"symbol": "EUR/USD", "timeframe": "1h", "start": start, "end": end,
               "fetched_at": datetime.now(timezone.utc).isoformat(), "rows": rows}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2))
    tmp.replace(path)
    print(f"  [cache] saved {len(rows)} rows → {path}")


# ---------------------------------------------------------------------------
# TrustLedger slice
# ---------------------------------------------------------------------------

def load_trustledger_slice(start: str, end: str, csv_path: Path = TL_CSV) -> List[Dict]:
    """Load TL CSV and filter to [start, end] inclusive (UTC). Returns list of dicts
    with keys timestamp, open, high, low, close, volume (floats)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"TrustLedger CSV not found: {csv_path}")
    start_dt = parse_ts(start)
    end_dt = parse_ts(end) + timedelta(days=1) - timedelta(seconds=1)  # inclusive end day
    # if end is like 2024-01-31, include full day; if it already has time, keep as-is
    if "T" in end or ":" in end:
        end_dt = parse_ts(end)
        # if end has no time, the above already added; but if end is date-only we want EOD
        if len(end.strip()) <= 10:
            end_dt = parse_ts(end) + timedelta(days=1) - timedelta(seconds=1)

    rows: List[Dict] = []
    with open(csv_path, "r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cmap = {c.strip().lower(): c for c in (reader.fieldnames or [])}
        ts_col = cmap.get("timestamp", "timestamp")
        for row in reader:
            try:
                ts_raw = row[ts_col].strip()
                dt = parse_ts(ts_raw)
                if dt < start_dt or dt > end_dt:
                    continue
                rows.append({
                    "timestamp": ts_raw,
                    "_dt": dt,
                    "open": float(row[cmap.get("open", "open")]),
                    "high": float(row[cmap.get("high", "high")]),
                    "low": float(row[cmap.get("low", "low")]),
                    "close": float(row[cmap.get("close", "close")]),
                    "volume": float(row[cmap.get("volume", "volume")] ) if cmap.get("volume") and row.get(cmap["volume"], "").strip() else 60.0,
                })
            except Exception:
                continue
    # ensure sorted
    rows.sort(key=lambda r: r["_dt"])
    return rows


# ---------------------------------------------------------------------------
# Structural diagnostics
# ---------------------------------------------------------------------------

def price_precision(values: List[float]) -> int:
    """Max decimal places observed in string repr (heuristic)."""
    max_p = 0
    for v in values:
        s = f"{v:.10f}".rstrip("0").rstrip(".")
        if "." in s:
            max_p = max(max_p, len(s.split(".")[1]))
    return max_p


def describe_bars(rows: List[Dict], label: str) -> Dict:
    """rows: list with timestamp/_dt/open/high/low/close."""
    if not rows:
        return {"label": label, "row_count": 0}
    dts = [r["_dt"] for r in rows]
    keys = [normalize_key(d) for d in dts]
    uniq = len(set(keys))
    dup = len(rows) - uniq
    o_vals = [r["open"] for r in rows]
    h_vals = [r["high"] for r in rows]
    l_vals = [r["low"] for r in rows]
    c_vals = [r["close"] for r in rows]
    # gaps > 1h + 5min tolerance
    gaps = []
    for i in range(1, len(dts)):
        diff = (dts[i] - dts[i-1]).total_seconds()
        if diff > 3900:  # 65 min
            gaps.append((normalize_key(dts[i-1]), normalize_key(dts[i]), diff))
    # weekday histogram
    wd = Counter(d.weekday() for d in dts)  # 0=Mon
    return {
        "label": label,
        "row_count": len(rows),
        "first": normalize_key(min(dts)),
        "last": normalize_key(max(dts)),
        "first_raw": rows[0]["timestamp"],
        "last_raw": rows[-1]["timestamp"],
        "unique_timestamps": uniq,
        "duplicate_timestamps": dup,
        "gaps": gaps,
        "gap_count": len(gaps),
        "weekday_counts": dict(wd),
        "price_precision": price_precision(o_vals + h_vals + l_vals + c_vals),
        "ohlc_min": {"open": min(o_vals), "high": min(h_vals), "low": min(l_vals), "close": min(c_vals)},
        "ohlc_max": {"open": max(o_vals), "high": max(h_vals), "low": max(l_vals), "close": max(c_vals)},
        "ohlc_mean": {"open": sum(o_vals)/len(o_vals), "high": sum(h_vals)/len(h_vals), "low": sum(l_vals)/len(l_vals), "close": sum(c_vals)/len(c_vals)},
    }


def normalize_lse_rows(raw_rows: List[Dict]) -> List[Dict]:
    """Map lse candle dicts to same shape as TL slice (with _dt)."""
    out: List[Dict] = []
    for r in raw_rows:
        ts_raw = r.get("timestamp") or r.get("ts") or r.get("minute") or ""
        if not ts_raw:
            continue
        try:
            dt = parse_ts(str(ts_raw))
        except Exception:
            continue
        try:
            out.append({
                "timestamp": str(ts_raw),
                "_dt": dt,
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r.get("volume", 0.0)),
            })
        except Exception:
            continue
    out.sort(key=lambda x: x["_dt"])
    return out


def print_structural(desc: Dict) -> None:
    print(f"\n  [{desc['label']}]")
    print(f"    row_count            : {desc['row_count']}")
    print(f"    first / last (UTC)   : {desc.get('first','-')} → {desc.get('last','-')}")
    print(f"    first_raw / last_raw : {desc.get('first_raw','-')} → {desc.get('last_raw','-')}")
    print(f"    unique_timestamps    : {desc.get('unique_timestamps','-')}")
    print(f"    duplicate_timestamps : {desc.get('duplicate_timestamps','-')}")
    print(f"    gap_count (>65min)   : {desc.get('gap_count','-')}")
    if desc.get("gaps"):
        for a, b, s in desc["gaps"][:10]:
            hrs = s/3600
            print(f"      gap {a} → {b}  ({hrs:.1f}h)")
        if len(desc["gaps"]) > 10:
            print(f"      ... and {len(desc['gaps'])-10} more gaps")
    print(f"    weekday_counts (Mon=0): {desc.get('weekday_counts','-')}")
    print(f"    price_precision (dec): {desc.get('price_precision','-')}")
    if "ohlc_mean" in desc:
        print(f"    ohlc_mean            : open {desc['ohlc_mean']['open']:.5f}  high {desc['ohlc_mean']['high']:.5f}  low {desc['ohlc_mean']['low']:.5f}  close {desc['ohlc_mean']['close']:.5f}")


def ohlc_comparison(lse_rows: List[Dict], tl_rows: List[Dict]) -> None:
    """Inner join on UTC key, then per-field diff stats."""
    print("\n  [OHLC comparison — overlapping timestamps only]")
    if not lse_rows or not tl_rows:
        print("    (one side empty — skipping)")
        return
    lse_map = {normalize_key(r["_dt"]): r for r in lse_rows}
    tl_map = {normalize_key(r["_dt"]): r for r in tl_rows}
    overlap_keys = sorted(set(lse_map) & set(tl_map))
    lse_only = len(lse_map) - len(overlap_keys)
    tl_only = len(tl_map) - len(overlap_keys)
    print(f"    overlap (both) : {len(overlap_keys)}")
    print(f"    lse_only       : {lse_only}")
    print(f"    tl_only        : {tl_only}")
    if not overlap_keys:
        print("    (no overlapping timestamps — check window/timezone)")
        # show a few keys from each side for debugging
        print(f"    lse sample keys: {sorted(lse_map.keys())[:3]}")
        print(f"    tl  sample keys: {sorted(tl_map.keys())[:3]}")
        return
    for field in ("open", "high", "low", "close"):
        diffs = [abs(lse_map[k][field] - tl_map[k][field]) for k in overlap_keys]
        diffs_sorted = sorted(diffs)
        mean_ae = sum(diffs)/len(diffs) if diffs else 0.0
        max_ae = max(diffs) if diffs else 0.0
        p95 = diffs_sorted[int(len(diffs_sorted)*0.95)] if diffs_sorted else 0.0
        # Pearson r
        xs = [lse_map[k][field] for k in overlap_keys]
        ys = [tl_map[k][field] for k in overlap_keys]
        r = pearson(xs, ys)
        print(f"    {field:5s}  meanAE {mean_ae:.6f}  maxAE {max_ae:.6f}  p95 {p95:.6f}  r {r:.6f}" if not math.isnan(r) else f"    {field:5s}  meanAE {mean_ae:.6f}  maxAE {max_ae:.6f}  p95 {p95:.6f}  r nan")


def pearson(xs: List[float], ys: List[float]) -> float:
    n = len(xs)
    if n < 2:
        return float("nan")
    mx = sum(xs)/n
    my = sum(ys)/n
    num = sum((x-mx)*(y-my) for x, y in zip(xs, ys))
    den_x = sum((x-mx)**2 for x in xs)
    den_y = sum((y-my)**2 for y in ys)
    den = math.sqrt(den_x * den_y)
    return num/den if den != 0 else float("nan")


# ---------------------------------------------------------------------------
# 1m → 1H aggregation helper (for optional validation of vault aggregation)
# ---------------------------------------------------------------------------

def aggregate_1m_to_1h(bars_1m: List[Dict]) -> List[Dict]:
    """Aggregate 1m dicts (with _dt) to H1: open=first, high=max, low=min, close=last, volume=sum."""
    from collections import defaultdict
    buckets: Dict[str, List[Dict]] = defaultdict(list)
    for r in bars_1m:
        # bucket key: YYYY-MM-DDTHH:00:00Z
        dt = r["_dt"]
        key = dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        buckets[normalize_key(key)].append(r)
    out: List[Dict] = []
    for k in sorted(buckets):
        group = sorted(buckets[k], key=lambda x: x["_dt"])
        out.append({
            "timestamp": k,
            "_dt": parse_ts(k),
            "open": group[0]["open"],
            "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group),
            "close": group[-1]["close"],
            "volume": sum(x.get("volume", 0) for x in group),
        })
    return out


# ---------------------------------------------------------------------------
# Strategy replay (frozen TopBottomStrategy via BacktestRunner)
# ---------------------------------------------------------------------------

def to_bar_series(rows: List[Dict], symbol: str = "EURUSD", timeframe: str = "1H"):
    """Convert normalized rows to BarSeries."""
    from state.replay_state import OHLCVBar
    from backtest.bar_series import BarSeries
    bars = []
    for r in rows:
        # replay expects timestamp as string; keep normalized Z form
        bars.append(OHLCVBar(
            timestamp=normalize_key(r["_dt"]),
            open=float(r["open"]),
            high=float(r["high"]),
            low=float(r["low"]),
            close=float(r["close"]),
            volume=float(r.get("volume", 60.0)),
        ))
    return BarSeries.from_list(bars, symbol=symbol, timeframe=timeframe)


def run_strategy_on_bars(bar_series, label: str):
    """Run frozen TopBottomStrategy on a BarSeries; return (results, signal_counts)."""
    from backtest.runner import BacktestConfig, BacktestRunner
    from backtest.execution_simulator import ExecutionConfig
    from backtest.portfolio_risk_engine import RiskConfig
    from backtest.top_bottom_strategy import TopBottomStrategy

    # Frozen defaults — must match backtest/top_bottom_strategy.py defaults
    strategy = TopBottomStrategy(
        volatility=110, stop_loss=800, take_profit=300,
        max_spread=50.0, magic=888999, lots=0.1,
        compound_interest=False, risk=40,
        bb_period=20, bb_dev=2.0, wpr_period=110,
        bb_width_min=150, bb_width_max=1000,
        wpr_oversold=95, wpr_overbought=5,
    )
    config = BacktestConfig(
        symbol=bar_series.symbol,
        timeframe=bar_series.timeframe,
        date_range=(bar_series[0].timestamp, bar_series[-1].timestamp) if len(bar_series) else ("", ""),
        strategy_name=strategy.name,
        strategy_params={},  # frozen
        execution=ExecutionConfig(spread_points=0, commission_per_lot=0.0),
        risk=RiskConfig(initial_balance=10000.0, max_positions=1),
        fill_mode="BAR_CLOSE",
    )
    runner = BacktestRunner(config=config, strategy=strategy, data=bar_series)
    results = runner.run(experiment_id=f"VALIDATE-{label}", data_hash=label)
    # Count candidate signals = trades + rejected + internal? BacktestRunner currently
    # exposes rejected_signals only when a SignalFilter is present. For baseline,
    # count orders via strategy internals would need instrumentation. We report
    # trades + signal timestamps we can derive.
    return results


def print_strategy_comparison(res_lse, res_tl) -> None:
    print("\n  [Strategy replay — TopBottomStrategy FROZEN params, BAR_CLOSE]")
    print(f"    {'Metric':<22} {'LSE H1':>14} {'TrustLedger':>14} {'Δ':>12}")
    print("    " + "-"*66)
    def row(name, a, b, fmt="{:.2f}"):
        try:
            delta = a - b
            print(f"    {name:<22} {fmt.format(a):>14} {fmt.format(b):>14} {fmt.format(delta):>12}")
        except Exception:
            print(f"    {name:<22} {str(a):>14} {str(b):>14} {'-':>12}")
    row("trades", res_lse.total_trades, res_tl.total_trades, fmt="{:d}")
    row("winning", res_lse.winning_trades, res_tl.winning_trades, fmt="{:d}")
    row("losing", res_lse.losing_trades, res_tl.losing_trades, fmt="{:d}")
    row("win_rate", res_lse.win_rate, res_tl.win_rate, fmt="{:.4f}")
    row("net_pnl", res_lse.net_pnl, res_tl.net_pnl, fmt="{:.2f}")
    row("gross_profit", res_lse.gross_profit, res_tl.gross_profit, fmt="{:.2f}")
    row("gross_loss", res_lse.gross_loss, res_tl.gross_loss, fmt="{:.2f}")
    row("profit_factor", res_lse.profit_factor, res_tl.profit_factor, fmt="{:.4f}")
    row("expectancy", res_lse.expectancy, res_tl.expectancy, fmt="{:.4f}")
    row("max_drawdown", res_lse.max_drawdown, res_tl.max_drawdown, fmt="{:.2f}")
    row("max_dd_pct", res_lse.max_drawdown_pct, res_tl.max_drawdown_pct, fmt="{:.4f}")
    # Analytics Sharpe if available via AnalyticsEngine (not in BacktestResults directly)
    try:
        from backtest.analytics import AnalyticsEngine
        eng = AnalyticsEngine()
        m_lse = eng.compute_financial_metrics(res_lse.trades, res_lse.equity_curve)
        m_tl = eng.compute_financial_metrics(res_tl.trades, res_tl.equity_curve)
        row("sharpe", m_lse.sharpe_ratio, m_tl.sharpe_ratio, fmt="{:.4f}")
        row("sortino", m_lse.sortino_ratio, m_tl.sortino_ratio, fmt="{:.4f}")
    except Exception:
        pass
    # signal timestamps overlap (from trades entry timestamps as proxy if signal log empty)
    try:
        lse_entries = sorted(t.entry_time for t in res_lse.trades)
        tl_entries  = sorted(t.entry_time for t in res_tl.trades)
        overlap = len(set(lse_entries) & set(tl_entries))
        print(f"\n    trade entry overlap (Jaccard proxy): {overlap} / LSE {len(lse_entries)} / TL {len(tl_entries)}")
        if lse_entries[:3] or tl_entries[:3]:
            print(f"    LSE entries sample: {lse_entries[:3]}")
            print(f"    TL  entries sample: {tl_entries[:3]}")
        # BUY/SELL split
        for label, trades in [("LSE", res_lse.trades), ("TL", res_tl.trades)]:
            buys = sum(1 for t in trades if getattr(t, 'side', '') == 'BUY' or getattr(t, 'direction', '') == 'BUY' or getattr(t, 'entry_side','')=='BUY')
            sells = len(trades) - buys
            # fallback: infer from pnl sign not reliable; just report total if side missing
            if buys+sells == len(trades):
                print(f"    {label} BUY/SELL: {buys} / {sells}")
    except Exception as e:
        print(f"    (trade overlap calc failed: {e})")


# ---------------------------------------------------------------------------
# Mock fixture (offline demo)
# ---------------------------------------------------------------------------

def mock_lse_rows(start: str, end: str) -> List[Dict]:
    """Generate a tiny synthetic LSE-like sample for --mock offline demo."""
    import random
    random.seed(42)
    start_dt = parse_ts(start)
    end_dt = parse_ts(end + "T23:00:00Z") if len(end.strip()) <= 10 else parse_ts(end)
    rows: List[Dict] = []
    cur = start_dt
    price = 1.08
    while cur <= end_dt:
        if cur.weekday() < 5:  # Mon-Fri only (FX weekend gap)
            # skip 22:00 UTC Sat → 22:00 UTC Sun equivalent; simplified: no Sat/Sun
            o = price + random.uniform(-0.0005, 0.0005)
            h = o + random.uniform(0, 0.001)
            l = o - random.uniform(0, 0.001)
            c = (h + l) / 2 + random.uniform(-0.0003, 0.0003)
            # clamp
            h = max(o, c, h); l = min(o, c, l)
            rows.append({"timestamp": normalize_key(cur), "open": o, "high": h, "low": l, "close": c, "volume": 0.0})
            price = c
        cur += timedelta(hours=1)
        if len(rows) > 600:
            break
    return rows


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Validate lse-data H1 vs TrustLedger H1 (small sample)")
    ap.add_argument("--start", default="2024-01-01", help="Window start (YYYY-MM-DD or ISO)")
    ap.add_argument("--end", default="2024-01-31", help="Window end inclusive (YYYY-MM-DD or ISO)")
    ap.add_argument("--cache", default=str(DEFAULT_CACHE), help="Path to LSE JSON cache")
    ap.add_argument("--refresh", action="store_true", help="Ignore cache and re-fetch from LSE")
    ap.add_argument("--mock", action="store_true", help="Offline mock (no API key, synthetic LSE data)")
    ap.add_argument("--run-strategy", action="store_true", help="Also replay TopBottomStrategy on both series (frozen params)")
    ap.add_argument("--timeframe", default="1h", help="LSE timeframe (default 1h)")
    args = ap.parse_args()

    print("="*72)
    print("DATA VALIDATION — lse-data vs TrustLedger (SMALL SAMPLE)")
    print("="*72)
    print(f"Window     : {args.start} → {args.end}  (timeframe {args.timeframe})")
    print(f"TL source  : {TL_CSV}")
    print(f"LSE cache  : {args.cache}  (--refresh to re-fetch)")
    print(f"Mode       : {'MOCK (synthetic)' if args.mock else 'LIVE (lse API or cache)'}")
    if args.run_strategy:
        print("Strategy   : TopBottomStrategy FROZEN defaults, BAR_CLOSE, no tuning")

    # ---- LSE side ----
    cache_path = Path(args.cache)
    lse_raw: Optional[List[Dict]] = None
    if not args.refresh:
        lse_raw = load_cached_lse(cache_path)
        if lse_raw is not None:
            print(f"\n[cache] loaded {len(lse_raw)} rows from {cache_path}")
            # unwrap payload vs plain list
            if lse_raw and isinstance(lse_raw[0], dict) and "rows" not in lse_raw[0]:
                pass  # plain list
    if lse_raw is None:
        if args.mock:
            print("\n[mock] generating synthetic LSE H1 sample (seed=42)...")
            lse_raw = mock_lse_rows(args.start, args.end)
            print(f"[mock] generated {len(lse_raw)} rows")
        else:
            try:
                print("\n[lse] fetching from vault (paged, 5k cap)...")
                lse_raw = fetch_lse_candles_paged("EUR/USD", args.timeframe, args.start, args.end, verbose=True)
                save_cached_lse(cache_path, lse_raw, args.start, args.end)
            except ImportError as e:
                print(f"\n[error] {e}", file=sys.stderr)
                return 3
            except RuntimeError as e:
                print(f"\n[error] {e}", file=sys.stderr)
                # if cache exists, fall back to it
                cached = load_cached_lse(cache_path)
                if cached is not None:
                    print(f"[fallback] using cached {len(cached)} rows from {cache_path}", file=sys.stderr)
                    lse_raw = cached
                else:
                    print("[hint] Run with --mock for offline demo, or set LSE_API_KEY.", file=sys.stderr)
                    return 2
            except Exception as e:
                print(f"\n[error] LSE fetch failed: {e}", file=sys.stderr)
                return 3

    # Normalize LSE rows
    # lse cache payload wraps rows in dict; handle both
    if lse_raw and isinstance(lse_raw[0], dict) and "timestamp" not in lse_raw[0] and "rows" in lse_raw[0]:
        lse_raw = lse_raw[0]["rows"]  # shouldn't happen due to load_cached_lse, but be safe
    # detect wrapped payload (dict with rows)
    if isinstance(lse_raw, dict):
        lse_raw = lse_raw.get("rows", [])
    lse_rows = normalize_lse_rows(lse_raw if isinstance(lse_raw, list) else [])
    print(f"[lse] normalized {len(lse_rows)} H1 rows")

    # ---- TrustLedger side ----
    try:
        tl_rows = load_trustledger_slice(args.start, args.end, TL_CSV)
    except FileNotFoundError as e:
        print(f"\n[error] {e}", file=sys.stderr)
        return 2
    print(f"[tl ] loaded {len(tl_rows)} H1 rows from TrustLedger CSV (same window)")

    # ---- Structural ----
    print("\n" + "-"*72)
    print("STRUCTURAL COMPARISON (per-source, then cross-source)")
    print("-"*72)
    desc_lse = describe_bars(lse_rows, "LSE H1 (server-aggregated, UTC Z)")
    desc_tl  = describe_bars(tl_rows,  "TrustLedger H1 (CSV, naive→UTC)")
    print_structural(desc_lse)
    print_structural(desc_tl)

    # Cross-source structural deltas
    print("\n  [Cross-source deltas]")
    print(f"    row_count Δ (LSE - TL)          : {desc_lse['row_count'] - desc_tl['row_count']}")
    print(f"    duplicate Δ                     : {desc_lse['duplicate_timestamps'] - desc_tl['duplicate_timestamps']}")
    print(f"    gap_count Δ                     : {desc_lse['gap_count'] - desc_tl['gap_count']}")
    # timezone note
    lse_has_z = any("Z" in r["timestamp"] or "+" in r["timestamp"] for r in (lse_raw if isinstance(lse_raw, list) else [])[:5])
    tl_has_z  = any("Z" in r["timestamp"] or "T" in r["timestamp"] for r in tl_rows[:5])
    print(f"    timezone: LSE has Z/tz={lse_has_z}  TL has Z/tz={tl_has_z}  (both normalized to UTC for comparison)")

    # ---- OHLC ----
    print("\n" + "-"*72)
    print("OHLC COMPARISON")
    print("-"*72)
    ohlc_comparison(lse_rows, tl_rows)

    # ---- Strategy replay ----
    if args.run_strategy:
        print("\n" + "-"*72)
        print("STRATEGY REPLAY (FROZEN — no optimization, no threshold change)")
        print("-"*72)
        if len(lse_rows) < 120 or len(tl_rows) < 120:
            print("  [skip] Need ≥120 bars for WPR(110)+BB(20) warmup; window too short for both sides.")
            print(f"         LSE {len(lse_rows)} / TL {len(tl_rows)} — extend window or check data.")
        else:
            try:
                bs_lse = to_bar_series(lse_rows, symbol="EURUSD", timeframe="1H")
                bs_tl  = to_bar_series(tl_rows,  symbol="EURUSD", timeframe="1H")
                print(f"  LSE BarSeries : {bs_lse}")
                print(f"  TL  BarSeries : {bs_tl}")
                print(f"  Running TopBottomStrategy FROZEN on both (this may take a moment)...")
                res_lse = run_strategy_on_bars(bs_lse, "LSE")
                res_tl  = run_strategy_on_bars(bs_tl,  "TL")
                print_strategy_comparison(res_lse, res_tl)
                print("\n  Interpretation (no superiority claim):")
                print("    - If row counts/OHLC/strategy align → 103-trade pattern not contradicted (genuine for window).")
                print("    - If structural diverges (dups/gaps/OHLC) → flag data hygiene, not strategy.")
                print("    - If both clean but strategy diverges → flag data-sensitivity / overfit.")
            except Exception as e:
                print(f"  [error] strategy replay failed: {e}", file=sys.stderr)
                import traceback; traceback.print_exc()
                return 3
    else:
        print("\n  (strategy replay skipped — pass --run-strategy to enable)")

    print("\n" + "="*72)
    print("VALIDATION DONE — no production integration performed.")
    print("Next step (separate approval): execute with live LSE key, then file")
    print("reports/data_validation_lse_results.md with observed numbers only.")
    print("="*72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
