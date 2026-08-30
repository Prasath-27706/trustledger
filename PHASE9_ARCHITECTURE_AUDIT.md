# PHASE 9 — EA INTEGRATION ARCHITECTURE AUDIT

**Date:** 2026-08-27
**Status:** GATE — awaiting approval before implementation
**Gate decision:** STOP AT AUDIT — do not implement EA filter or backtest until architecture is approved

---

## 1. Executive Summary

This audit evaluates four candidate architectures for integrating TrustLedger
VOL_EXPANSION predictions into the TopBottomEA MT5 Expert Advisor, either as a
standalone backtest or live trading enhancement. The audit covers EA
reverse-engineering, data pipeline feasibility, lookahead prevention, and
reproducibility.

**Recommendation:** Architecture B (precomputed prediction file) — most robust,
reproducible, and free of lookahead risk. Architecture C (Python backtester) is a
viable alternative for research if EA porting is acceptable.

---

## 2. TopBottomEA Reverse-Engineering

**File:** `EAs/TopBottomEA.mq5` (UTF-16LE, decompiled from MQL4/MQL5 via fxDreema converter)

### 2.1 General Structure

| Property | Value |
|----------|-------|
| Timeframe | H1 (hardcoded `PERIOD_H1`) |
| Symbol | Any (with per-symbol parameter overrides) |
| Magic | 888999 (configurable via input) |
| Decision timing | `OnTick()` — processes every tick |
| Orders | Max 1 per direction (buy + sell combined < 1) |
| Position sizing | Compound interest (Risk% of equity / 1,000,000) or fixed Lots |

### 2.2 Entry Conditions

All conditions must be TRUE simultaneously:

**Pre-filters:**
1. **Spread filter:** `MarketInfo(SYMBOL_SPREAD) <= Pointdifferencelimit` (default 50 points = 5 pips)
2. **Time filter (Strategy Tester):** `Hour >= 20 AND Hour <= 24` OR `Hour >= 0 AND Hour <= 3` (20:00–03:00 UTC)
3. **Time filter (Live):** `TimeHour(TimeGMT()) >= 18 OR TimeHour(TimeGMT()) <= 1` (18:00–01:00 GMT)
4. **Max orders:** `BuyCount + SellCount < 1`

**Indicator conditions:**
5. **Bollinger Bands squeeze:** `UpperBand - LowerBand < Volatility * Point` (BB width compressed below threshold)
6. **BB squeeze minimum:** `UpperBand - LowerBand > MinSqueeze * Point` (avoids dead-flat market, MinSqueeze=5 default)
7. **WPR overbought/oversold:**
   - **BUY:** `WPR(Volatility) < -(Volatility - 100)` → WPR < -5 (with default Volatility=110)
   - **SELL:** `WPR(Volatility) > -(Volatility)` → WPR > -110

**Per-symbol parameter overrides:**

| Symbol | Volatility | StopLoss | Profit |
|--------|-----------|----------|--------|
| GBPCAD | 110 | 800 | 300 |
| EURSGD | 140 | 700 | 160 |
| GBPCHF | 110 | 600 | 200 |
| CHFSGD | 60 | 700 | 160 |
| GBPSGD | 35 | 700 | 160 |

### 2.3 Exit Conditions

**LONG exits (any triggers):**
1. `WPR(Volatility) > -(5)` → WPR > -5 (overbought exit)
2. `Bid - OpenPrice > Profit * Point` → take-profit hit (300 points = 30 pips default)
3. `StopLoss > 0 AND OpenPrice - Bid > StopLoss * Point` → stop-loss hit (800 points = 80 pips default)

**SHORT exits (any triggers):**
1. `WPR(Volatility) < -(Volatility - 100)` → WPR < -5 (oversold exit)
2. `OpenPrice - Ask > Profit * Point` → take-profit hit
3. `StopLoss > 0 AND Ask - OpenPrice > StopLoss * Point` → stop-loss hit

### 2.4 Decision Timing (Critical for Lookahead)

- **OnTick() fires on every tick**, not bar close
- Entry conditions are evaluated against `iBands(0)` and `iWPR(0)` — current bar, shift 0
- **However:** Indicator values at shift 0 are **unstable during the bar** (repaint until bar close)
- `qword_6B59550 = DFCC::iTime(0, 1, 1)` — previous bar time is used to prevent duplicate entries on same bar
- One-shot guard: `qword_6B59548 != qword_6B59550` ensures only one entry per bar

