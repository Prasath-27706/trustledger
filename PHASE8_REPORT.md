# Phase 8 Report - VOL_EXPANSION Single-Target Validation

**Date:** 2026-08-23
**Scope:** RESEARCH ONLY. Production models, inference, API, deployment UNTOUCHED.
**Code:** `scripts/phase8_lib.py`, `phase8_head_to_head.py`, `phase8_audit.py`,
`phase8_economic.py`, `phase8_horizon.py`; tests in `tests/test_phase8_target.py` (15).
**Data:** `diagnostics/phase8/` (h2h_{tf}.json, h2h_preds_{tf}.npz, edl_audit.json,
economic_validation.json, horizon_sensitivity.json)

---

## 0. DATA-HYGIENE DISCOVERY (material finding)

While validating 15m economics we found **~30k flat candles (high==low) in the 15m
dataset** whose exponentially-decayed ATR collapses toward zero (12,663 rows below
1e-6). Their `norm_ratio = range/(sqrt(H)*ATR)` explodes to ~1e5-1e7, creating fake
"volatility expansion" labels that any classifier can cheat on via the ATR feature
("predict positive when ATR is tiny").

Remedy: `hygiene_mask(atr) = atr >= 1e-5` (fixed data-quality constant, not tuned;
validated by `TestHygiene`). Effect on holdout AUC:

| TF | rows excluded | RF AUC before -> after |
|---|---|---|
| 15m | 18,342 / 199,942 | 0.693 -> **0.644** |
| 1H | ~5 | 0.840 -> 0.840 (unchanged) |
| 4H | 0 | unchanged |

**Phase 7's "moderate 15m signal" was substantially this artifact.** All Phase 8
results below are hygiene-clean. Earlier phases (5-7) were not; their intraday
numbers should be considered slightly optimistic for 15m.

## 1. Target Definition (per gate decision)

VOL_EXPANSION = norm_ratio > q75, q75 estimated strictly from training rows of each
split (`q75_threshold` is a pure function of its inputs - enforced by tests).
Timeframes: 15m, 1H, 4H only. No TRENDING target exists anywhere in the code
(enforced by `test_no_trending_export`).

## 2. Head-to-Head on Identical Walk-Forward Splits (holdout, H=10)

Holdout evaluated exactly once per model, after fold-based training completed.
No hyperparameter or threshold was tuned against it.

| TF | Model | ROC AUC | PR AUC | F1 | Precision | Recall | R@5%FPR |
|---|---|---|---|---|---|---|---|
| 1H | Random Forest | **0.8402** | 0.73 | 0.587 | 0.65 | 0.53 | 0.47 |
| 1H | Logistic Reg | 0.8053 | - | 0.548 | - | - | - |
| 1H | **EDL-K2** | **0.8204** | 0.70 | 0.585 | 0.74 | 0.48 | 0.45 |
| 4H | Random Forest | 0.6993 | 0.47 | 0.368 | - | - | 0.20 |
| 4H | Logistic Reg | 0.7105 | - | 0.181 | - | - | - |
| 4H | **EDL-K2** | **0.7131** | 0.50 | **0.416** | 0.60 | 0.32 | 0.23 |
| 15m | Random Forest | **0.6436** | 0.34 | 0.051 | - | - | - |
| 15m | Logistic Reg | 0.5925 | - | 0.000 | - | - | - |
| 15m | EDL-K2 | 0.6352 | - | 0.000 | - | - | - |

Fold-by-fold stability (val AUC ranges): 1H EDL .76-.81 stable; 4H EDL .68-.74
stable; 15m all models drift downward across folds (.64 -> .60) - regime decay.
Full tables: h2h_{tf}.json.

Reading:
- **1H**: strong/stable predictive signal suitable for trading-strategy validation.
  EDL-K2 matches RF within noise while additionally producing evidential outputs.
- **4H**: moderate but real signal; EDL-K2 has the best F1/recall balance of the three.
- **15m**: weak after hygiene correction; F1 = 0 at default threshold. Not deployable
  as a detector at H=10.

## 3. Uncertainty / Calibration Audit (requirement 5) - HONEST RESULT

EDL-K2 evidence math verified again (evidence >= 0, alpha = e+1, u = K/S, beliefs
sum to 1, finite under extreme inputs - automated in TestEDLK2Math).

