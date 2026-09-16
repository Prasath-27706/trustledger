# PATENT EXAMINER'S OFFICE ACTION — TRUSTLEDGER

**Application:** TrustLedger — PFC/P-CRC, R-EECR, Meta-Cognitive Guardian  
**Examiner:** [Acting]  
**Status:** **NON-FINAL REJECTION** — All claims rejected under 35 U.S.C. §§ 101, 102, 103, 112  

---

## REJECTION UNDER 35 U.S.C. § 101 — JUDICIAL EXCEPTION (ALICE/MAYO)

**Claims 1–5 are directed to an abstract idea — mathematical relationships on a provenance graph with no meaningful technological improvement.**

The PFC operator `P: (Π_t, Θ_t) → Θ_{t+1}` is a purely mathematical mapping. Under *Alice* step 1, the claims recite: (a) computing a weighted quantile, (b) exponential decay weighting by graph distance, (c) generating an interval. These are mathematical operations that could be performed by a human with pencil and paper.

Under *Alice* step 2, the "directed provenance graph controller" and "uncertainty calibration processor" are generic computer components performing generic functions. The claims fail to provide an inventive concept that transforms the abstract idea into a patent-eligible application. The "provenance graph" is merely a data structure — storing data in a graph does not make an abstract idea patent-eligible (*Digitech Image Tech. v. Electronics for Imaging*, 758 F.3d 1344).

---

## REJECTION UNDER 35 U.S.C. § 102 — ANTICIPATION

### Claim 1 (Independent System Claim) is anticipated by:

**A) CN121682744A — "Intelligent multi-sensor data fusion processing system and method"** (2024)

CN121682744 discloses: a multi-source data ingestion interface [§1.1]; an evidential fusion module using DS theory [§1.2]; an uncertainty/confidence calibration processor using adaptive Kalman filtering and dynamic confidence via error entropy, generating fused output with confidence bounds [§1.3]; and a closed-loop performance feedback optimization module where execution outcome metrics dynamically adjust calibration parameters [§1.4]. The "performance feedback" is functionally equivalent to the claimed "directed provenance graph controller" — outcome metrics are fed back to adjust calibration state.

**B) UniCR — "Trusted Uncertainty in LLMs: A Unified Framework for Confidence Calibration and Risk-Controlled Refusal"** (Oehri et al., 2025)

UniCR discloses: heterogeneous evidence input ingestion [§1.1]; multi-evidence fusion into a calibrated probability [§1.2]; temperature-scaled calibration processor generating confidence bounds [§1.3]; and risk-controlled refusal where execution outcomes adjust the calibration state — formally equivalent to "execution outcome metrics recorded as structural nodes... fed back as control state variables" [§1.4]. UniCR's "conformal risk control" directly anticipates the "distribution-free coverage intervals" of Claim 3.

**C) US11069161B2 — "Adaptive sensor fusion"** (Ford, 2021)

US11069161B2 discloses: multi-source data ingestion (multiple vehicle sensors) [§1.1]; an evidential fusion module using RL-optimized weights [§1.2]; a "system health monitor" generating confidence/uncertainty metrics on fused data [§1.3]; and "modifying fusion weights based on performance" via trained neural network [§1.4]. Ford's "system health monitor" is structurally and functionally equivalent to the claimed uncertainty calibration processor with feedback control.

**D) P1GPT — "Multi-agent LLM workflow for multi-modal financial information analysis"** (Lu et al., 2025, arXiv:2510.23032)

Anticipates Claims 1 and 5 entirely: "multi-agent" = multi-source ingestion [§1.1]; "integration-time synthesis" = evidential fusion [§1.2]; "confidence scores for each agent" = uncertainty calibration processor [§1.3]; "dynamic weight assignment based on agent performance" = provenance feedback controller with structural feedback from execution outcomes [§1.4]; explicitly applied to financial trading [Claim 5].

### Claim 2 (Independent Method Claim) is anticipated by:

**E) SHMIF — "Selective Human-Machine Integration Framework for Financial Decision Support"** (Egerton & Nelson, 2025)

SHMIF discloses: ingesting evidence inputs (market data, model predictions) [§2.1]; calculating non-conformity scores via prediction errors [§2.2]; adjusting routing thresholds based on model uncertainty [§2.3]; and "inhibiting automated decision" by routing to human operators when uncertainty is high [§2.4]. The "non-conformity score" language in Claim 2.2 is merely a renaming of SHMIF's "prediction error and confidence scoring."