**Implication:** The EA enters on the **next tick after** the indicator conditions are met during the bar. In backtesting, MT5 fills at the **current Ask/Bid** (not next bar open). TrustLedger predictions aligned to bar close timestamps avoid lookahead because:
- EA decisions use shift-0 indicators that stabilize at bar close
- TrustLedger features are extracted from bar close data
- Both systems reference the same bar boundary

### 2.5 Current EA Limitations

- No regime filter (enters in all market conditions)
- No dynamic position sizing based on uncertainty
- No multi-timeframe confirmation
- Spread filter is simple threshold (no adaptive component)
- Stop-loss is fixed in points (not ATR-based)

---

## 3. TrustLedger Data Pipeline

### 3.1 Current Inference Path

```
MT5 Bridge (/history) → FastAPI (/api/v1/regime)
  → extract_features(closes, highs, lows)  [multi_tf_features.py]
  → MultiTimeframeEDL.predict(features_4d, timeframe)  [multi_tf_edl.py]
  → {predicted_regime, beliefs, uncertainty, ood_score}
```

**Key constraint:** `predict()` expects **already-normalised** features but `predict_raw()` accepts raw values. The API currently calls `predict(last, timeframe)` where `last` is raw — this works because `predict()` normalises internally despite the docstring claiming "ALREADY NORMALISED" (latent double-normalization trap; currently benign because mu/sigma ≈ 0/1 after retraining).

### 3.2 Model Outputs (Phase 8 validated)

| TF | Model | Holdout AUC | F1 | Deployable? |
|----|-------|------------|-----|-------------|
| 1H | RF | 0.840 | 0.585 | **YES** (primary) |
| 4H | EDL-K2 | 0.713 | 0.416 | Optional secondary |
| 15m | RF | 0.644 | 0.000 | No |
| 1m/5m/1D | — | <0.65 | 0 | No |

**Target:** `VOL_EXPANSION = norm_ratio > train_q75` where `norm_ratio = future_range / (sqrt(H) * ATR)`.

### 3.3 Historical Data Available

- **Source:** `data/multi_tf/EURUSD_{tf}.csv` (gap-aware resampled)
- **1H:** 161,153 candles
- **Period:** ~2024-2025 (limited by 1m source data: 9,670,294 bars)
- **EA backtest period:** Must align with available TrustLedger data (2024-2025)

---

## 4. Architecture Options

### Architecture A: MT5 EA Calls TrustLedger/Python During Backtest

**Description:** EA sends HTTP request to TrustLedger API on each bar/tick to get VOL_EXPANSION prediction.

```
MT5 Strategy Tester → EA OnTick() → HTTP GET /api/v1/regime → TrustLedger API
                                                          ↓
                                              predict(features) → belief
```

**Pros:**
- Single system, no file management
- Real-time regime output

**Cons:**
- **MT5 Strategy Tester blocks network access** — HTTP calls fail in tester mode
- Python HTTP server must run during backtest (resource overhead)
- Latency: ~50-200ms per HTTP call (unacceptable in tick-level backtest)
- Non-reproducible: network timing affects fill simulation
- Strategy Tester's `OnTick()` frequency is simulated, not real-time

**Feasibility:** NOT FEASIBLE for MT5 Strategy Tester. Could work for forward testing on live/demo.

**Verdict:** REJECTED

---

### Architecture B: Precomputed Prediction File (RECOMMENDED)

**Description:** Python pipeline precomputes all VOL_EXPANSION predictions for the backtest period and writes them to a CSV file. EA reads the file via `FileRead()` at runtime.

```
Step 1: Python generates predictions
  multi_tf_features.py → MultiTimeframeEDL.predict() → predictions.csv

Step 2: EA reads predictions
  OnTick() → FileRead("predictions.csv", timestamp) → vol_expansion信念 → trade decision
```

**File format:** CSV with columns `[timestamp, vol_expansion_prob, belief_high_vol, belief_trending, belief_ranging, uncertainty_u, ood_score]`

