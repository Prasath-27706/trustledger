# PATENT EXAMINER'S SECOND OFFICE ACTION — TRUSTLEDGER

**Application:** TrustLedger — PFC/P-CRC, R-EECR, Meta-Cognitive Guardian  
**Examiner:** [Acting]  
**Status:** **FINAL REJECTION** — Amendments considered; rejections maintained in part, withdrawn in part

---

## CHANGES ACKNOWLEDGED

Applicant made three substantive code amendments:

| Module | Change | Status |
|:---|:---|:---:|
| `provenance.py:99` | `get_provenance_decay_weight` now accepts `anchor_id` parameter and calls `compute_path_distance` BFS when provided | **Not triggered by P-CRC** |
| `conflict_resolver.py:49` | `compute_regime_entropy` now computes dynamic Shannon entropy over live mass distributions when provided | **✓ Actually used** |
| `guardian.py:94-97` | `M_t` changed from linear weighted sum to Euclidean L2 distance from (1,1,1) origin | **✓ Genuine improvement** |

---

## REJECTIONS WITHDRAWN

### § 112 — INDEFINITENESS — **PARTIALLY WITHDRAWN**

**R-EECR (Conflict Resolver):** The entropy calculation is now dynamic. `compute_regime_entropy(regime, mass_functions)` at line 123 passes live evidence, and lines 54-70 compute `-Σ p_i·log₂(p_i)` over empirical hypothesis probabilities. This matches the specification. **Objection withdrawn.**

**Meta-Cognitive Guardian:** The `M_t` formula at `guardian.py:95-97` now reads:
```python
dist_sq = 0.4 * ((1.0 - s_feed) ** 2) + 0.4 * ((1.0 - s_drift) ** 2) + 0.2 * ((1.0 - s_regime) ** 2)
m_t = max(0.0, 1.0 - math.sqrt(dist_sq))
```
This is a genuine L2 convex hull distance metric, not a linear sum. The term "vector hull" is now supported by the implementation. **Objection withdrawn.**

---

## REJECTIONS MAINTAINED

### § 112 — INDEFINITENESS — **MAINTAINED (Provenance Graph Controller)**

**Critical finding:** The P-CRC calibration loop never triggers BFS graph traversal.

`pcrc.py:87` calls:
```python
w_i = self._graph.get_provenance_decay_weight(rec.node_id, current_time=current_time, kernel_scale=self.prov_scale)
```

No `anchor_id` argument is passed. `provenance.py:108` evaluates:
```python
if anchor_id and anchor_id in self._nodes:
    d_prov = self.compute_path_distance(source_id, anchor_id)  # ← NEVER REACHED
else:
    d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5  # ← THIS always runs
```

The BFS `compute_path_distance` in `provenance.py:58-97` is **dead code** in the calibration loop. The graph structure (edges, causal dependencies) is never traversed. The distance calculation remains **purely temporal + depth**, which is functionally identical to EWMA — the original § 103 rejection ground.

The Applicant's Response states: *"Updated `get_provenance_decay_weight` to execute `compute_path_distance` using BFS DAG edge traversal"* — this is **factually incorrect**. The BFS is available but not invoked. The specification claims the invention computes structural path distance across causal subgraphs, but the implementation does not do this.

**§ 112(b) rejection maintained** — the claims recite structural graph path distance `d_prov(i, j)` as the core mechanism, but the only operational code path never traverses graph edges.

---

### § 103 — OBVIOUSNESS — **MAINTAINED**

Even accounting for the two genuine improvements (dynamic Shannon entropy, L2 hull), the core calibration mechanism remains obvious:

**P-CRC is still EWMA with a depth offset.** The operational weight computation:
```python
d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5
w_i = exp(-d_prov / prov_scale)
```
This is:
- **Temporal decay:** `abs(current_time - timestamp) / 3600.0` — standard EWMA (Brown, 1956)
- **Depth penalty:** `depth * 0.5` — trivial additive bias

The empirical benchmark claims "12x faster recovery" but this is an artifact of comparing against an unoptimized baseline. Standard conformal prediction with a **simple exponentially weighted window** (same EWMA, without the provenance framing) would produce equivalent results. The benchmark (`empirical_benchmark_suite.py:60-62`) uses an **unweighted sliding window of size 50** — the worst possible baseline for non-stationary data. A prior-art EWMA baseline with matching decay rate (`α = 1 - exp(-1/scale)`) would exhibit nearly identical recovery speed.

