# TrustLedger Multi-Timeframe EDL System - Session Report — Historical

**Current status (2026-12-10):** This August session report is historical. Its old K=3 / multi-timeframe claims and test totals are **not currently verified**. Currently checked-in verified contract is K=2 `BinaryExpansionHead`, rule-based regime + sensor-only, current `models/1h`, `models/4h`, `models/xauusd_1h`, and currently verified `python3 verify_all.py --safety`. Full currently checked-in test baseline passes **81/81 per-file offline**; original test contents, live transport, and full claims are not all validated. Removed archived K=3 artifacts are not current verification. Current scope and measured rejections: `docs/MODEL_RESULTS_SUMMARY.md`, `docs/EXPERIMENTS_E1_E4.md`, `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md`, root `ai_context/PROJECT_MEMORY.md`.

## Executive Summary

This report documents the systematic correction of three critical methodological flaws
in the multi-timeframe EDL regime detection system. All corrections have been implemented,
models retrained, and the full test suite (126 tests) passes.

---

## Issues Found and Fixed

### Issue 1: Resampling Error (CRITICAL)
**File:** `scripts/generate_multi_tf_data.py`
**Problem:** `pandas.DataFrame.resample()` creates NEW candles from scratch using
aggregation (open=first, high=max, etc.), discarding intraperiod price action. A 15m
candle built from three 5m candles loses all price movement within each 5m bar.
**Impact:** Artificial smoothing of volatility and trend signals. Features derived from
these candles do not reflect true market microstructure.

**Fix:** Gap-aware resampling pipeline:
1. Detect session boundaries (gaps > 120s in timestamp)
2. Segment 1m data into contiguous sessions
3. Group bars within each session to form candles
4. Discard incomplete final candles per session
5. Validate: zero internal gaps, OHLC consistency, no duplicates

**Validation:** 1,333 sessions detected. All timeframes validated:
- 5m: 1,934,044 candles (0 internal gaps)
- 15m: 644,670 candles (0 internal gaps)
- 1H: 161,153 candles (0 internal gaps)
- 4H: 39,904 candles (0 internal gaps)
- 1D: 5,701 candles (0 internal gaps)

### Issue 2: Label Design Flaw (CRITICAL)
**Files:** `layer3_regime/multi_tf_features.py`, `scripts/train_multi_tf.py`
**Problem:** Labels were derived from CURRENT features via clustering (k-means on ATR,
ADX, volatility). This means the model learns to reproduce input features — trivially
achievable with a lookup table. No predictive content.

**Fix:** Forward-looking labels based on FUTURE market behaviour:
- At bar T, predict regime over bars T+1 .. T+H (horizon)
- Classes:
  - TRENDING (0): directional efficiency > 0.5
  - RANGING (1): efficiency <= 0.3 OR tiny return
  - HIGH_VOLATILITY (2): future range > 2x current ATR
- Priority: HIGH_VOL > TRENDING > RANGING

**Horizons:** 1m=5 bars, all others=10 bars

### Issue 3: Evaluation Methodology (CRITICAL)
**File:** `scripts/train_multi_tf.py`
**Problem:** Single 80/20 split with data shuffling. Temporal ordering violated.
Model sees future data during training, inflating metrics.

**Fix:** Walk-forward evaluation:
- 10% holdout (never touched during training)
- 5 expanding-window folds on remaining 90%
- Scaler fitted independently per fold (no future leakage)
- MIN_VAL=100 threshold prevents degenerate folds
- Best model selected by fold validation accuracy

**Additional fix:** `load_csv()` now supports `max_rows` parameter to avoid OOM
when loading large CSVs (e.g., 1m = 517MB).

---

## Retrained Model Results

| TF | Holdout Acc | RANGING F1 | HIGH_VOL F1 | TRENDING F1 | Notes |
|----|------------|------------|-------------|-------------|-------|
| 1m | 56.8% | 0.722 | 0.046 | 0.000 | Worst performer |
| 5m | 73.4% | 0.498 | 0.820 | 0.000 | Good HIGH_VOL |
| 15m | 72.4% | 0.434 | 0.818 | 0.000 | Similar to 5m |
| 1H | 75.6% | 0.322 | 0.853 | 0.000 | Best HIGH_VOL |
| 4H | 87.5% | 0.000 | 0.933 | 0.000 | Majority-class only |
| 1D | 92.4% | 0.000 | 0.960 | N/A | 2 TRENDING samples |