**Pros:**
- **Zero lookahead risk** if file is aligned to bar-close timestamps
- **Works in MT5 Strategy Tester** (FileRead() is allowed)
- **Reproducible** — deterministic output, same file → same results
- **No network dependency** during backtest
- **Easy model swap** — regenerate file with RF vs EDL-K2
- **Audit-friendly** — file is inspectable, versionable
- **Scalable** — can precompute for multiple symbols/timeframes

**Cons:**
- Precomputation step adds pipeline complexity
- File must be regenerated when models are retrained
- EA source code must be modified to read file (MQL5 `FileRead()`)
- File path must be configured in EA inputs

**Feasibility:** FULLY FEASIBLE. Standard MQL5 file I/O pattern.

**Verdict:** RECOMMENDED

---

### Architecture C: Python Backtester (ReplayEngine Port)

**Description:** Port TopBottomEA logic to Python and run through TrustLedger's `AlgoBacktestRunner` with `ReplayEngine`.

```
ReplayEngine.step_forward() → Strategy.on_data(bar, features)
  → TopBottomEA logic (ported) → TrustLedger filter → orders → fill simulation
```

**Pros:**
- **Full control** over fill simulation and timing
- **No MT5 dependency** for backtest
- **Same engine** used for TrustLedger's own backtesting
- **Rich analytics** — equity curves, trade logs, PBO scores built-in
- **No file I/O** — everything in-memory

**Cons:**
- **EA logic must be ported to Python** (TopBottomEA has ~500 lines of decompiled MQL5 with obfuscated variable names)
- **Risk of porting errors** — decompiled code is hard to read
- **MT5 backtester and Python fill simulation may differ** — slippage, spread modeling, partial fills
- **Not the same EA** — results won't match MT5 Strategy Tester exactly
- **Maintenance burden** — must keep Python port in sync with MQL5 original

**Feasibility:** FEASIBLE but requires careful validation against MT5 Strategy Tester.

**Verdict:** VIABLE ALTERNATIVE (for research; not for production validation)

---

### Architecture D: Hybrid Bridge (Precomputed + Live)

**Description:** Precomputed file for backtesting; HTTP bridge for live trading. Same prediction logic, different delivery mechanisms.

```
Backtest: Python → predictions.csv → EA FileRead()
Live:     Python → TrustLedger API → EA HTTP GET (or bridge polling)
```

**Pros:**
- Best of both worlds: reproducible backtest + live integration
- Shared prediction code
- Incremental deployment path

**Cons:**
- **Two code paths** to maintain (file vs HTTP)
- **Live path has same network issues** as Architecture A (though live is OK, backtest is not)
- **Increased complexity** for marginal benefit over Architecture B alone
- Bridge must be running during live trading

**Feasibility:** FEASIBLE but over-engineered for Phase 9.

**Verdict:** DEFERRED — implement Architecture B first, add live bridge later if needed

---

## 5. Architecture Comparison Matrix

| Criterion | A (HTTP) | B (File) | C (Python) | D (Hybrid) |
|-----------|----------|----------|------------|------------|
| MT5 Strategy Tester | ✗ | ✓ | N/A | ✓ (backtest) |
| Reproducibility | ✗ | ✓ | ✓ | ✓ |
| Lookahead safety | Risk | Safe | Safe | Safe |
| EA code changes | Minimal | Moderate | None (port) | Moderate |
| Network dependency | Yes | No | No | Live only |
| Fill accuracy | MT5 | MT5 | Python approx | MT5 (back) |
| Pipeline complexity | Low | Medium | Low | High |
| Production path | Live only | Backtest → Live | Research | Both |
| Auditability | Low | High | High | Medium |

---

## 6. Lookahead Prevention Strategy

### 6.1 The Core Problem

TrustLedger predictions are **forward-looking by construction**: at bar T, we predict
`VOL_EXPANSION` over T+1..T+H. If the EA reads a prediction at bar T and trades at
bar T's close, the prediction already "knows" what happens in T+1..T+H.

**However**, this is NOT lookahead in the traditional sense:
- The prediction is **about the future**, not computed from future data
- The EA trades **at bar T close**, not at T+H
- The question is: **does the prediction at bar T help decide whether to enter at T?**

This is a **signal quality question**, not a lookahead question. The prediction is valid
if it's computed from data available at or before bar T.