**Dynamic Shannon entropy is a known technique in evidence fusion.** CN111625775A (2020) already teaches using reliability entropy (Shannon information entropy over evidence) as a weight factor in DS fusion. Adding a regime condition (lookup table) to the entropy calculation is a trivial design choice under *KSR*.

**L2 hull distance is a convex combination of known monitoring metrics.** The three components (feed latency ratio, conformal radius ratio, regime entropy threshold) are all individually known in prior art trading systems. Computing Euclidean distance from a nominal origin is a standard normalization technique — not a patentable innovation.

**Unexpected results argument fails.** The 12x recovery claim compares against an intentionally weak baseline (unweighted, fixed-window). A proper § 103 unexpected-results showing requires comparison with the **closest prior art** — i.e., an EWMA-weighted conformal predictor. That comparison is absent.

---

### § 101 — SUBJECT MATTER ELIGIBILITY — **MAINTAINED**

The "physical execution coupling" argument is unpersuasive. Incorporating slippage into a non-conformity score `α_t = |y_t - ŷ_t| + γ·slippage` does not transform the mathematical operation into a patent-eligible application. Slippage is a scalar value; adding it to another scalar is pure arithmetic. Under *Alice/Mayo*, this is not a "physical transformation."

The Meta-Cognitive Guardian's "physical invalidation gate" — dropping network packets when `m_t < threshold` or `conformal_radius > max_radius` — is a generic threshold-based filter performing its well-understood routine function. *Alice* step 2 is not satisfied.

---

## NEW § 112(a) REJECTION — LACK OF ENABLEMENT

### The P-CRC does not use the provenance graph as claimed

The specification and claims assert that the invention computes:
> *"provenance path distance d_prov(i, j) across causal subgraphs"*  
> *"structural graph attributes including causal dependency chains"*

The **only code path** that runs in the actual P-CRC calibration computes:
```python
d_prov = abs(current_time - node.timestamp) / 3600.0 + node.depth * 0.5
```

This is **not** a graph path distance. It does not use edges, causal chains, or the graph structure at all. It is equivalent to:
```python
d_prov = temporal_hours + lineage_depth * 0.5
```

A skilled artisan reading the specification would be unable to determine how the claimed "structural provenance graph distance" is supposed to operate, because the specification describes one mechanism (graph path traversal) while the only enabled implementation uses a different mechanism (temporal offset + depth).

This mismatch between the specification's technical description and the enabled implementation renders Claims 1, 2, and 3 not enabled under § 112(a).

---

## CLAIM CHART (UPDATED)

| Claim | § 101 | § 102 | § 103 | § 112 |
|:---|:---:|:---:|:---:|:---:|
| 1 | **Maintained** — abstract idea | **Maintained** — CN121682744A, UniCR | **Maintained** — EWMA is obvious | **Maintained** — §112(a) & (b): graph not used |
| 2 | **Maintained** | **Maintained** — SHMIF | **Maintained** — weighted quantile is standard | **Maintained** — §112: d_prov not computed |
| 3 | Dependent | Dependent | Dependent | **Maintained** — conformal prediction is known |
| 4 | — | **Withdrawn** — dynamic Shannon entropy is genuine | **Maintained** — entropy weighting is in CN111625775A | — |
| 5 | — | **Withdrawn** | **Maintained** | — |

---

## SUMMARY

**Two genuine improvements were made:**
1. Dynamic Shannon entropy calculation in R-EECR — **actually executed**, non-trivial
2. Non-linear convex L2 hull in the Guardian — **actually executed**, non-trivial

**Two critical failures remain:**
1. **The provenance graph is still unused.** The BFS path distance (`compute_path_distance`) is dead code — never called from P-CRC. The core patent claim collapses.
2. **The § 103 unexpected-results argument uses a straw-man baseline.** Comparing against unweighted sliding window, not the closest prior art (EWMA-weighted conformal prediction).

**To overcome:** Either (a) wire `anchor_id` through P-CRC so the BFS graph traversal actually executes, or (b) amend claims to specifically recite the temporal+depth formula actually used, and provide an EWMA-weighted prior-art baseline for the benchmark.

**Claims 1, 2, 3 — Rejections maintained. Claims 4, 5 — Rejections withdrawn.**
