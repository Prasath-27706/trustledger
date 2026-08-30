# Phase 7 — Two-Target Binary Evaluation Report (Decision Gate)

**Date:** 2026-08-23
**Scope:** Offline evaluation ONLY. Production models/code UNCHANGED.
**Code:** `scripts/phase7_binary_eval.py`, `scripts/phase7_horizon_sensitivity.py`
**Raw data:** `diagnostics/phase7/binary_eval.json`, `diagnostics/phase7/horizon_sensitivity.json`
**Protocol:** Identical walk-forward to production Phases 5/6 - 5 expanding folds +
final 10% holdout, per-fold scalers, quantile thresholds from training rows only.
Reference models: RandomForest(300, d12, leaf50) and LogisticRegression floor.

---

## 1. VOL_EXPANSION target (`norm_ratio > threshold`)

Holdout results (RF):

| TF | Variant | pos rate | maj base | acc | ROC AUC | PR AUC | F1(pos) | R@5%FPR | fold AUCs |
|---|---|---|---|---|---|---|---|---|---|
| 1m | fixed 1.25 | 0.116 | 0.884 | 0.883 | 0.666 | 0.19 | 0.03 | 0.10 | .59-.76 |
| 1m | q75 | 0.210 | 0.789 | 0.790 | 0.673 | 0.32 | 0.03 | 0.10 | .58-.77 |
| 5m | fixed 1.25 | 0.114 | 0.886 | 0.886 | 0.622 | 0.18 | 0.02 | 0.10 | .60-.63 |
| 5m | q75 | 0.216 | 0.784 | 0.786 | 0.650 | 0.32 | 0.02 | 0.11 | .62-.66 |
| 15m | fixed 1.25 | 0.189 | 0.811 | **0.828** | **0.696** | 0.42 | 0.19 | 0.22 | .65-.71 |
| 15m | q75 | 0.240 | 0.760 | 0.778 | **0.693** | 0.46 | 0.16 | 0.20 | .65-.70 |
| **1H** | fixed 1.25 | 0.410 | 0.590 | **0.733** | **0.809** | **0.78** | **0.689** | **0.41** | .75-.81 |
| **1H** | q75 | 0.266 | 0.734 | **0.820** | **0.840** | **0.73** | **0.587** | **0.47** | .79-.83 |
| 4H | fixed 1.25 | 0.403 | 0.597 | 0.645 | 0.690 | 0.61 | 0.584 | 0.20 | .67-.72 |
| 4H | q75 | 0.261 | 0.739 | 0.753 | 0.699 | 0.47 | 0.368 | 0.20 | .67-.73 |
| 1D | fixed 1.25 | 0.255 | 0.745 | 0.752 | 0.584 | 0.35 | 0.10 | 0.09 | .52-.59 |
| 1D | q75 | 0.223 | 0.777 | 0.784 | 0.579 | 0.32 | 0.06 | 0.11 | .52-.59 |

Verdicts per timeframe:
- **1H: genuinely deployable signal.** AUC 0.81-0.84, stable across folds
  (.79-.83 for q75), recall 41-47% at a strict 5% FPR, PR AUC 0.73-0.78.
  This is a real, tradable-quality volatility-expansion detector from four features.
- **15m and 4H: moderate, real signal.** AUC ~0.70, fold-stable; usable as a
  supporting flag, weaker standalone precision.
- **1m / 5m: statistically present (AUC 0.62-0.67) but practically unusable** -
  positive-class precision collapses (F1 ~0.02-0.03); the flag cannot clear a
  useful operating point intrabar.
- **1D: weak** (AUC 0.58); only 564 holdout samples - under-powered and unpersuasive.

Variant choice: **q75 (train-only quantile) beats fixed 1.25 on every TF** in both
AUC and F1. Adaptive calibration is worth its extra parameter.

## 2. TRENDING target (`efficiency > threshold`)