### 6.2 Safe Alignment Protocol

For Architecture B (precomputed file):

```
Python pipeline:
  For each bar T in history:
    features_T = extract_features(bars[0..T])  // only past/current data
    prediction_T = predict(features_T)          // VOL_EXPANSION over T+1..T+H
    write row: [timestamp_T, prediction_T]

EA:
  OnTick() at bar T:
    FileRead prediction for timestamp_T
    Use prediction_T to decide entry/exit
```

**Key invariant:** `prediction_T` is computed from `bars[0..T]` only. The EA reads
`prediction_T` at bar T. No future data leaks into the decision.

### 6.3 Remaining Concern: Label Leakage in Training

The training labels use `future_range(T+1..T+H)` — this is **intentional** (we're
predicting future volatility). The model learns the mapping `features(T) → vol_expansion(T+1..T+H)`.
This is standard supervised learning, not lookahead.

**Verification:** Phase 6 leakage tests (9 tests in `test_phase6_label_leakage.py`)
confirmed no training-time leakage. Phase 8 head-to-head used identical WF splits.

### 6.4 Bar Boundary Synchronization

| System | Bar boundary | Decision timing |
|--------|-------------|-----------------|
| TrustLedger | Bar close (T) | Computed after bar T closes |
| TopBottomEA | Every tick | Uses shift-0 indicators (repaint until close) |
| MT5 Strategy Tester | Simulated ticks | Fill at current Ask/Bid |

**Safe alignment:** TrustLedger prediction for bar T is available before bar T+1
starts. EA reads it at first tick of bar T+1 (or any tick during T+1). No conflict.

---

## 7. Implementation Requirements (Architecture B)

### 7.1 Python Pipeline Script

**New file:** `scripts/phase9_precompute_predictions.py`

**Inputs:**
- Symbol (default: EURUSD)
- Timeframe (default: 1H)
- Model type (RF or EDL-K2, default: RF)
- Data range (start/end dates)

**Process:**
1. Load historical bars from `data/multi_tf/EURUSD_1H.csv`
2. Extract features for each bar using `multi_tf_features.extract_features()`
3. Run `MultiTimeframeEDL.predict()` or RF predict for each bar
4. Write CSV with columns: `[datetime, vol_expansion_prob, belief_high_vol, uncertainty_u, ood_score]`

**Output:** `data/predictions/EURUSD_1H_predictions.csv`

### 7.2 EA Modifications

**New files:**
- `EAs/TopBottomEA_v2.mq5` — modified EA with TrustLedger filter

**Changes:**
1. Add input parameter: `input string TrustLedgerFile = "predictions.csv";`
2. Add input parameter: `input double MinVolExpansion = 0.6;` (probability threshold)
3. In `OnInit()`: open file, read header, prepare for lookup
4. In `OnTick()`: lookup prediction for current bar timestamp
5. Add filter: only enter if `vol_expansion_prob >= MinVolExpansion`
6. In `OnDeinit()`: close file

**MQL5 FileRead approach:**
```mql5
// OnInit()
int handle = FileOpen(TrustLedgerFile, FILE_READ|FILE_CSV|FILE_COMMON, ',');

// OnTick()
datetime barTime = iTime(Symbol(), PERIOD_H1, 0);
// Seek to matching timestamp in CSV
// Read vol_expansion_prob
// Apply filter before entry logic
```

### 7.3 Validation Requirements

Before live deployment:
1. **MT5 Strategy Tester comparison:** Run original EA vs filtered EA on same period
2. **TrustLedger prediction accuracy check:** Verify precomputed CSV matches API output
3. **Lookahead audit:** Manually inspect 10 random bars to confirm no future data leakage
4. **Edge case testing:** Verify behavior at data gaps, market open/close, low-liquidity periods

---

## 8. Data Constraints

### 8.1 Historical Data Limitation

- **Source data:** 2024-2025 only (9,670,294 1m bars, 517MB)
- **1H bars:** 161,153 candles (~2 years)
- **EA backtest period:** Limited to 2024-2025
- **Out-of-sample:** No pre-2024 data available for validation

### 8.2 Symbol Limitation

- **Available:** EURUSD only (multi_tf data generated for EURUSD)
- **TopBottomEA:** Designed for CHFSGD, GBPSGD, GBPCAD, EURSGD, GBPCHF
- **Gap:** EA was designed for exotic SGD pairs; TrustLedger has EURUSD data only

