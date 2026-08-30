# DATA VALIDATION EXPERIMENT — lse-data vs TrustLedger

**Date:** 2026-08-29
**Status:** PLAN + SMALL-DATA TEST SCRIPT (not yet executed — no production integration)
**Purpose:** Determine whether Phase 10D's `161,153 H1 bars / 103 trades` result is a genuine strategy characteristic or a data/configuration artifact.
**Constraint:** DO NOT integrate lse-data into production yet. This is a read-only validation.

---

## 0. Anomaly That Motivated This Experiment

| Source | Claim |
|---|---|
| Project documentation | source period is **2024–2025** (~2 years → ~12–17k H1 bars after weekends) |
| Phase 10D `data/multi_tf/EURUSD_1H.csv` on disk (2026-08-29) | `161,153` H1 rows, `2003-05-04 19:00:00 → 2025-12-30 23:00:00` — ~22 years |
| Conclusion | The file on disk is **not** the 2024–2025 window. The 103-trade result may be a function of a much longer (and possibly lower-quality) history. Independent validation required. |

This plan does **not** decide which source is correct. It measures divergence between two independent sources over the **same** window.

---

## 1. Official lse-data Research — 20-Point Investigation

All findings below are taken from the official repository `londonstrategicedge/lse-data` (`main` branch, `pyproject.toml` version `0.14.0`, PyPI `0.14.0` released 2026-07-07) and its source files `lse/client.py`, `lse/vault.py`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

