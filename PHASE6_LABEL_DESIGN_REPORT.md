# Phase 6 Label Design Research Report

**Date:** 2026-08-23
**Scope:** Offline label-design experiments ONLY. Production labels, models, and
training code are UNCHANGED. Experimental code: `scripts/phase6_label_lab.py`,
`scripts/phase6_exp_abcd.py`, `scripts/phase6_exp_f.py`, `tests/test_phase6_label_leakage.py`.
**Raw results:** `diagnostics/phase6/exp{A,B,C,D,F}_*.json`

---

## 1. Current-Label Failure Summary (from Phase 5)

- `future_range > 2 x current_ATR` is not horizon-invariant: the numerator scales
  ~sqrt(H) while the denominator is fixed, so HIGH_VOL absorbs 61-93% of samples at
  H=10 by construction.
- Priority HV > TRENDING > RANGING cannibalises trending windows (23k-31k rows per
  intraday TF have efficiency > 0.5 yet are labelled HIGH_VOL).
- Result: 4H/1D models are exact majority-class classifiers; TRENDING F1 = 0 for
  every model type including random forest.

## 2. Experiment A — Horizon-Normalised High Volatility

Definition tested: `norm_ratio = future_range / (sqrt(H) * ATR_i)` with thresholds
0.75..2.00, keeping TRENDING = eff > 0.45, priority unchanged (for comparability).

Class shares at each threshold (full tables in expA JSON):

| TF | H | thr | T% | R% | HV% | maj baseline |
|---|---|---|---|---|---|---|
| 1m | 5 | 1.00 | 20.6 | 47.5 | 31.9 | 0.475 |
| 1m | 5 | 1.25 | 17.8 | 64.9 | 17.4 | 0.649 |
| 5m | 10 | 1.25 | 9.5 | 77.3 | 13.3 | 0.773 |
| 15m | 10 | 1.00 | 6.6 | 61.3 | 32.1 | 0.613 |
| 15m | 10 | 1.25 | 9.9 | 70.0 | 20.1 | 0.700 |
| 1H | 10 | 1.25 | 10.0 | 50.3 | 39.7 | 0.503 |
| 4H | 10 | 1.25 | 15.1 | 44.8 | 40.2 | 0.448 |
| 1D | 10 | 1.25 | 9.8 | 62.0 | 28.3 | 0.620 |

Key effects:
- Majority baselines collapse from 0.61-0.92 (production) to **0.45-0.77** across all
  TFs - structural one-class dominance is eliminated.
- Threshold sensitivity is smooth; no cliff. thr=1.0-1.25 keeps HV in a 20-40% band
  on every TF; thr=2.0 recreates RANGING dominance (HV 7-15%) - too lax.
- Overlap with old conditions: at thr=1.25 on 15m, 12.3% of rows satisfy
  eff>0.5 AND norm_ratio>1.25 (these were previously forced into HV).

## 3. Experiment B — Forward-Volatility Quantiles (leakage-safe)

Thresholds = empirical quantiles of `norm_ratio` computed **on the walk-forward
training region only** (first 90%), applied unchanged to validation/holdout.

Example (15m): q75 = 1.135 -> train/holdout HV share ~25%; q80 = 1.257 -> ~20%.

| TF | q66.7 HV% | q75 HV% | q80 HV% | maj base @q75 |
|---|---|---|---|---|
| 1m | 33.3 | 24.6* | 19.9 | 0.638 |
| 15m | 33.3 | 24.9 | 19.9 | 0.671 |
| 1H | 33.3 | 25.2 | 20.1 | 0.585 |
| 1D | 33.3 | 24.7 | 20.0 | 0.640 |

(*by construction the quantile fixes the TRAINING-region share; holdout tracks it
within sampling noise - verified in leakage tests.)

Quantile formulation guarantees horizon- AND regime-invariant class frequency,
but the threshold itself becomes an estimated parameter (fold-dependent). The fixed
normalised threshold is simpler and nearly equivalent when vol is stationary.

## 4. Experiment D — TRENDING Threshold Behaviour (is it a real state?)

For each threshold, TRENDING rows vs rest on 15m/H=10:

| thr | freq % | median abs ret (pips) vs rest | dir consistency vs rest | MFE/MAE |
|---|---|---|---|---|
| 0.30 | 36.6 | 23.3 vs 3.9 | 0.621 vs 0.453 | 4.25 |
| 0.40 | 24.6 | 28.0 vs 5.4 | 0.632 vs 0.475 | 5.01 |
| 0.45 | 19.7 | 30.5 vs 6.0 | 0.637 vs 0.484 | 5.43 |
| 0.50 | 15.5 | 33.0 vs 6.5 | 0.642 vs 0.491 | 5.92 |
| 0.60 | 9.0 | 37.9 vs 7.4 | 0.646 vs 0.501 | 6.92 |