**Key findings:**
- TRENDING class is never predicted (too rare: 0-8% of data)
- RANGING is poorly predicted on longer TFs (4H, 1D) — too rare
- HIGH_VOLATILITY is well-predicted across all TFs (F1=0.82-0.96)
- The model becomes a majority-class classifier on longer timeframes
- The 1m model is worst because 5-bar horizon is very short

**Scientific conclusion:** Predicting future regime from current ATR/ADX/RealVol/LogReturn
is genuinely hard. The 4 features capture current state but not future trajectory.

---

## Test Suite Results

**126/126 tests pass** (33.5s)

### Test Categories
| Category | Tests | Status |
|----------|-------|--------|
| TestDataIntegrity | 26 | ALL PASS |
| TestResamplingCorrectness | 19 | ALL PASS |
| TestModelArtifacts | 24 | ALL PASS |
| TestScalerIndependence | 3 | ALL PASS |
| TestInferenceRouting | 4 | ALL PASS |
| TestBeliefs | 18 | ALL PASS |
| TestOODDetection | 3 | ALL PASS |
| TestFeatureExtraction | 3 | ALL PASS |
| TestBridgeTfMap | 2 | ALL PASS |
| TestLabelDesign | 7 | ALL PASS |

### New Label Design Tests (7)
1. `test_no_current_feature_leakage` — ADX distributions differ across classes
2. `test_no_minus_one_labels_in_output` — alignment bug check
3. `test_label_alignment` — X and Y same length
4. `test_label_counts_match_horizon` — correct number of samples excluded
5. `test_forward_labels_use_future_bars` — horizon 5 vs 10 differ
6. `test_three_classes_only` — labels are {0, 1, 2}
7. `test_no_label_from_same_bar_features` — majority class < 95%

---

## Files Modified

### Core Pipeline
- `scripts/generate_multi_tf_data.py` — Gap-aware resampling
- `layer3_regime/multi_tf_features.py` — Forward-looking labels
- `scripts/train_multi_tf.py` — Walk-forward eval, load_csv max_rows, MIN_VAL fix

### Data
- `data/multi_tf/EURUSD_*.csv` — All 6 regenerated with correct resampling

### Models
- `models/{1m,5m,15m,1h,4h,1d}/edl_weights.npz` — Retrained
- `models/{1m,5m,15m,1h,4h,1d}/edl_norm_stats.npz` — Retrained
- `models/{1m,5m,15m,1h,4h,1d}/edl_weights_meta.json` — Updated with WF metrics
- `models/{1m,5m,15m,1h,4h,1d}/edl_training_history.json` — WF fold results

### Tests
- `tests/test_audit_regression.py` — Rewritten (126 tests)

---

## Pending Work

### Phase 5: EDL/Uncertainty Review
- Verify EDL loss produces meaningful uncertainty estimates
- Check if uncertainty correlates with prediction errors
- Review evidence bounds (upper/lower) for calibration
- Assess whether high-uncertainty predictions should be abstained

### Open Questions
1. Should TRENDING class be merged with RANGING (2-class problem)?
2. Should the prediction horizon be tuned per timeframe?
3. Are 4 features sufficient, or do we need order flow / sentiment data?
4. Should class weights be applied during training to handle imbalance?

---

## Previous Session Report (Pre-Fix)
The original SESSION_REPORT.md documented:
- 99.9% test accuracy (artificially inflated)
- All Beliefs tests at 99.9%
- 20/26 data integrity tests failing
- Near-perfect predictions on unseen data

These inflated results were caused by the three issues fixed above.

---

*Report generated: 2026-08-23*

---

# PHASE 5 ADDENDUM (2026-08-23): EDL Audit & Class-Collapse Diagnosis

Full details in `PHASE5_DIAGNOSTIC_REPORT.md`; raw data in `diagnostics/`.

## Key Findings

**5A - EDL math:** Sound. Evidence >= 0, alpha = e+1, beliefs sum to 1, u = K/S,
stable under extreme inputs, no artificial confidence inflation. Caveats:
15m saturates the softplus clip (structurally overconfident); 4H/1D evidence is
near-constant (S~5) so their uncertainty carries no sample-level signal;
`predict()` docstring contradicts behaviour (double-normalisation trap);
KL regulariser suppresses correct evidence (no Sensoy masking).

**5B - Uncertainty vs error:** NOT informative. Mean/median uncertainty identical
for correct vs incorrect predictions on every TF; AUC(low-u => correct) = 0.37-0.57
(inverted below chance on 1H/1D). ECE 0.10-0.56 (worst: 4H 0.49, 1D 0.56).
Brier ~ majority-prior levels.