| # | Question | Answer | Source / Evidence |
|---|---|---|---|
| 1 | **EUR/USD availability** | Yes. Symbol is `"EUR/USD"` (slash, upper-case). Listed under `catalog("forex")` / `dataset="fx"`. | `README: fine = client.candles("EUR/USD", "5s" …)`, `client.py: catalog()` categories include `forex`/`fx` |
| 2 | **Exact available history for EUR/USD** | **FX — full recorded tape back to 2009** (documented vault claim). `catalog()` / `datasets()` return per-symbol `first_tick` / `last_tick` to verify exactly. | `README` vault description: *"FX to 2009, crypto to 2017 … US stocks back to 2003"*; `client.py: VaultMixin.datasets()` returns `first_tick, last_tick, ticks` |
| 3 | **Tick history availability** | Yes — raw tick tape. `client.history("EUR/USD")` (default `timeframe="tick"`) exports all ticks as Parquet; also available via WebSocket `stream()`. | `vault.py: history(symbol, timeframe="tick")`; `README: df = client.history("EUR/USD") # the raw tick tape` |
| 4 | **1m history availability** | Yes. `client.candles("EUR/USD", "1m", start, end)` and `client.history("EUR/USD", timeframe="1m", …)`. | `client.py: candles()` docstring lists `"1m"` among 14 resolutions |
| 5 | **1H candle availability** | Yes. `client.candles("EUR/USD", "1h", …)` and `client.history("EUR/USD", timeframe="1h", …)`. | Same — 14 resolutions include `"1h"` |
| 6 | **Whether 1H candles are server-generated or locally aggregated** | **Server-generated / precomputed in the vault.** The vault holds precomputed candles at all 14 resolutions; `candles()` is a synchronous vault row query, `history()` is an async Parquet export job. Nothing is aggregated client-side. | `vault.py` module docstring: *"precomputed candles at fourteen resolutions"*; `CHANGELOG 0.14.0`: *"Every REST read is now served from the LSE vault … `candles()` accepts every vault resolution … and reaches the vault's full depth"*; `client.py: candles()` calls `_vault_rows("/candles", …)` |
| 7 | **Timestamp timezone / convention** | **UTC, ISO-8601 with explicit `Z`.** Vault emits `"YYYY-MM-DD hh:mm:ss[.ffffff]"`; client `_isoify()` rewrites to `"YYYY-MM-DDThh:mm:ssZ"`. Live `Tick.timestamp` is ISO-8601 string; `Tick.datetime` parses `Z → +00:00` timezone-aware. | `client.py: _TIME_KEYS, _isoify()`, `Tick.datetime` property |
| 8 | **Bid / ask availability** | **Live ticks: yes** (`Tick.bid`, `Tick.ask`). **Historical candles: no** — OHLCV candles carry only OHLC + volume (FX volume is `0.0`). No bid/ask per candle. | `client.py: @dataclass Tick {bid, ask}`; `client.py: candles()` comment *"fx candles carry no consolidated volume"*; no bid/ask fields in candle dict |
| 9 | **Tick fields available** | `symbol, price, bid, ask, volume, timestamp (ISO-8601 str), name, replay`; parsed helpers `datetime` (tz-aware), `OptionTick.underlying/right/strike/expiry/dte/premium/notional`. | `client.py: Tick, OptionTick` |
| 10 | **Missing-data behavior** | **Sparse — no row emitted for periods with no activity.** Weekend / holiday gaps produce no candle rows (visible as timestamp gaps). REST pagination uses `start`/`end` filters; missing intervals are not filled. Must be detected via gap analysis. | Inferred from `client.py: candles(start,end,limit,order)` paging model and vault query semantics; validated by gap detection in test script |
| 11 | **Pagination limits** | **Hard cap `5000` rows per REST call** (`min(limit, 5000)`). Page longer ranges with `start`/`end` windows. For bulk history use `history()` Parquet exports (no row cap, but hourly export budget). | `client.py: candles()` param `limit: int=5000` → `min(int(limit),5000)`; same for `_ref_rows()` / `series()` |
| 12 | **Bulk Parquet history** | Yes. `history(symbol, timeframe, start, end, dest, dataframe=True)` creates an async export job (`POST /vault/export`), polls (`/export/{job_id}`), downloads with resume (`Range` header) and returns a DataFrame when `lse-data[frames]` (pyarrow) is installed. `dataset(name)` does the same for reference datasets. | `vault.py: VaultMixin.history(), dataset(), _vault_wait(), _vault_download()` ; `README: Deep history as Parquet` |
| 13 | **Free-plan limits** | **One allowance shared between streaming and download.** `GET /vault/usage` reports current quota. `history()`/`dataset()` each cost one export job; plans include an **hourly export budget**. | `README: "Streaming and download share one allowance. GET /vault/usage … reports where you stand."`; `vault.py: history()` docstring |
| 14 | **API rate limits** | **Not published as fixed numbers.** Failures raise `LSEError(status, message)` (HTTP 429 when rate-limited). `LSEError` is the single error type for all REST/download failures. Timeouts also wrapped as `LSEError(0, …)` since 0.14.0. Client has `LSE(api_key, timeout=60)` (default 60s) to avoid deep-query timeouts. | `client.py: class LSEError, _vault_rows(), LSE.__init__(timeout=60)`; `CHANGELOG 0.14.0: "Timeouts … now raise LSEError"` |
| 15 | **Data licensing restrictions** | **MIT for the client code only — confers no rights in the data.** Full data terms at `https://londonstrategicedge.com/terms`. | `LICENSE` (MIT), `README Licence` section |
| 16 | **Whether research / model training is permitted** | **Yes — explicitly permitted, including for commercial purposes.** *"Data retrieved with an LSE key may be used for your own research, trading and model training, including for commercial purposes."* | `README Licence` paragraph, `LICENSE` preamble |
| 17 | **Whether commercial internal use is permitted** | **Yes — same clause as (16).** Commercial use is permitted as long as data is not redistributed. | `README Licence` — *"including for commercial purposes"* |
| 18 | **Whether redistribution is prohibited** | **Yes — strictly prohibited.** *"It may not be redistributed, resold, or otherwise made available to third parties, whether in bulk or by way of any competing feed, download service or interface sourced from LSE."* | `README Licence` final sentence |
| 19 | **API stability / version maturity** | **Beta, `0.14.0`** (PyPI classifier `Development Status :: 4 - Beta`). First release `0.1.0` on 2026-04-06 → 14 releases to `0.14.0` on 2026-07-07. Breaking vault migration in `0.14.0` (all REST reads moved from legacy `/iso` to `/vault`; old `get()` table names are shimmed). Signatures/row shapes are stable since migration. | `pyproject.toml`, PyPI release history, `CHANGELOG.md` 0.10.0–0.14.0 |
| 20 | **Exact Python API to retrieve EUR/USD data** | See §2 below. | `lse/__init__.py`, `lse/client.py`, `lse/vault.py`, `README Download history` |

