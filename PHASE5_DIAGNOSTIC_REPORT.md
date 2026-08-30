# Phase 5 Diagnostic Report — EDL Uncertainty Audit & Class-Collapse Investigation

**Date:** 2026-08-23
**Scope:** Diagnostic only. No production models, labels, or training code were modified.
**Data:** Same holdout splits and saved best-fold models as produced in Phases 1-4.
**Raw results:** `diagnostics/phase5a_math_audit.json`, `diagnostics/phase5bc_uncertainty.json`, `diagnostics/phase5_labels.json`, `diagnostics/phase5_features_baselines.json`

---

## 1. EDL Mathematical Audit (Phase 5A)

Files inspected: `layer3_regime/multi_tf_edl.py`, `scripts/train_multi_tf.py`
(`edl_loss`, `train_fold`), `layer3_regime/multi_tf_features.py`, model artifacts.

### Verification results (all six production models; z-score inputs sigma = 1, 10, 100)

| Property | Result |
|---|---|
| Evidence non-negative | PASS - softplus(logits), clipped at +/-20 |
| alpha_k = evidence_k + 1 | PASS - identical in training and numpy inference |
| S = sum(alpha_k) | PASS |
| b_k = alpha_k / S (beliefs sum to 1) | PASS |
| u = K/S | PASS - consistent with the Dirichlet formulation used |
| Numerical stability under extreme inputs | PASS - finite everywhere |
| No artificial confidence post-processing | PASS - beliefs computed directly from alphas |

### Findings that matter despite passing math

1. **Evidence saturation (15m):** evidence hits the softplus clip ceiling of exactly
   20.0. Logits routinely exceed the clip, giving total strength up to S=35 and mean
   uncertainty 0.18 - the 15m model is structurally overconfident relative to peers.
2. **Near-constant evidence (4H, 1D):** S in [5.00, 5.54] (4H) and [4.83, 5.35] (1D)
   across 10,000 diverse inputs. Evidence is essentially input-independent, so
   uncertainty is a constant ~0.58-0.60 and carries no sample-level signal.
3. **Mislabeled output field (cosmetic):** `evidence_alphas` in API responses returns
   alphas (= evidence+1), not raw evidence.
4. **Docstring contradiction (latent bug):** `MultiTimeframeEDL.predict()` documents
   `features_4d` as "ALREADY NORMALISED" yet normalises internally. The live API path
   (`api/main.py:487`) passes raw features so behaviour is currently correct, but any
   caller trusting the docstring would double-normalise.
5. **KL regulariser design:** the loss applies KL(Dir(alpha)||uniform) to the full
   alpha vector. Sensoy et al. mask true-class evidence first (A~ = y + (1-y)*alpha)
   so the penalty does not fight correct evidence. Here it suppresses all evidence,
   which partly explains uniformly low strengths (S~4-8) outside 15m.
6. **OOD score is a heuristic:** mean(|z|) with fixed thresholds (1.5/2/3). Not derived
   from the Dirichlet machinery and unrelated to evidential uncertainty.

### Verdict 5A
The EDL implementation is **mathematically sound and internally consistent**. The
problem is not arithmetic - it is that evidence magnitudes carry little sample-specific
information.

---

## 2. Holdout Prediction Setup (Phase 5B basis)

Saved best-fold weights + scalers replayed over each holdout split, replicating the
training-time inference path exactly. Accuracies reproduce training logs:

| TF | n | Acc |
|---|---|---|
| 1m | 19,994 | 0.5683 |
| 5m | 19,994 | 0.7339 |
| 15m | 19,994 | 0.7234 |
| 1H | 16,109 | 0.7559 |
| 4H | 3,984 | 0.8750 |
| 1D | 564 | 0.9238 |

---

## 3. Does Uncertainty Distinguish Errors? (Phase 5B)

**No.** Uncertainty for correct vs incorrect predictions is statistically identical:

| TF | u correct (mean/med) | u incorrect (mean/med) | AUC (low-u => correct) |
|---|---|---|---|
| 1m | 0.6348 / 0.6366 | 0.6332 / 0.6309 | 0.571 |
| 5m | 0.6410 / 0.6411 | 0.6428 / 0.6411 | 0.472 |
| 15m | 0.1803 / 0.1910 | 0.1786 / 0.1842 | 0.514 |
| 1H | 0.7343 / 0.7355 | 0.7431 / 0.7415 | **0.373** |
| 4H | 0.5847 / 0.5865 | 0.5842 / 0.5859 | 0.501 |
| 1D | 0.5960 / 0.5973 | 0.5981 / 0.5996 | **0.393** |