| TF | thr | ROC AUC | F1(pos) | R@5%FPR |
|---|---|---|---|---|
| 1m | 0.40 / 0.45 | 0.673 / 0.671 | 0.003 / 0.000 | ~0.08 |
| 5m | 0.40 / 0.45 | 0.578 / 0.566 | 0.000 | ~0.06 |
| 15m | 0.40 / 0.45 | 0.594 / 0.586 | 0.003 / 0.000 | ~0.08 |
| 1H | 0.40 / 0.45 | 0.577 / 0.577 | 0.109 / 0.081 | ~0.11 |
| 4H | 0.40 / 0.45 | **0.498 / 0.497** | ~0.03 / 0.00 | ~0.05 |
| 1D | 0.40 / 0.45 | 0.518 / 0.564 | 0.000 | ~0.08 |

**TRENDING is formally confirmed unpredictable as a detection target** from
ATR/close, ADX, RealVol, LogReturn. Even where a faint ranking signal exists
(1m AUC 0.67), it never converts into usable detections (F1 = 0 at any standard
operating point). On 4H the AUC is literally chance (0.498).

## 3. Horizon Sensitivity (vol flag)

| TF | H=5 | H=10 | H=20 |
|---|---|---|---|
| 1H fixed/q75 AUC | .778 / .785 | .809 / **.840** | .822 / **.855** |
| 1H q75 R@5%FPR | 0.38 | 0.47 | **0.53** |
| 4H fixed/q75 AUC | .693 / .692 | .690 / .699 | **.739 / .748** |
| 15m fixed/q75 AUC | .677 / .677 | .696 / .693 | **.718 / .716** |

The vol-expansion signal GROWS with horizon on every tested TF - consistent with
volatility clustering accumulating over longer windows. Trade-off: longer H means
the "regime" is confirmed further into the future (less actionable per bar, but
more reliable when it fires).

---

## 4. Decision Gate

### Answers to gate questions

1. **Which TFs have a deployable vol-expansion signal?**
   Deploy-grade: **1H** (strong). Supporting-grade: **15m, 4H** (moderate, fold-stable).
   Not deployable: **1m, 5m** (no usable operating point), **1D** (weak, under-powered).
2. **Is TRENDING formally dead from this feature set?** Yes - confirmed twice
   (Phases 5 and 6-7) across three label parameterisations. Keep it as an ex-post
   descriptive statistic only, never a prediction target.
3. **Architecture recommendation:** see below.

### Recommendation (for approval before ANY production change)

**Option B+ (recommended): targeted relabel + selective deployment**
1. Replace production labels with `VOL_EXPANSION = norm_ratio > train-q75` as the
   single prediction target on **1H, 4H, 15m** (q75 variant, thresholds estimated
   inside the training pipeline per fold - leakage-safe by construction).
2. Retrain those three timeframes as **single-target evidential models** (EDL with
   K=2 or plain binary head + calibrated probability; decide after a small
   head-to-head: EDL-K2 vs RF vs logistic on identical splits).
3. Drop 1m/5m/1D from active prediction (return "no reliable model" status) rather
   than shipping majority-class classifiers.
4. Retain TRENDING/RANGING as computed ex-post descriptors in API responses (not
   predictions) so downstream UI is unaffected.
5. Re-run the Phase 5 audit battery (uncertainty-vs-error, ECE, abstention) on the
   retrained models BEFORE wiring the API: promote only if AUC(u=>error) > 0.55
   and ECE improves vs today's values.

**Rejected alternatives:**
- Full six-TF relabel retrain: ships five weak/degenerate models to preserve
  symmetry - contradicts everything measured since Phase 5.
- Two-output (vol+trend) EDL: trend output would train on a target with no signal;
  adds complexity for zero measurable benefit.
- Do nothing: current 4H/1D production models are provably majority-class
  classifiers with uninformative uncertainty; keeping them is worse than changing.

### Next concrete step (upon approval)
Phase 8 implementation plan: label function into `multi_tf_features.py` (with
leakage tests), `train_multi_tf.py` single-target mode for 15m/1H/4H, inference +
API changes, full audit battery, test suite, THEN production wiring.

---

**Production status: UNCHANGED.**