**F) US20250077778A1 — "Producing calibrated confidence estimates for open-ended answers"** (Microsoft, 2025)

Anticipates Claim 2: ingesting current event description [§2.1]; computing description-based (COE) and cause-based (RCE) confidence scores which are functionally equivalent to non-conformity scores [§2.2]; adjusting calibration mapping via historical event comparison [§2.3]; generating refusal/safe-mode output when calibrated confidence is insufficient [§2.4].

### Claim 3 (Dependent — Conformal Prediction) is anticipated by:

**G) US20250077778A1** plus **UniCR** — both explicitly teach conformal risk control and distribution-free coverage guarantees for calibrating confidence bounds. No additional patentable weight.

### Claim 4 (Dependent — Bayesian/Evidential) is anticipated by:

**H) US20140006334A1 — "Bayesian evidence fusion"** (2014) — explicitly teaches Bayesian credible set updating.  
**I) TMC — "Trusted Multi-View Classification with Dynamic Evidential Fusion"** (Han et al., 2022) — teaches Dempster-Shafer uncertainty frame updating exactly as claimed.

### Claim 5 (Dependent — Financial Trading) is anticipated by:

**J) P1GPT** (Lu et al., 2025) — anticipates fully. **SHMIF** (Egerton & Nelson, 2025) — anticipates fully. Adding "financial price feeds" or "order fill slippage" to the apparatus of Claim 1 does not distinguish it from prior art that already operates in the financial domain.

---

## REJECTION UNDER 35 U.S.C. § 103 — OBVIOUSNESS

Even if claims 1–5 are not anticipated, they are rendered **obvious** over the cited prior art under multiple rationales:

### A) Connecting provenance tracking to calibration is obvious

**AU2025905709A0** (Johnston, 2025) teaches W3C PROV-based decision provenance for AI-assisted workflows. **CN121682744A** teaches adaptive calibration with closed-loop feedback. A skilled artisan seeking to improve the auditability of CN121682744A's adaptive calibration would naturally integrate AU2025905709A0's provenance tracking — the combination is the predictable union of two known elements, each performing its known function.

### B) Weighted conformal quantile is standard statistics

The "provenance-weighted quantile" `q_alpha` is standard **importance-weighted quantile estimation** applied to conformal prediction — disclosed in Tibshirani et al. (2019, *Journal of the Royal Statistical Society*). Using exponential decay `exp(-d_prov/scale)` as the weighting scheme is **EWMA (Exponentially Weighted Moving Average)**, a standard time-series technique known since the 1950s (Brown, 1956, *Exponential Smoothing for Predicting Demand*). The "provenance" distance `d_prov` in the actual implementation (`provenance.py:109`) is simply `temporal_difference + depth_factor` — a straightforward combination of two well-known weighting criteria. No non-obvious technical effect arises.

### C) R-EECR is well-known DS theory with standard entropy gating

**CN113177610A** (2021) teaches weighted conflict evidence fusion with fuzzy classification and threshold-based gating. **CN111625775A** (2020) teaches Hellinger distance + reliability entropy for weight factors in DS fusion. The "regime entropy discount" λ_t = exp(-β·K_t/(1-H(R_t))) is a straightforward application of **reliability entropy** (CN111625775A) with a **regime condition lookup table** — a trivial design choice. Moreover, H(R_t) is a fixed 3-value lookup table (0.2, 0.4, 0.8), not a learned quantity — this is a design parameter, not an invention.

### D) Meta-Cognitive Guardian is a known weighted-sum threshold

M_t = 0.4·S_feed + 0.4·S_drift + 0.2·S_regime is a simple **linear weighted sum** with a threshold. Evaluating feed latency, calibration drift, and regime stability are standard trading system monitoring functions. **SHMIF** (2025) already teaches uncertainty-aware routing with threshold-based human escalation. The claimed "Meta-Cognitive Guardian" is a less sophisticated version of SHMIF's "Uncertainty-Aware Routing Model."

### E) The "non-obvious" combination argument fails

The patent argues the combination of individual elements is non-obvious because "no system combines all three." However, the *KSR v. Teleflex* standard holds that a combination of known elements is obvious when the combination yields predictable results. The claimed system is merely: (1) conformal prediction + (2) exponential weighting + (3) graph storage + (4) a linear threshold. Each element is known, the combination is predictable — it's a textbook *KSR* case.