| TF | Brier | ECE(conf) | u error-AUC | u correct vs incorrect (mean) |
|---|---|---|---|---|
| 15m | 0.187 | 0.111 | 0.490 | 0.2090 / 0.2083 |
| 1H | 0.212 | 0.262 | 0.562 | 0.3964 / 0.3975 |
| 4H | 0.221 | 0.212 | 0.506 | 0.3676 / 0.3676 |

- **The evidential uncertainty still does NOT reliably identify errors**
  (u error-AUC 0.49-0.56; only 1H marginally above chance, far from useful).
- Abstention curves remain flat/useless except trivially-tiny coverages
  (e.g. 1H @thr 0.35 keeps a handful of samples at acc 1.0 - n too small to mean
  anything).
- Calibration improved versus production 3-class models in absolute terms
  (Brier ~0.19-0.22), but that reflects the easier binary task, not better
  uncertainty machinery.

**Claim per requirement 5: EDL uncertainty is NOT demonstrated to be useful for
risk control. Any production use must treat model output as a probability score,
not as a confidence-gated signal.**

## 4. Predictive Usefulness Validation (requirement 6) - NOT a profitability backtest

Method (assumptions explicit): straddle-proxy payoff in sqrt(H)*ATR units equals
realised norm_ratio; fair premium = median(norm_ratio) of the evaluation window;
round-trip cost assumed = 5% of premium. Groups: p >= 0.5 (default operating point,
no tuning) vs top-decile score (rank-based, parameter-free).

| TF/Model | group | n | median-ratio lift | exp. rate | hit vs priced premium |
|---|---|---|---|---|---|
| 1H EDL | signal | 2,790 | 2.76x | 89.2% | 88.0% |
| 1H EDL | top decile | 1,611 | 4.37x | 96.7% | 96.7% |
| 1H EDL | non-signal | 13,319 | 0.86x | 44.1% | 39.5% |
| 4H EDL | signal | 585 | 1.49x | 89.1% | 77.4% |
| 15m RF | signal | 116 | 3.75x | 97.4% | 98.3% (small n - fragile) |

Interpretation: predicted expansions genuinely differentiate future market
behaviour on 1H (and moderately on 4H): conditional realised range is ~2.8x the
unconditional median, and ~88-97% of flagged windows actually expand beyond the
priced premium under the stated cost assumption. This is PREDICTIVE validation:
no entry/exit rules, position sizing, or execution modelling exists yet, so no
profitability claim is made. The 1H result is described as a strong/stable
predictive signal suitable for trading-strategy validation - not "tradable".

## 5. Horizon Sensitivity (requirement 7) - ANALYSIS ONLY

EDL-K2 holdout AUC / recall@5%FPR:

| TF | H=5 | H=10 | H=20 |
|---|---|---|---|
| 15m | .634 / .13 | .634 / .12 | .643 / .11 |
| 1H | .767 / .36 | **.815 / .45** | **.844 / .50** |
| 4H | .692 / .19 | .711 / .23 | **.753 / .29** |

Signal grows with horizon everywhere, most strongly on 1H/4H. This is recorded as
analysis only: production horizon remains an open decision requiring the economic
trade-off between detection reliability (larger H) and timeliness (smaller H).
No silent horizon change is proposed here.

## 6. Explicit Production Recommendation (decision gate - NO changes made)

Recommend **conditional GO** for a minimal first deployment:
1. **Deploy scope: 1H only** (optionally 4H as secondary). Both have fold-stable,
   hygiene-clean signals; 1H is the only strong one.
2. **Do NOT deploy 15m** at H=10 (F1=0 post-hygiene). Re-evaluate only if a future
   horizon/economic study justifies it.
3. **Keep 1m/5m/1D excluded**, per standing gate decision.
4. **Model choice**: EDL-K2 is adequate and keeps the evidential stack, but RF is
   equal-or-better on AUC. If uncertainty stays unused (it should, per section 3),
   RF is the simpler production choice; if the evidential architecture is preferred
   for consistency, EDL-K2 loses nothing material on quality.
5. **Treat outputs as probability scores** - do not wire uncertainty-based gating.
6. Mandatory next steps BEFORE wiring API/deployment:
   a. proper trading-strategy definition + realistic backtest (this is what would
      upgrade "strong predictive signal" to any trading claim);
   b. decide production horizon (10 vs 20) explicitly;
   c. re-run audit battery post-retrain;
   d. full regression suite + doc updates.

Nothing in production (models/, layer3_regime/, api/, bridge/, train scripts) was
modified during Phase 8.