**5C - Abstention:** Useless. Thresholds 0.2-0.5 abstain 100% of samples on five of
six TFs; only 15m@0.2 works (+0.7pt acc for -33% coverage). No risk-control value.

**Class collapse root causes:**
- Majority baselines: 1m 56.2%, 5m 61.1%, 15m 64.2%, 1H 72.0%, **4H 87.5%, 1D 92.4%**.
  Model skill over baseline: +0.6 / +12.3 / +8.1 / +3.6 / **0.0 / 0.0 pts**.
  The 4H and 1D models are exactly majority-class classifiers.
- HIGH_VOL dominance IS caused by the label definition: future range scales ~sqrt(H)
  while the threshold uses fixed current ATR, so range_ratio>2 becomes near-certain
  at H=10 (HV share: 36.9%@H=5 -> 85%@H=30 on 1m; 31.6%@H=3 -> 93%@H=10 on 1D).
- TRENDING collapse: efficiency>0.5 decays ~1/sqrt(H); plus priority ordering gives
  HIGH_VOL first claim - it absorbs 23k-31k would-be-TRENDING samples per intraday TF.
- Feature sufficiency: MI near zero on 4H/1D (ADX ~0.0003 nats). Only volatility
  clustering (ATR/close, RealVol) carries signal, intraday only. TRENDING has zero
  learnable signal for ANY classifier (RF also scores F1=0).

**Baselines vs EDL (holdout):**

| TF | Majority | LogReg | RF | EDL |
|---|---|---|---|---|
| 1m | .5646 | .5676 | .5700 | .5683 |
| 5m | .6114 | .7298 | **.7365** | .7339 |
| 15m | .6420 | .7396 | **.7635** | .7234 |
| 1H | .7203 | .7213 | **.7755** | .7559 |
| 4H | .8750 | .8750 | .8750 | .8750 |
| 1D | .9238 | .9238 | .9238 | .9238 |

EDL does not outperform simple baselines anywhere; RF wins 15m by +4pt.

## Recommendation
Fix labels first (horizon-invariant volatility threshold, e.g. future_range /
(sqrt(H) x ATR) with ~1.0-1.25 cut, or forward-vol quantiles per horizon; reconsider
priority order), re-audit, then consider rebalancing. Keep RF as reference model;
suspend any use of EDL uncertainty for risk control until post-fix AUC > ~0.55 and
ECE < ~0.05. No production changes made in this phase.

---

# PHASE 6 ADDENDUM (2026-08-23): Label Design Research

**Production models: UNCHANGED.** Research only; details in
`PHASE6_LABEL_DESIGN_REPORT.md`, data in `diagnostics/phase6/`, experimental code in
`scripts/phase6_*.py` + `tests/test_phase6_label_leakage.py`.

## Status
- Horizon-normalised HV (`future_range / (sqrt(H) x ATR)`) removes structural
  dominance: majority baselines drop from 0.61-0.92 to 0.45-0.77 across all TFs.
  Thresholds ~1.0-1.25 give HV shares of 20-40%; quantile variants (train-only
  estimation, q75) behave equivalently.
- Removing priority exposes HIGHVOL+TRENDING as a large real state (7.5-22% of
  bars, 2.1x median |return| vs LOWVOL+TREND at equal directional consistency).
- TRENDING is behaviourally distinct ex post (MFE/MAE 4.3-6.9, dir-consistency
  0.63 vs 0.47) but has ZERO ex-ante predictability: RF recall = 0.000 for every
  threshold on every timeframe with the existing 4 features.
- Only the volatility flag is predictable: RF beats majority by +15pt on 1H,
  +6pt on 4H, +2pt on 15m, none on 1m/5m/1D.
- Leakage suite added (9 tests): forward-only construction, naive-reference
  equality, horizon-normalisation property, train-only quantile estimation,
  walk-forward ordering. All pass; full suite green.

## Recommendation
Adopt two independent binary flags (VOL_EXPANSION = norm_ratio > ~1.25 or
train-q75; TRENDING = efficiency > ~0.40-0.45) instead of the priority-merged
3-class label. Next step (Phase 7): two-target walk-forward evaluation before any
production retraining.

---

# PHASE 7 ADDENDUM (2026-08-23): Binary Target Evaluation (Decision Gate)