- AUC ~0.5 = chance separation. On **1H and 1D the signal is inverted** (AUC < 0.4):
  lower uncertainty associates with MORE errors - the model is confidently wrong there.
- Evidence/strength adds nothing beyond belief mass because u = K/S links them
  deterministically.

### Calibration

| TF | Brier (multiclass) | ECE (15 bins) |
|---|---|---|
| 1m | 0.670 | 0.107 |
| 5m | 0.509 | 0.231 |
| 15m | 0.483 | 0.104 |
| 1H | 0.509 | 0.299 |
| 4H | 0.475 | **0.490** |
| 1D | 0.463 | **0.562** |

- Brier scores near majority-prior levels (~0.45-0.67) confirm predictions barely beat
  class priors.
- 4H/1D ECE ~0.49-0.56: severely miscalibrated. Beliefs hover at 0.55-0.65 while
  realised accuracy comes almost entirely from class imbalance.
- 15m reliability curve closest to diagonal (conf 0.63 -> acc 0.75; conf 0.67 -> acc
  0.84) but still over-confident mid-range.

### Verdict 5B
**The EDL uncertainty signal does NOT tell us when the model is likely to be wrong.**
Where it deviates from chance it points the wrong way (1H, 1D).

---

## 4. Abstention Simulation (Phase 5C)

Rule: refuse prediction when u > threshold.

| TF | thr=0.2 | thr=0.3 | thr=0.4 | thr=0.5 |
|---|---|---|---|---|
| 1m | 100% abstain | 100% | 100% | 100% |
| 5m | 100% | 100% | 100% | 100% |
| 15m | 33.1%, cov 0.67, acc 0.7308 | 0% (acc 0.7234) | 0% | 0% |
| 1H | 100% | 100% | 100% | 100% |
| 4H | 100% | 100% | 100% | 100% |
| 1D | 100% | 100% | 100% | 100% |

- Thresholds 0.2-0.5 are unreachable on five of six models because their uncertainty
  floor sits above 0.5 (u ranges: 1m [0.45, 0.84], 5m [0.37, 0.77], 1H [0.27, 0.87],
  4H [0.54, 0.60], 1D [0.56, 0.62]).
- The only usable case (15m, thr=0.2) improves accuracy +0.7pt for 33% coverage loss -
  negligible risk-control value. Per-class recall/F1 among retained samples show no
  meaningful improvement.

### Verdict 5C
**Abstention on this uncertainty provides no useful risk-control mechanism.**

---

## 5. Exact Label Distributions & Majority Baselines (Collapse Step 1)

Overall distribution at production horizons, with majority-class baseline vs achieved
holdout accuracy (skill = acc - baseline):

| TF | H | TRENDING | RANGING | HIGH_VOL | Maj baseline | Model acc | Skill |
|---|---|---|---|---|---|---|---|
| 1m | 5 | 7.6% | 56.2% | 36.2% | 0.5621 | 0.5683 | **+0.006** |
| 5m | 10 | 0.4% | 38.4% | 61.1% | 0.6114 | 0.7339 | +0.123 |
| 15m | 10 | 1.1% | 34.8% | 64.2% | 0.6420 | 0.7234 | +0.081 |
| 1H | 10 | 2.7% | 25.3% | 72.0% | 0.7203 | 0.7559 | +0.036 |
| 4H | 10 | 2.0% | 10.5% | 87.5% | 0.8750 | 0.8750 | **+0.000** |
| 1D | 10 | 0.04% (n=2) | 7.6% | 92.4% | 0.9238 | 0.9238 | **+0.000** |

Per-fold train/val distributions follow the same shape (full tables in
`diagnostics/phase5_labels.json`). Fold majority baselines span 0.51-0.69 intraday and
0.87-0.94 on 4H/1D.

**Headline accuracies are misleading:** 87.5% (4H) and 92.4% (1D) equal their majority
baselines exactly; the models have zero discriminative skill there. The 1m model adds
only +0.6pt over its baseline. Only 5m (+12.3pt) and 15m (+8.1pt) show real skill.

---