---

## 2. Exact Python API Required (EUR/USD, H1 and 1m)

```python
# install
# pip install lse-data                  # REST + streaming
# pip install "lse-data[frames]"        # + DataFrame/Parquet (pyarrow)

from lse import LSE, LSEError

client = LSE(api_key="your_key")              # or env LSE_API_KEY
# alt: import os; os.environ["LSE_API_KEY"]="your_key"; client = LSE(timeout=60)

# --- interactive candles (≤5000 rows/page, page with start/end) ---
# 1H — 14 resolutions: 1s, 5s, 15s, 30s, 1m, 3m, 5m, 15m, 30m, 1h, 4h, 1d, 1w, 1mo
page = client.candles("EUR/USD", "1h", start="2024-01-01", end="2024-01-31", limit=5000, order="asc")
# returns: list[dict] with keys timestamp(ts→timestamp), open, high, low, close, volume, symbol, timeframe
# timestamp is ISO-8601 UTC with Z, e.g. "2024-01-02T00:00:00Z"

page_1m = client.candles("EUR/USD", "1m", start="2024-01-15", end="2024-01-16")

# --- bulk history as Parquet (no 5k cap, async export job) ---
df_1h = client.history("EUR/USD", timeframe="1h", start="2024-01-01", end="2024-01-31")  # DataFrame if frames installed
path  = client.history("EUR/USD", timeframe="1h", start="2024-01-01", end="2024-01-31", dataframe=False)  # file path

df_ticks = client.history("EUR/USD", timeframe="tick", start="2024-01-01", end="2024-01-02")

# --- discovery / verification ---
vault_meta = client.vault_meta()          # datasets, candle classes, timeframes
all_fx     = client.datasets("fx")        # or dataset="forex" depending on vault label — check both
catalog    = client.catalog("forex")      # 22k+ rows, needs API key since 0.14.0; fields: symbol,name,category,dataset,ticks,first,last
eur_row    = [r for r in catalog if r["symbol"]=="EUR/USD"][0]  # → first/last

# errors: one except covers everything
try:
    client.candles("EUR/USD", "1h")
except LSEError as e:
    print(e.status, e.message)   # 429 rate-limit, 401 bad key, 0 = timeout/transport
```

**Test-script alias:** `scripts/validate_lse_data.py --help` documents the same calls and adds paging helper `fetch_lse_candles_paged()`.

---

## 3. TrustLedger Data On Disk (Baseline)

| Property | Value (2026-08-29 inspection) |
|---|---|
| File | `data/multi_tf/EURUSD_1H.csv` |
| Header | `timestamp,open,high,low,close,volume` |
| First row | `2003-05-04 19:00:00,1.12292,1.12292,1.12292,1.12292,60` |
| Last row | `2025-12-30 23:00:00,1.17452,1.17489,1.17447,1.17456,60` |
| Data rows (excl. header) | **161,153** (file has 161,154 lines total) |
| Volume column | Constant `60` (placeholder — not real FX volume) |
| Timestamp format | `"YYYY-MM-DD HH:MM:SS"` (no timezone suffix) |
| Timezone | Undocumented — assumed UTC; must verify vs LSE UTC |
| Gaps | FX weekends/holidays expected; DataEngine gap threshold `120s` |

---

## 4. Validation Plan — Phased, Non-Destructive

### Ground Rules