---

## REJECTION UNDER 35 U.S.C. § 112 — INDEFINITENESS & LACK OF ENABLEMENT

### A) Claims are indefinite (§ 112(b))

- **"Directed provenance graph controller... dynamically fed back as control state variables"** — What specific feedback mechanism? Is it the weighted quantile formula? The graph update rule? A separate feedback loop? The specification provides no algorithmic description of the "feedback" mechanism distinct from standard quantile computation.

- **"Meta-cognitive vector hull"** — Not defined in the claims. The specification defines M_t as a linear weighted sum, but the claim language suggests a complex geometric construct. This discrepancy invites § 112(b) rejection.

- **"Provenance path distance d_prov"** — The claims use the notation `d_prov(i, t)` as if it has a precise meaning, but the specification provides multiple inconsistent definitions: (1) BFS shortest path hops, (2) temporal delta + hops, (3) timestamp difference + depth. The actual implementation (`provenance.py:109`) ignores the graph structure entirely and computes `d_prov = timestamp_diff + depth * 0.5`. The specification's grand claims about "graph path distance" are not supported by the implementation.

### B) Claims are not enabled (§ 112(a))

The specification does not enable a skilled artisan to make and use the claimed invention across its full scope. Claim 1 covers "real-time signal calibration in non-stationary streaming decision systems" in any domain — financial, medical, industrial, autonomous vehicles. Yet the specification only provides a financial trading example. Theorem 1's proof sketch is mathematically incomplete and does not constitute an enabling disclosure.

---

## SUMMARY OF REJECTIONS

| Claim | § 101 | § 102 | § 103 | § 112 |
|:---|:---:|:---:|:---:|:---:|
| 1 | Abstract idea | Anticipated by CN121682744A, UniCR, US11069161B2, P1GPT | Obvious over AU2025905709A0 + CN121682744A | Indefinite & not enabled |
| 2 | Abstract idea | Anticipated by SHMIF, US20250077778A1 | Obvious over SHMIF + Tibshirani (2019) | — |
| 3 | — | Anticipated by UniCR, US20250077778A1 | Obvious (weighted conformal prediction is standard) | — |
| 4 | — | Anticipated by US20140006334A1, TMC | Obvious | — |
| 5 | — | Anticipated by P1GPT, SHMIF | Obvious | — |

---

## KILLER OBSERVATION: The implementation does not match the claims

The most damaging fact is that the actual source code contradicts the patent's core novelty narrative:

1. **The provenance graph is not used.** `pcrc.py:87` calls `get_provenance_decay_weight` which in `provenance.py:109` computes `d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5`. This is **pure temporal decay + depth** — the entire graph structure (edges, paths, causal dependencies) is **never traversed**. The BFS path distance in `provenance.py:58-97` is never called from P-CRC. The invention is functionally identical to **exponential weighted moving average (EWMA)** of non-conformity scores.

2. **Theorem 1 is trivial.** It states: if you exponentially decay old observations and errors are bounded, then old errors have exponentially small influence on the quantile. This is a mathematical tautology, not a theorem. The bound O(M·e^{-δ}) follows directly from e^{-d} < 1 for d > 0.

3. **The "regime entropy" is a hardcoded lookup table.** `conflict_resolver.py:54-58` maps 3 regime values to 3 fixed entropy values. This is a design parameter, not a learned or adaptive quantity.

4. **The "Meta-Cognitive Vector Hull" is a fixed-weight linear sum.** `guardian.py:97`: `m_t = 0.4 * s_feed + 0.4 * s_drift + 0.2 * s_regime`. Despite the grand language of "vector hull" and "self-awareness," this is a simple weighted average with hand-picked coefficients.

---

## VERDICT

The invention fails to survive on all four grounds of patentability (§§ 101, 102, 103, 112). The mathematical core is an abstract idea, every claim element is anticipated by multiple prior art references, the combination is obvious to any skilled artisan, and the claims are indefinite and not enabled. **The greatest vulnerability** is the chasm between the novel framing (provenance graph feedback controller) and the actual implementation (standard conformal prediction with EWMA weighting) — a gap that would be fatal in prosecution.

**All claims stand rejected.**