## 6. Label Definition Audit (Collapse Step 2)

Implemented definitions in `generate_forward_labels()`:
- efficiency = |c[i+H] - c[i+1]| / sum(|delta close|) over window i+1..i+H
- TRENDING: efficiency > 0.5; RANGING: efficiency <= 0.3 OR tiny return
- HIGH_VOL: future range > 2 x current ATR; Priority: HIGH_VOL > TRENDING > RANGING

### Priority cannibalisation (all usable rows per TF)

| TF | final TRENDING | final RANGING | final HIGH_VOL | eff>0.5 consumed by HV |
|---|---|---|---|---|
| 1m | 16,130 | 110,117 | 73,700 | **28,882** |
| 5m | 1,065 | 74,009 | 124,868 | **23,108** |
| 15m | 2,152 | 70,606 | 127,184 | **28,797** |
| 1H | 3,833 | 41,850 | 115,412 | **31,406** |
| 4H | 785 | 4,145 | 34,916 | 10,615 |
| 1D | 2 | 394 | 5,247 | 1,071 |

- On 1m, HIGH_VOL priority absorbs 28,882 samples whose efficiency already exceeded
  0.5 - nearly twice the surviving TRENDING count (16,130). Trending windows are
  usually also wide-range windows, so HIGH_VOL claims them first.
- Efficiency percentiles (median/p90/p95): 1m 0.23/0.70/0.83; 5m 0.18/0.53/0.64;
  1H 0.26/0.66/0.78; 1D 0.27/0.60/0.70. The >0.5 cut sits deep in the upper tail;
  after priority resolution almost none of it survives on higher TFs.
- Tiny-return condition fires on ~0 rows (it is effectively dead code).

### Is HIGH_VOL dominance caused by the label definition? YES.

Future range scales ~sqrt(H) * sigma while the denominator (current ATR) is fixed.
As H grows, range_ratio concentrates above 2.0 regardless of market state:
- 1m: HV share 36.9% (H=5) -> 63.8% (H=10) -> 85.0% (H=30)
- 1D: HV share 31.6% (H=3) -> 60.8% (H=5) -> 93.0% (H=10)

The threshold is not horizon-invariant. Combined with priority ordering, HIGH_VOL
structurally cannibalises the other classes at H=10.

---

## 7. Horizon Sensitivity (Collapse Step 3)

Class shares / majority baseline / median efficiency per candidate horizon:

| TF | H | T% | R% | HV% | maj base | medEff |
|---|---|---|---|---|---|---|
| 1m | 5 | 8.1 | 55.1 | 36.9 | 0.551 | 0.234 |
| 1m | 10 | 0.2 | 36.0 | 63.8 | 0.638 | 0.132 |
| 1m | 15 | 0.0 | 24.2 | 75.8 | 0.758 | 0.098 |
| 1m | 30 | 0.0 | 15.0 | 85.0 | 0.850 | 0.067 |
| 5m | 5 | 10.0 | 55.7 | 34.3 | 0.557 | 0.258 |
| 5m | 20 | 0.1 | 19.9 | 80.1 | 0.801 | 0.135 |
| 15m | 5 | 10.5 | 51.0 | 38.5 | 0.510 | 0.286 |
| 15m | 20 | 0.3 | 19.3 | 80.4 | 0.804 | 0.159 |
| 1H | 5 | 9.4 | 39.5 | 51.1 | 0.511 | 0.321 |
| 1H | 20 | 2.6 | 6.4 | 91.0 | 0.910 | 0.230 |
| 4H | 5 | 12.3 | 22.9 | 64.8 | 0.648 | 0.426 |
| 1D | 3 | 27.4 | 41.0 | 31.6 | 0.410 | 0.472 |
| 1D | 5 | 7.2 | 32.0 | 60.8 | 0.608 | 0.374 |

Interpretation (not "pick whatever balances classes"):
- Median directional efficiency decays roughly as 1/sqrt(H) with horizon (1m: 0.234 at
  H=5 down to 0.067 at H=30). A fixed eff>0.5 threshold therefore defines an ever-
  rarer event as H grows - TRENDING evaporates by construction.