The state IS behaviourally distinct ex post: 5-6x larger median moves, strongly
one-sided step distribution, and favourable excursion profiles that improve
monotonically with the threshold. The problem is not that TRENDING is meaningless;
it is that none of this is forecastable ex ante from time-T features (Section 7).

## 5. Experiment C — Removing Priority (independent binaries)

Four states with TRENDING = eff>0.40, HIGH_VOL = norm_ratio>1.25:

| TF | LOWVOL+RANGING | LOWVOL+TREND | HIGHVOL+RANGING | **HIGHVOL+TREND** |
|---|---|---|---|---|
| 1m | 61.1% | 21.5% | 7.7% | **9.7%** (n=19,341) |
| 5m | 73.6% | 13.1% | 5.8% | **7.5%** (n=14,956) |
| 15m | 66.5% | 13.4% | 8.9% | **11.3%** (n=22,503) |
| 1H | 47.5% | 12.8% | 20.2% | **19.5%** (n=31,399) |
| 4H | 41.3% | 18.4% | 18.0% | **22.1%** (n=8,833) |
| 1D | 57.4% | 13.6% | 11.0% | **17.0%** (n=968) |

**HIGHVOL+TRENDING is a large, meaningful market state** (7.5-22% of all bars).
Behaviourally it differs sharply from LOWVOL+TRENDING: median |return| is 2.1x
larger (15m: 42.5 vs 20.4 pips) at identical directional consistency (~0.63).
These are fast, wide-range directional markets - exactly what priority resolution
destroys today. Forcing mutual exclusivity loses real information.

## 6. Economic Interpretation of Candidate Regimes

With `norm_ratio = future_range / (sqrt(H) x current_ATR)`:

- **HIGH_VOL (norm_ratio > ~1.25):** "price travelled materially further than the
  current volatility regime implies for this horizon." Horizon- and scale-invariant;
  same meaning at 1m and 1D. Trader reading: surprise/vol expansion.
- **TRENDING (efficiency > ~0.45):** "the path between now and +H was directional -
  most displacement happened one way rather than oscillating." Trader reading:
  follow-through / momentum conditions.
- **RANGING:** neither flag - movement stayed within expected range and without
  sustained direction. Trader reading: mean-reversion conditions.
- The four-state combination adds: HIGHVOL+TREND = breakout/run conditions;
  LOWVOL+TREND = quiet grind; HIGHVOL+RANGING = violent chop; LOWVOL+RANGING =
  dead range.

These interpretations hold identically across all six timeframes because both
quantities are dimensionless and horizon-normalised. No candidate was selected for
class balance; the balance improvements above are consequences of fixing a broken
denominator.

## 7. Experiment F — Predictability from Time-T Features (RF reference)

Same walk-forward protocol as production (5 expanding folds + final 10% holdout),
existing 4 features only, RF(300, depth 12, min_leaf 50). Holdout:

| TF | Cand | dist T/R/HV % | maj base | RF acc | bal acc | macro F1 | RF recall T/R/HV |
|---|---|---|---|---|---|---|---|
| 1m | C1 | 17.8/64.9/17.4 | 0.690 | 0.689 | 0.338 | 0.283 | .000/.996/.02 |
| 1m | C3(q75) | 14.6/60.8/24.6 | 0.638 | 0.639 | 0.338 | 0.272 | .000/.994/.02 |
| 5m | C1 | 9.5/77.3/13.3 | 0.787 | 0.788 | 0.337 | 0.301 | .000/1.00/.01 |
| 15m | C1 | 9.9/70.0/20.1 | 0.705 | **0.723** | 0.367 | 0.341 | .000/.997/.11 |
| 15m | C3(q75) | 8.4/66.7/24.9 | 0.671 | **0.690** | 0.361 | 0.324 | .000/.997/.09 |
| 1H | C1 | 10.0/50.3/39.7 | 0.485 | **0.635** | 0.477 | 0.447 | .000/.65/.79 |
| 1H | C3(q75) | 14.8/60.0/25.2 | 0.585 | **0.675** | 0.482 | 0.458 | .000/.91/.53 |
| 4H | C1 | 15.1/44.8/40.2 | 0.455 | **0.515** | 0.406 | 0.366 | .000/.47/.75 |
| 4H | C3(q75) | 20.7/54.2/25.1 | 0.541 | **0.566** | 0.418 | 0.380 | .000/.85/.40 |
| 1D | C1 | 9.8/62.0/28.3 | 0.617 | 0.617 | 0.351 | 0.303 | .000/.96/.09 |

(C2 = looser variant thr 1.0/t 0.40 - similar or worse; full data in expF JSON.)