**Decision required:** Which symbol to backtest?
- Option 1: EURUSD (TrustLedger data available, EA not originally designed for it)
- Option 2: Generate multi_tf data for one of the EA's target pairs (requires 1m data)
- Option 3: Focus on EURUSD as proof-of-concept, extend later

---

## 9. Risk Assessment

| Risk | Severity | Mitigation |
|------|----------|------------|
| Lookahead in precomputed file | High | Strict bar-aligned timestamps; Phase 6 leakage tests |
| EA porting errors (Architecture C) | Medium | Validate against MT5 Strategy Tester |
| Model decay over time | Medium | Retrain periodically; monitor OOD score |
| Symbol mismatch (EURUSD vs exotic) | Low | Proof-of-concept on EURUSD first |
| File I/O performance in MT5 | Low | Precomputed file is read-only; cached |
| Spread/slippage modeling difference | Medium | Use realistic spread in MT5 tester |

---

## 10. Recommendation

### Primary: Architecture B (Precomputed Prediction File)

**Rationale:**
1. Only architecture that works reliably in MT5 Strategy Tester
2. Zero lookahead risk with proper timestamp alignment
3. Reproducible, deterministic, audit-friendly
4. Standard MQL5 pattern (FileRead/FileOpen)
5. Easy model swap (regenerate CSV with different model)

### Secondary: Architecture C (Python Backtester) for Research

**Use case:** Quick iteration on EA logic variants without recompiling MQL5.
**Caveat:** Results won't exactly match MT5 Strategy Tester; use for screening only.

### Implementation Sequence (if approved)

1. `scripts/phase9_precompute_predictions.py` — generate predictions CSV
2. `EAs/TopBottomEA_v2.mq5` — modified EA with file reader + filter
3. MT5 Strategy Tester comparison: original vs filtered
4. Report results in `PHASE9_BACKTEST_RESULTS.md`

### Gate Status

**STOPPED AT AUDIT.** No implementation until:
- Architecture choice confirmed
- Symbol choice confirmed (EURUSD or exotic pair)
- Trading strategy defined (what threshold? what position sizing?)
- Backtest period defined

---

## Appendix A: TopBottomEA Input Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| Lots | 0.1 | Fixed lot size |
| Compoundinterestswitch | false | Use compound interest sizing |
| Risk | 40 | Risk % of equity (compound mode) |
| ParameterSwitching | false | Use per-symbol parameter overrides |
| Volatility | 110 | WPR period and BB squeeze threshold |
| StopLoss | 800 | Stop loss in points (80 pips) |
| Profit | 300 | Take profit in points (30 pips) |
| Pointdifferencelimit | 50.0 | Max spread in points (5 pips) |
| Displayswitch | false | Show/hide dashboard objects |
| Magic | 888999 | Magic number for order identification |
| CommentName | "TopBottomEA" | Order comment string |

## Appendix B: Key Decompiled Variable Mappings

| Decompiled | Actual | Notes |
|------------|--------|-------|
| dword_6B59710 | Volatility (active) | May be overridden per symbol |
| dword_6B59714 | StopLoss (active) | May be overridden per symbol |
| dword_6B59718 | Profit (active) | May be overridden per symbol |
| dword_6B59528 | WPR exit threshold (5) | Used for exit conditions |
| dword_6B5952C | WPR exit threshold (5) | Same as above, used in exits |
| dword_6B59530 | Hour >= (testing) | 20 (8PM UTC) |
| dword_6B59534 | Hour <= (testing) | 24 (midnight) |
| dword_6B59538 | Hour >= (testing) | 0 (midnight) |
| dword_6B5953C | Hour <= (testing) | 3 (3AM) |
| dword_6B59540 | Slippage | 30 points |
| qword_6B58FB0 | Point | Symbol point value |
| v68 | Upper BB | iBands mode 1 |
| v67 | Lower BB | iBands mode 2 |
| v66 | WPR value | iWPR(Volatility) |
| dword_6B59598 | Buy order count | Current open buys |
| dword_6B595A0 | Sell order count | Current open sells |
| byte_6B59544 | Spread OK flag | 1 if spread <= limit |