- Economic meaning: H=10 bars means 50 min (1m), 50 min-equivalent... concretely
  10 bars = 50min (1m), 50min (5m), 150min (15m), 10h (1H), 40h (~1 trading week, 4H),
  10 days (1D). Predicting a *regime* 10 days ahead from today's snapshot is a much
  weaker hypothesis than predicting it 50 minutes ahead. The horizons are NOT
  economically comparable across timeframes: shorter horizons (H=3-5) keep all three
  classes populated on every TF.
- If the intent is "predict the regime for the near-future of THIS timeframe", then
  H should scale to a roughly constant wall-clock horizon or be defined via expected
  range rather than a fixed bar count.

---

## 8. Feature Sufficiency (Collapse Step 4)

Question: do the four current features contain ANY information about the new labels?

### Mutual information (train split, nats)

| TF | ATR/close | ADX | RealVol | LogReturn |
|---|---|---|---|---|
| 1m | 0.118 | 0.089 | 0.097 | 0.069 |
| 5m | 0.142 | 0.131 | 0.140 | 0.132 |
| 15m | 0.124 | 0.101 | 0.076 | 0.100 |
| 1H | 0.032 | **0.003** | 0.038 | 0.029 |
| 4H | 0.020 | **0.0007** | 0.016 | 0.004 |
| 1D | 0.017 | **0.0003** | 0.016 | 0.007 |

- On 4H/1D the features carry essentially ZERO information about the labels
  (ADX MI ~ 0.0003-0.0007 nats). This is why every classifier collapses to majority.
- ADX is nearly useless everywhere for these forward-looking labels (it measures
  current trend, which is weakly related to future regime at H=10).
- Class-wise feature distributions overlap heavily; point-biserial correlations are
  all below ~0.15 in absolute value (see JSON).

### Random-forest importances (holdout model)

| TF | ATR/close | ADX | RealVol | LogReturn |
|---|---|---|---|---|
| 5m | 0.543 | 0.147 | 0.288 | 0.022 |
| 15m | 0.489 | 0.202 | 0.202 | 0.107 |
| 1H | 0.337 | 0.036 | 0.210 | 0.417 |

ATR/close and RealVol dominate - i.e., the only real signal is volatility level
(volatility clustering). That is exactly what a HV-vs-rest classifier can exploit.

---

## 9. Baselines vs EDL (Collapse Step 5)

Same expanding-window walk-forward protocol, same features/labels/splits.
Holdout results:

### Accuracy

| TF | Majority | LogReg | RandomForest | EDL | Best |
|---|---|---|---|---|---|
| 1m | 0.5646 | 0.5676 | 0.5700 | 0.5683 | RF (+0.002 vs EDL) |
| 5m | 0.6114 | 0.7298 | **0.7365** | 0.7339 | RF |
| 15m | 0.6420 | 0.7396 | **0.7635** | 0.7234 | **RF +4.0pt over EDL** |
| 1H | 0.7203 | 0.7213 | **0.7755** | 0.7559 | **RF +2.0pt over EDL** |
| 4H | 0.8750 | 0.8750 | 0.8750 | 0.8750 | ALL identical (= baseline) |
| 1D | 0.9238 | 0.9238 | 0.9238 | 0.9238 | ALL identical (= baseline) |

### Per-class F1 (RANGING / HIGH_VOL; TRENDING = 0.000 for every method on every TF)

| TF | Majority R/HV | LogReg R/HV | RF R/HV | EDL R/HV |
|---|---|---|---|---|
| 5m | 0.000/0.759 | 0.493/0.816 | 0.507/0.821 | 0.498/0.820 |
| 15m | 0.000/0.782 | 0.493/0.826 | 0.528/0.844 | 0.434/0.818 |
| 1H | 0.000/0.837 | 0.031/0.837 | 0.390/0.864 | 0.322/0.853 |

**EDL does NOT outperform simple baselines.** A plain random forest beats it on 15m
(+4.0pt) and 1H (+2.0pt), ties it on 5m/1m, and everything ties at the majority
baseline on 4H/1D. Logistic regression alone matches or exceeds EDL on 15m.

---

## 10. Root Causes

### TRENDING collapse (F1 = 0 everywhere)
1. **Rarity:** 0.4-2.7% of samples above 1m; efficiency > 0.5 over H=10 sits in the
   extreme tail since median efficiency decays ~1/sqrt(H).
2. **Priority cannibalisation:** HIGH_VOL absorbs 23k-31k would-be-TRENDING samples
   per intraday TF (trending windows are usually wide-range too).