* **Read-only.** No writes to `backtest/top_bottom_strategy.py`, no threshold tuning, no optimization, no change to Phase 10 logic.
* **Same window.** Every comparison is over an **identical calendar window** (default small sample below). Never compare full 161k vs a different range.
* **Same parameters.** Strategy replay uses the exact TopBottomEA defaults from `backtest/top_bottom_strategy.py`.
* **No superiority claim.** The goal is to classify the 103-trade result as `genuine characteristic` vs `data/configuration artifact` — not to crown a data source.

### Window Selection

| Run | Window | Bars (expected) | Why |
|---|---|---|---|
| **Small-sample (mandatory first)** | `2024-01-01 → 2024-01-31` inclusive, H1 | ~500–530 H1 bars (weekends excluded) | Cheap, fast, fits in one `candles(limit=5000)` page, validates plumbing before spending export budget |
| Optional second window | `2024-06-01 → 2024-06-30` | ~same | Checks a different regime without re-downloading months |
| Full-window (only after small-sample is clean) | `2024-01-01 → 2025-12-30` or documented period | bulk via `history(..., timeframe="1h")` | Answers the original 161k anomaly — one Parquet job, not paged REST |

### Phase 1 — Data Acquisition (LSE small sample)

1. `pip install lse-data` (and `pip install "lse-data[frames]"` only if Parquet DataFrame desired).
2. Obtain key at `londonstrategicedge.com/data`; set `LSE_API_KEY` env or pass `LSE(api_key=…)`.
3. Discover: `client.catalog("forex")` confirms `EUR/USD`; `client.datasets()` confirms `first_tick/last_tick`.
4. Fetch: `client.candles("EUR/USD", "1h", start="2024-01-01", end="2024-01-31", order="asc")` — if >5k, page with `start` = last timestamp + 1h. Persist raw JSON to `data/validation/lse_EURUSD_1H_2024-01.json` (git-ignored).
5. Cache: do **not** re-fetch on every run; script reuses cache unless `--refresh` is passed.

### Phase 2 — Structural Comparison (per-source, then cross-source)

For each source **independently**, compute:

| Metric | Computation | Tool in script |
|---|---|---|
| `first_timestamp` | `min(timestamp)` | `describe_bars()` |
| `last_timestamp` | `max(timestamp)` | |
| `row_count` | `len(bars)` | |
| `unique_timestamps` | `len(set(timestamps))` | |
| `duplicate_timestamps` | `row_count - unique` | |
| `timestamp_gaps` | gaps `> 1h + 5min` tolerance; report `gap_start → gap_end` + duration; flag session/weekend boundaries | `find_gaps()` |
| `OHLC summary` | min/max/mean per field | `describe_ohlc()` |
| `timezone` | detect `Z` / `+00:00` vs naive; normalize both to UTC-aware `datetime` | `parse_ts()` |
| `weekend/session handling` | counts per weekday; presence/absence of Sat/Sun bars | `weekday_histogram()` |
| `price precision` | max decimal places in OHLC strings + float repr | `price_precision()` |

Cross-source join: inner-join on normalized UTC timestamp, then per-timestamp `abs(lse - tl)` for OHLC.

### Phase 3 — OHLC Comparison (overlapping timestamps only)

* Inner join on UTC-normalized timestamp.
* Report: `n_overlap`, `n_lse_only`, `n_tl_only`.
* Per-field: Pearson `r`, mean absolute error, max absolute error, 95th percentile abs error.
* Price-precision-adjusted tolerance: e.g. `1e-4` for 4-decimal FX.

### Phase 4 — 1H Bar Construction (where necessary)

* **LSE 1H is already server-aggregated** — no local aggregation needed for the primary comparison.
* **Validation of aggregation itself (optional):** fetch `1m` for a sub-window (e.g. `2024-01-15`) and locally aggregate to H1 (`open=first open, high=max high, low=min low, close=last close, volume=sum`), then compare to LSE `1h` for that hour. Mismatch here indicates vault aggregation logic, not TrustLedger logic.

### Phase 5 — Strategy Replay (identical parameters, no tuning)

Run the **existing** `TopBottomStrategy` against **both** `BarSeries` without changing any threshold:

```python
# defaults from backtest/top_bottom_strategy.py — must not be altered
TopBottomStrategy(
    bb_period=20, bb_dev=2.0,
    wpr_period=110, volatility=110,
    bb_width_min=150, bb_width_max=1000,
    wpr_oversold=95, wpr_overbought=5,
    stop_loss=800, take_profit=300,
    max_spread=50, lots=0.1, compound_interest=False,
    magic=888999,
)
# BacktestRunner with BAR_CLOSE, same RiskConfig/ExecutionConfig for both arms
```

Inputs: `BarSeries` built from LSE H1 vs TL H1 (same window, validated). Runner is `backtest/runner.py:BacktestRunner`.

Outputs per dataset:

| Metric | How obtained |
|---|---|
| `candidate_signal_count` | orders emitted by `strategy.on_data()` before SL/TP filtering (script counts) |
| `signal_timestamps` | list of bar timestamps where a signal fired |
| `BUY_count / SELL_count` | split by `order.side` |
| `trades` | `BacktestResults.trades` |
| `win_rate` | `BacktestResults.win_rate` |
| `P&L` | `net_pnl` |
| `profit_factor` | `profit_factor` |
| `Sharpe` | via `backtest/analytics.py:AnalyticsEngine` |
| `drawdown` | `max_drawdown` / `max_drawdown_pct` |

Additional cross-source:

* `signal timestamp overlap` — Jaccard of the two signal-timestamp sets; per-timestamp disagreement table.
* `trade overlap` — trades matched by entry timestamp.

### Phase 6 — Interpretation (no ranking)

Classify:

| Observation | Interpretation |
|---|---|
| Structural + OHLC + strategy metrics align (within tolerance) | 103-trade is **not** contradicted by independent source — genuine characteristic (for that window) |
| Structural diverges (duplicates, gaps, wrong OHLC) on TL side | 103-trade may be **data artifact** — flag TL data hygiene, do not yet blame strategy |
| Both structures clean but strategy diverges strongly | Strategy is **data-sensitive** / overfitted to specific OHLC nuances — flag for robustness work |
| LSE fetch itself is incomplete / gapped | Validation **inconclusive** — note LSE gaps, do not draw comparative conclusion |

All outcomes → file a short `reports/data_validation_lse_results.md` (to be created **after** the script is executed). **Do not declare either source superior in the plan phase.**

---

## 5. Test Script

**File:** `scripts/validate_lse_data.py`

* Fetches a **small LSE sample** (`--start`/`--end`, default `2024-01-01` → `2024-01-31`, H1) with paged `candles()` and on-disk cache.
* Loads the **same window** from `data/multi_tf/EURUSD_1H.csv` via `DataEngine`.
* Computes §4 Phase 2–3 structural/OHLC comparisons and prints tables.
* Optionally (`--run-strategy`) builds two `BarSeries` and replays `TopBottomStrategy` via `BacktestRunner` with frozen parameters, then prints Phase 5 comparative metrics.
* Graceful degradation: if `lse` not installed or `LSE_API_KEY` missing, runs in `--mock` mode with synthetic fixture or aborts with actionable message (never crashes the suite).
* Never imports live trading, never contacts MT5, never writes to Phase 10 strategy files.

Usage:

```bash
# structural + OHLC validation only (no strategy)
python3 scripts/validate_lse_data.py

# include strategy replay (requires valid data)
python3 scripts/validate_lse_data.py --run-strategy

# custom window / refresh cache / offline mock
python3 scripts/validate_lse_data.py --start 2024-06-01 --end 2024-06-30 --refresh
python3 scripts/validate_lse_data.py --mock          # offline demo without API key
python3 scripts/validate_lse_data.py --help
```

STOP after producing this plan and the small-data test script. Execution of the script against live LSE is a separate, explicitly-approved step.

---

*Plan created: 2026-08-29 — TrustLedger Quant Team*
*Licensing note: lse-data client is MIT; data via LSE key is for own research/trading/model training (incl. commercial), no redistribution.*