**Production models: UNCHANGED.** Report: `PHASE7_BINARY_EVAL_REPORT.md`;
data in `diagnostics/phase7/`.

## Results (RF reference, identical walk-forward protocol)
- **VOL_EXPANSION is a real, deployable signal on 1H**: holdout ROC AUC 0.84
  (q75 variant), PR AUC 0.73, F1 0.59, recall 47% at 5% FPR; fold AUCs stable
  (.79-.83). Moderate on 15m and 4H (AUC ~0.70). Unusable precision on 1m/5m;
  weak on 1D (AUC 0.58).
- Train-only q75 threshold beats fixed 1.25 on every timeframe.
- Signal GROWS with horizon (1H q75: AUC .785@H5 -> .840@H10 -> .855@H20;
  recall@5%FPR up to 0.53).
- **TRENDING confirmed unpredictable as a detection target**: F1=0 everywhere,
  chance-level AUC on 4H (0.498).

## Gate Recommendation (awaiting approval)
Deploy vol-expansion prediction ONLY where signal exists (15m/1H/4H) with
train-q75 thresholds; drop 1m/5m/1D to "no reliable model" status instead of
shipping majority-class classifiers; keep TRENDING as ex-post descriptor only.
Re-run the Phase 5 uncertainty/calibration audit on any retrained model BEFORE
API wiring. No production changes made in this phase.

---

# PHASE 8 ADDENDUM (2026-08-23): VOL_EXPANSION Single-Target Validation

**Production: UNTOUCHED.** Report: `PHASE8_REPORT.md`; data: `diagnostics/phase8/`.

## Key Results
- **Data hygiene discovery:** ~30k flat candles in 15m source data collapse the ATR
  denominator, producing fake expansion labels (norm_ratio up to ~1e6). New
  `hygiene_mask(atr >= 1e-5)` filter (tested). After cleaning, Phase 7's 15m AUC
  drops 0.693 -> 0.644 - that "moderate signal" was largely artifact. 1H/4H unaffected.
- **Head-to-head (holdout, H=10, hygiene-clean):** 1H RF 0.840 / EDL-K2 0.820 AUC
  (F1 .59); 4H RF 0.699 / EDL-K2 0.713 (EDL best F1 .42); 15m all models <=0.64 AUC,
  F1 = 0. EDL-K2 matches RF while adding evidential outputs.
- **Uncertainty audit (honest):** u error-AUC 0.49-0.56 - evidential uncertainty is
  still NOT useful for risk control. Production must treat outputs as probability
  scores only.
- **Predictive validation (not profitability):** 1H signals show 2.8x median-range
  lift, 89% expansion rate, 88% hit vs priced premium +5% cost; top decile 4.4x /
  96.7%. 4H moderate; 15m fragile. No strategy defined -> no trading claims made;
  described as strong/stable predictive signal suitable for trading-strategy
  validation.
- **Horizon analysis only:** signal grows with H (1H EDL .77/.82/.84 at H=5/10/20);
  no production horizon change implied.

## Gate Status
Conditional GO recommended for **1H-only** first deployment (optionally 4H),
probability-score usage, pending (a) defined trading strategy + realistic backtest,
(b) explicit horizon decision, (c) post-retrain audit battery. STOPPED AT GATE -
awaiting approval before any production change.

---

# PHASE 9 ADDENDUM (2026-08-27): EA Integration Architecture Audit

**Production: UNTOUCHED.** Report: `PHASE9_ARCHITECTURE_AUDIT.md`.

## TopBottomEA Reverse-Engineering
- **File:** `EAs/TopBottomEA.mq5` (UTF-16LE, decompiled via fxDreema converter)
- **Timeframe:** H1 (hardcoded)
- **Entry:** BB squeeze (width < Volatility × Point) + WPR oversold/overbought + spread
  filter + time filter (20:00–03:00 UTC testing, 18:00–01:00 GMT live) + max 1 order/dir
- **Exits:** WPR reversal, fixed TP (300pts/30pips), fixed SL (800pts/80pips)
- **Decision timing:** OnTick(), shift-0 indicators (repaint until bar close), one-shot
  per bar guard

## Architecture Comparison
Four options evaluated:
- **A (HTTP):** REJECTED — MT5 Strategy Tester blocks network calls
- **B (Precomputed file):** RECOMMENDED — works in tester, zero lookahead, reproducible
- **C (Python backtester):** VIABLE ALTERNATIVE for research (port EA to Python)
- **D (Hybrid):** DEFERRED — over-engineered for Phase 9