Findings:
- **TRENDING recall = 0.000 for every candidate on every timeframe.** Directional
  efficiency over the next H bars is not predictable from current ATR/ADX/RealVol/
  LogReturn under ANY parameterisation. This is now established twice (old and new
  labels), so it is a property of the information set, not the encoding.
- Genuine but modest signal exists for the volatility flag on **1H (+15pt acc over
  majority, HV recall 0.53-0.79)** and **4H (+6pt)**; weak on 15m (+2pt); none on
  1m/5m/1D.
- Balanced accuracy remains far below accuracy everywhere - most headline gain comes
  from better HV/RANGING separation, not three-way discrimination.

## 8. Leakage Verification (Experiment G)

New test suite `tests/test_phase6_label_leakage.py` (9 tests, all passing):
- `test_efficiency_ignores_current_bar` - perturbing bar i does not change forward
  quantities at i (labels use only i+1..i+H).
- `test_labels_use_future_bars_only` - vectorised labels equal a naive loop reference.
- `test_norm_ratio_is_horizon_normalised` - raw_ratio grows with H while norm_ratio
  stays stable on synthetic GBM data (horizon-awareness property).
- `test_train_only_threshold_*` / `test_holdout_share_close_to_train_share` -
  quantile thresholds estimated from the training region only; holdout class share
  tracks the training share within binomial noise.
- `test_wf_bounds_monotonic` / `test_usable_slice_excludes_label_tail` -
  walk-forward ordering intact, tail bars without labels excluded.
- `test_priority_structure` / `test_invalid_rows_are_minus_one`.

Documented caveat: ATR_i (known at time T) enters the label as the volatility
yardstick. This is conditioning information available at decision time, NOT future
information, and matches the economic definition ("relative to what current vol
implies"). Bar-i direction never enters the target.

## 9. Recommended Candidate Label Formulation

**Primary recommendation - two independent binary flags (Exp C form), not 3-class
priority merge:**

- VOL_EXPANSION = norm_ratio > tau_v, with tau_v ~= 1.25 fixed, or per-fold training
  q75 quantile if adaptive calibration is preferred (both validated above).
- TRENDING = directional efficiency > tau_t, with tau_t ~= 0.40-0.45 chosen for the
  intended use (0.40 keeps 12-24% frequency across TFs).

Rationale: the two flags describe economically distinct, non-mutually-exclusive
properties of the SAME future window; the 4-state cross product is well populated
(min cell 5.8%); no artificial priority is needed; and the volatility flag is the
only component with demonstrated ex-ante predictability (1H/4H), which the system
should exploit honestly rather than diluting in a 3-class softmax.

**If a single 3-class target must be retained** (e.g., to avoid touching the EDL
output layer): use C1/C3 as tested - HV = norm_ratio > 1.25 (or train-q75),
TRENDING = eff > 0.45, RANGING = neither, WITHOUT changing priority order away from
HV-first - and accept documented TRENDING un-predictability.

## 10. Rejected Formulations and Why

| Formulation | Reason rejected |
|---|---|
| Production `range > 2xATR` | Not horizon-invariant; creates 61-93% HV dominance |
| norm_ratio thr = 0.75 | Re-introduces HV dominance (52% on 15m); maj base 0.52 |
| norm_ratio thr >= 1.75 | HV collapses to <10%; RANGING dominates instead |
| Quantile q50/q60 | By construction makes HV the modal class (40-50%) |
| Quantile q90 | HV too rare (<10%) to be useful as a regime flag |
| TRENDING thr 0.55-0.60 | Freq < 12%, MFE/MAE attractive but class starved; no predictability gain |
| TRENDING thr 0.30 | Freq 37% but behavioural separation weakest (MFE/MAE 4.25, dir_cons gap smallest) |
| Keeping 3-class with priority | Destroying HIGHVOL+TREND (up to 22% of bars) discards real structure |

## 11. Next Experiment (exact)

**Phase 7 proposal:** Walk-forward evaluation of a TWO-TARGET system using the
recommended binary flags, RF as reference model, existing features only:
1. Target 1: VOL_EXPANSION (binary) - per-TF AUC/F1/recall-at-fixed-FPR; hypothesis
   confirmed signal on 1H/4H, quantify precisely.
2. Target 2: TRENDING (binary) - verify recall truly 0 under best settings before
   declaring it unpredictable from this feature set.
3. Only after those numbers exist: decide whether EDL should be retrained as a
   2-output evidential model (vol flag + trend flag with independent evidence) or
   whether production keeps 3-class C1 labels.
No production changes until Phase 7 numbers exist.

---

**Production status: UNCHANGED.** All experiments ran offline against
`data/multi_tf/` CSVs; models/, layer3_regime/, api/, bridge/ untouched.
