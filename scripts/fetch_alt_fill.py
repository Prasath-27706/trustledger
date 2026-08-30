#!/usr/bin/env python3
"""Fetch alternate-source (Yahoo Finance) EURUSD bars for periods where the
Dukascopy archive is missing data (flat gap-filled candles in the M1 store).

Writes a small JSON store: data/m1/{SYMBOL}_alt.json
  {
    "symbol": "EURUSD",
    "source": "Yahoo Finance (query1.finance.yahoo.com)",
    "tz": "store-convention (UTC + 5:30)",
    "h1":  [ { "ts": "2024-12-02 05:30:00", "o":..,"h":..,"l":..,"c":..,"v":.. }, ... ],
    "d1":  [ ... ],
  }

Timestamps are shifted +5:30 so they line up with the existing (IST-shifted)
M1 store, letting the resampler bucket them identically.
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "m1"

# Known missing windows (Dukascopy archive gaps). Store-convention times:
#   - The Dec 2-6 2024 trading week: dukascopy has ~1 min/day at M1, no H1,
#     no D1. Yahoo H1 covers it.
#   - Scattered short weekday runs in 2004/2005/2009/2015: Yahoo intraday is
#     limited to the last 730 days, so only D1 can be filled for those.
MISSING_WEEKS = [
    # (utc_date_start, utc_date_end_exclusive, granularity)
    ("2024-12-02", "2024-12-07", "h1"),
]
MISSING_DAYS = [
    # scattered weekday flat runs that Yahoo can only fill at D1
    ("2004-03-30", "2004-03-31"),
    ("2005-01-18", "2005-01-19"),
    ("2009-08-19", "2009-08-20"),
    ("2015-05-06", "2015-05-07"),
]

STORE_SHIFT_H = 5
STORE_SHIFT_M = 30


def _utc_epoch(y, m, d):
    import datetime
    return int(datetime.datetime(y, m, d, tzinfo=datetime.timezone.utc).timestamp())


def _fetch_yahoo(symbol, p1, p2, interval):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?period1={p1}&period2={p2}&interval={interval}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            res = data.get("chart", {}).get("result")
            if not res:
                raise RuntimeError(data.get("chart", {}).get("error"))
            return res[0]
        except Exception as e:
            if attempt == 3:
                raise
            print(f"  retry {attempt + 1}: {e}")
            time.sleep(2)


def _shift_store(ts_utc):
    import datetime
    dt = datetime.datetime.fromtimestamp(ts_utc, tz=datetime.timezone.utc)
    dt = dt.replace(tzinfo=None)
    shifted = dt + datetime.timedelta(hours=STORE_SHIFT_H, minutes=STORE_SHIFT_M)
    return shifted.strftime("%Y-%m-%d %H:%M:%S")


def fetch_h1(symbol, d_start, d_end):
    y1, m1, d1 = map(int, d_start.split("-"))
    y2, m2, d2 = map(int, d_end.split("-"))
    p1 = _utc_epoch(y1, m1, d1)
    p2 = _utc_epoch(y2, m2, d2)
    print(f"Fetching {symbol} H1 {d_start}..{d_end}")
    res = _fetch_yahoo(symbol, p1, p2, "1h")
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]
    bars = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if o is None or c is None:
            continue
        bars.append({
            "ts": _shift_store(t),
            "o": float(o), "h": float(h), "l": float(l), "c": float(c),
            "v": float(q["volume"][i] or 0.0),
        })
    print(f"  -> {len(bars)} H1 bars")
    return bars


def fetch_d1(symbol, d_start, d_end):
    y1, m1, d1 = map(int, d_start.split("-"))
    y2, m2, d2 = map(int, d_end.split("-"))
    p1 = _utc_epoch(y1, m1, d1)
    p2 = _utc_epoch(y2, m2, d2)
    print(f"Fetching {symbol} D1 {d_start}..{d_end}")
    res = _fetch_yahoo(symbol, p1, p2, "1d")
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]
    bars = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if o is None or c is None:
            continue
        bars.append({
            "ts": _shift_store(t),
            "o": float(o), "h": float(h), "l": float(l), "c": float(c),
            "v": float(q["volume"][i] or 0.0),
        })
    print(f"  -> {len(bars)} D1 bars")
    return bars


def main():
    symbol = sys.argv[1] if len(sys.argv) > 1 else "EURUSD"
    yahoo_sym = symbol.replace(".m", "").replace(".std", "") + "=X"
    store = {
        "symbol": symbol,
        "source": "Yahoo Finance",
        "tz": "store-convention (UTC +5:30)",
        "h1": [],
        "d1": [],
    }
    for d_start, d_end, gran in MISSING_WEEKS:
        if gran == "h1":
            store["h1"].extend(fetch_h1(yahoo_sym, d_start, d_end))
        else:
            store["d1"].extend(fetch_d1(yahoo_sym, d_start, d_end))
        time.sleep(1)
    for d_start, d_end in MISSING_DAYS:
        store["d1"].extend(fetch_d1(yahoo_sym, d_start, d_end))
        time.sleep(1)

    store["h1"] = sorted(store["h1"], key=lambda b: b["ts"])
    store["d1"] = sorted(store["d1"], key=lambda b: b["ts"])

    OUT.mkdir(parents=True, exist_ok=True)
    out_path = OUT / f"{symbol.upper()}_alt.json"
    out_path.write_text(json.dumps(store, indent=2))
    print(f"Wrote {out_path} (h1={len(store['h1'])}, d1={len(store['d1'])})")


if __name__ == "__main__":
    main()