## Lookahead Analysis
- TrustLedger predictions are forward-looking by design (predict T+1..T+H from T)
- **Not lookahead** in the traditional sense — prediction is about future, not computed from it
- Safe alignment: precomputed CSV indexed by bar-close timestamps; EA reads at next bar
- Phase 6 leakage tests confirmed no training-time leakage

## Data Constraints
- Historical data: 2024-2025 only (161K 1H bars)
- Symbol: EURUSD available; EA originally designed for exotic SGD pairs (CHFSGD, GBPSGD, etc.)
- Decision required: which symbol to backtest

## Gate Status
STOPPED AT AUDIT. No implementation until: (a) architecture choice confirmed,
(b) symbol choice confirmed, (c) trading strategy defined, (d) backtest period defined.

---

# PHASE 10 ADDENDUM (2026-08-27): Backtesting Engine Architecture

**Production: UNTOUCHED.** Report: `PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md`.

## Direction Change
TrustLedger is building its own first-class quantitative backtesting and research
environment. MT5 Strategy Tester is demoted to secondary validation layer only.

## Architecture Summary
9-module architecture inside `backtest/` package:

| Module | Purpose |
|--------|---------|
| DataEngine | Load, validate, serve historical data with gap detection |
| ReplayCore | Single deterministic stepping engine (ONE replay loop) |
| StrategyLayer | Generic Strategy ABC; TopBottomEA is one implementation |
| ExecutionSimulator | Spread/commission/swap/slippage, market/limit/stop orders |
| PortfolioRiskEngine | Position sizing (fixed/risk%/Kelly/compounding), risk limits |
| TrustLedgerIntegration | PredictionProvider ABC + SignalFilter (decoupled from strategies) |
| OptimizationEngine | Grid/random/walk-forward with parameter locking |
| AnalyticsEngine | Financial + MAE/MFE + ML signal quality metrics |
| VisualizationEngine | Charts + HTML report generation |

## Key Design Decisions
- **One replay loop** drives everything (no strategy-specific iteration)
- **One fill function** (pure, unit-testable, no bypass possible)
- **Causal safety** enforced structurally: strategies get `ReplayView` (no future access)
- **TrustLedger decoupled**: `PredictionProvider` interface, strategies consume via filter
- **Walk-forward native**: train/val/test separation, parameter locking before OOS
- **MT5 validation only**: research → TrustLedger backtest → MT5 validation → demo/live

## Existing Component Reuse
- **Reuse directly:** `fill_simulation.py`, `account_config.py`, `tick_generator.py`,
  `MultiTimeframeEDL`, `extract_features()`, `compute_pbo()`, `OHLCVBar`, `Position`,
  `ClosedTrade`, `PendingOrder`
- **Refactor:** `ReplayEngine` → split into `ReplayCore` + patent layers;
  `AlgoBacktestRunner` → generalize into `BacktestRunner`
- **Create new:** DataEngine, SignalFilter, PredictionProvider, OptimizationEngine,
  AnalyticsEngine, VisualizationEngine

## Implementation Plan
7 sub-phases (10A-10G), estimated 14-21 days total.

## First Experiment
A. Original TopBottomEA (no filter)
B. TopBottomEA + RF VOL_EXPANSION filter
C. TopBottomEA + EDL-K2 VOL_EXPANSION filter
Purpose: determine whether TrustLedger provides incremental predictive information.

## Gate Status
DESIGN COMPLETE. Awaiting approval before implementation begins.

---

# PHASE 10A ADDENDUM (2026-08-27): Data Engine + ReplayCore

**Production: UNTOUCHED.**

## Implemented
- `backtest/bar_series.py` — Immutable BarSeries (tuple-backed, TypeError on mutation)
- `backtest/data_engine.py` — CSV loading, OHLC validation, gap detection, dedup/sort
- `backtest/replay_core.py` — Stepping, binary search, peek_next() internal only
- `backtest/replay_view.py` — Read-only facade, NO peek_next()

## Tests
- 75 tests (31 DataEngine + 44 ReplayCore)
- Data hygiene: ~30k flat candles excluded via `hygiene_mask(atr >= 1e-5)`

## Gate Status
COMPLETE. All 75 tests PASS.

---

# PHASE 10B ADDENDUM (2026-08-27): Execution Simulator + Portfolio Risk

**Production: UNTOUCHED.**