3. **No signal:** even the random forest never predicts TRENDING (F1=0.000) -
   current ATR/ADX/RealVol/LogReturn simply do not forecast directional efficiency
   over the next 10 bars.

### RANGING collapse on 4H/1D
1. At H=10, RANGING shrinks to 10.5% (4H) and 7.6% (1D) while HIGH_VOL takes 87-92%.
2. With MI ~ 0, no classifier can find the minority class; every model (majority,
   logreg, RF, EDL) converges to always-HIGH_VOL.

### Is HIGH_VOL dominance caused by the label definition? YES
The `future_range > 2 x current_ATR` threshold compares a sqrt(H)-scaling quantity
against a fixed one. At H=10 it is satisfied 61-93% of the time by construction,
before any market state is considered. Priority ordering then removes the most
informative remaining samples from TRENDING/RANGING.

---

## 11. Answers to the Five Framing Questions

A. **Is the EDL implementation mathematically sound?** Yes - evidence, alphas,
   beliefs, uncertainty all verified correct and numerically stable.
B. **Is its uncertainty actually informative?** No - indistinguishable between
   correct/incorrect predictions; inverted on 1H/1D; abstention at u>0.5 abstains
   100% on five of six models.
C. **Is the 3-class formulation viable?** Not as currently parameterised. The
   horizon-invariant volatility threshold plus priority ordering makes the classes
   structurally imbalanced and partially mutually exclusive.
D. **Do the four features contain predictive information?** Only about the
   HIGH_VOL-vs-RANGING distinction via volatility clustering (ATR/close, RealVol),
   and only intraday (5m/15m/1H). Near-zero information on 4H/1D; zero anywhere for
   TRENDING.
E. **Are the horizons sensible?** No. Fixed bar counts with a fixed ATR-multiple
   threshold are not horizon-invariant and not economically comparable across TFs
   (50 minutes vs 10 days ahead).

---

## 12. Recommendation for the Next Experiment

Ordered by causal impact (do ONE change at a time, re-run this diagnostic battery
after each):

1. **Fix the label definition first** (highest leverage):
   - Make the volatility threshold horizon-invariant, e.g. compare future range to
     the *expected* range under current vol: range_ratio = future_range /
     (sqrt(H) x ATR_i) with threshold ~1.0-1.25, OR define HIGH_VOL by realised
     forward volatility quantiles computed per-horizon (e.g. top tercile).
   - Reconsider priority: evaluate labels without priority suppression (e.g., allow
     TRENDING+HIGH_VOL co-occurrence or resolve by efficiency first).
2. **Re-evaluate horizons with economic meaning:** pick per-TF horizons targeting a
   comparable wall-clock horizon (e.g. next 2 hours: 1m->120? impractical; better:
   5m->24, 15m->8, 1H->2) or keep bar-based but re-derive thresholds per horizon.
3. **Only then consider class rebalancing** (weights/resampling) if imbalance
   persists after the label fix - the current imbalance is manufactured by the
   definition, not the market.
4. **Keep the model simple until data improves:** the random forest already dominates
   EDL; use it as the reference model for any future label iteration. Do not invest
   in architecture before labels carry learnable signal.
5. **Treat uncertainty as unvalidated:** any risk-control use of EDL uncertainty
   should be suspended until a post-fix audit shows AUC(u => error) meaningfully
   above 0.5 and ECE < ~0.05.

Things explicitly NOT done in this phase (per instructions): no class merging, no
class weights, no oversampling, no loss changes, no new data sources, no model
complexity changes. Production models were left untouched.

---

## Appendix: Artifacts

- `diagnostics/phase5a_math_audit.json` - mathematical verification details
- `diagnostics/phase5_holdout_{tf}.npz` - per-sample holdout predictions
  (y_true, y_pred, belief_pred, S, u, evidence_pred)
- `diagnostics/phase5bc_uncertainty.json` - uncertainty/error separation, calibration,
  abstention simulation
- `diagnostics/phase5_labels.json` - fold distributions, priority audit, horizon sweep
- `diagnostics/phase5_features_baselines.json` - MI, correlations, class stats,
  baseline walk-forward folds and holdout metrics
- Scripts: `scripts/phase5_edl_audit.py`, `scripts/phase5_uncertainty.py`,
  `scripts/phase5_labels.py`, `scripts/phase5_features_baselines.py`