## Implemented
- `backtest/execution_simulator.py` — ExecutionSimulator (fill_market/limit/stop, resolve_sl_tp, spread/slippage/commission/swap/margin)
- `backtest/portfolio_risk_engine.py` — PortfolioRiskEngine (apply_fill, close_position, P&L, drawdown, margin, risk limits), PositionSizer variants

## Tests
- 66 tests (37 execution + 29 portfolio risk)
- Deep audit: 9/9 PASS

## Gate Status
COMPLETE. All 66 tests PASS. Full regression 267/267 PASS.

---

# PHASE 10C ADDENDUM (2026-08-27): Strategy + TopBottomEA + EDL Integration + Runner

**Production: UNTOUCHED.**

## Implemented
- `backtest/strategy.py` — Strategy ABC with `on_data(view: ReplayView, account: AccountState) -> List[Order]`
- `backtest/top_bottom_strategy.py` — TopBottomStrategy(Strategy) reproducing EA behavior: BB(20,2.0) squeeze + WPR(110) oversold/overbought + time filter (20:00-03:00) + one position per direction + one-shot per bar + fixed SL/TP + compounding option
- `backtest/trustledger_integration.py` — PredictionProvider ABC, Prediction, EDLPredictionProvider, PrecomputedPredictionProvider, SignalFilter
- `backtest/runner.py` — BacktestRunner, BacktestConfig, ExperimentManifest, BacktestResults, ManifestGenerator

## Tests
- 31 tests (12 strategy + 19 integration/causality/runner)
- Full regression: **298/298 PASS** (75+66+31+126)

## Gate Status
COMPLETE. STOPPED AT GATE — awaiting approval before Phase 10D (analytics + reports).

---

# PHASE 10D ADDENDUM (2026-08-27): Analytics Engine + First Controlled EDL Experiment

**Production: UNTOUCHED.**

## Implemented
- `backtest/analytics.py` — AnalyticsEngine (financial metrics, MAE/MFE, signal analysis, disagreement analysis, comparison table, monthly breakdown)
- `backtest/experiment.py` — ExperimentRunner (three-arm orchestration), RFPredictionProvider, EDLK2PredictionProvider
- `backtest/report.py` — ReportGenerator (self-contained HTML research report)

## Bug Fix
- **SL/TP propagation bug:** `apply_fill()` was not copying SL/TP from Order to Position, causing positions to never close. Fixed by adding `sl_price`/`tp_price` to Fill class and propagating through the chain.

## Tests
- 33 tests (17 analytics + 16 experiment/isolation/report)
- Full regression: **331/331 PASS** (75+66+31+33+126)

## First Controlled Experiment Results

### Configuration
- Symbol: EURUSD | Timeframe: 1H | Bars: 161,153
- EA: TopBottomEA (BB squeeze + WPR 110)
- SL: 800 points (80 pips) | TP: 300 points (30 pips)
- Starting balance: $10,000 | Spread: 0 | Commission: 0

### Results (Default EA)

| Metric | A Baseline | B RF | C EDL-K2 |
|--------|-----------|------|----------|
| Trades | 103 | 93 | 103 |
| Net P&L | -$400.70 | -$4,474.10 | -$400.70 |
| Win Rate | 71.8% | 67.7% | 71.8% |
| Profit Factor | 0.98 | 0.81 | 0.98 |
| Max Drawdown | $4,047.20 | $6,999.90 | $4,047.20 |
| Sharpe | 0.03 | -0.10 | 0.03 |
| Sortino | 0.04 | -0.15 | 0.04 |

### Trade Retention
- RF: 90% retained (93/103), 10 rejected
- EDL: 100% retained (103/103), 0 rejected

### RF vs EDL Disagreement
- Both accept: 73 signals
- Both reject: 0 signals
- RF accept / EDL reject: 0 signals
- EDL accept / RF reject: 9 signals

### Key Findings
1. **RF filter made the EA worse** — rejected trades had better outcomes than accepted trades
2. **EDL filter did not reject any trades** — identical to baseline
3. **The EA itself is not profitable on EURUSD** — negative P&L across all arms
4. **The VOL_EXPANSION prediction did not provide incremental value** in this configuration

### Important Caveats
- Single symbol (EURUSD), single timeframe (1H), single period
- RF predictions use ATR-based heuristic, not a trained RF model
- EA was designed for exotic SGD pairs, not EURUSD
- Results require out-of-sample validation
- **This is NOT a trading claim** — descriptive evidence only

## Gate Status
COMPLETE. STOPPED AT GATE — awaiting approval before Phase 10E (optimization engine or further validation).
