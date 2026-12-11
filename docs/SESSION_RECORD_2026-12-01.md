# Complete Session Record — 2026-12-01

Everything done in this session, in order: what was wrong, what was fixed, how, and why.
The formal per-round entries live in `DEVELOPMENT_AND_EXECUTION_JOURNAL.md` (Parts 1–4); this
file is the consolidated view. Supporting detail: `MECHANISM_WIRING_AUDIT.md` (graded findings)
and `../../ai_context/PROJECT_MEMORY.md` (canonical mechanism states).

---

## Session arc in one paragraph

Four rounds: **(1)** verify and repair the legacy backtest pipeline, wire the dynamic sizing
ladder, close two live fail-open gates; **(2)** close the four audit MUST-FIX items
(vol-expansion forwarding, threshold split, pending-order fills, radius scale); **(3)** re-run
every shipped test/benchmark and cross-check every quantitative claim in
`TrustLedger_Project_Report.docx` against fresh runs; **(4)** after the project-level
assessment revealed the discarded 3-class head was still the model on every execution path,
rewire the deployed binary expansion head everywhere, replace regime with rules, enforce the
expansion refusal, fix the cross-asset radius bias, and establish measured per-asset approval
baselines as permanent tests.

---

## Round 1 — Legacy pipeline repair + dynamic sizing + fail-open closures

### Fixed
1. **Guardian call that never existed** (`research_suite/backtest_engine.py`,
   `TrustLedgerPipeline.process_bar`): code called `guardian.evaluate(...)` — no such method.
   The `AttributeError` was swallowed by a bare `except`, so `m_t` was permanently `0.0`.
   Independently, `GuardianDecision` has no `.m_t` (it is `composite_score` +
   `metrics["m_t"]`), so even a "fixed" call would still have read 0.
   **How:** replaced with the deployed call shape — `inspect_decision(strategy_id, feed_health,
   conformal_radius, regime, epistemic_uncertainty, vol_expansion_detected)`, reading
   `decision.metrics["m_t"]`, `decision.approved`, `decision.refusal_reason`.
2. **Inverted gate rule**: `if epistemic_u > 0.7 or m_t > 0.6 → block` was backwards — the
   guardian refuses when `m_t < 0.65` (high = safe), so the old rule blocked the *safest*
   bars, and used `0.7` instead of the deployed uncertainty threshold.
   **Why the fix matters:** it reduced the whole TrustLedger gate to a `u > 0.7` veto with no
   feed/calibration/composite logic. **How:** deleted the hand-rolled rule entirely; the gate
   now *delegates* to `decision.approved` — the guardian's own hard rules (stale feed,
   radius, uncertainty, composite floor) decide, exactly as deployed.
3. **P-CRC never fed** — `record_execution()` appeared nowhere in the file;
   `update_nonconformity()` appended to a list nothing read. Empty history →
   `compute_provenance_quantile` returned its fallback `(1.0, 0.0)` → conformal band was a
   constant `close ± 1.0` (±$1,000 on gold), ESS always 0.
   **How:** settle-then-calibrate per bar (mirror of `engine/mechanism_pipeline.py`):
   each bar settles the previous bar's forecast via
   `record_execution(prediction=prev_close, actual_outcome=this_close, timestamp=bar_epoch)`,
   calibration gated on 10+ settled records.
4. **Wall-clock timebase**: `time.time()` inside a bar-replay loop made provenance decay
   compare 2024 bars against the current clock. **How:** `_bar_epoch()` helper (bar timestamp
   → epoch), same semantics as the deployed chain.
5. **Conformal radius scale**: P-CRC's score is in *price units*; `max_conformal_radius=0.02`
   is a ~2% *relative* bound. Passing raw q would permanently refuse on XAUUSD (found during
   verification, not in the original report). **How:** legacy pipeline passes `q / price`.
6. **Dynamic sizing ladder never applied to production** — the 0.5x/1.0x/1.5x ladder existed
   only in `gold_snap_benchmark.py`; all engines used constant lots.
   **How:** `size_scale = min(u_scale, conf_scale)` computed in both chains
   (legacy `PipelineSnapshot.size_scale`, production snapshot `size_scale`), applied at
   `replay_engine.place_order/place_pending_order` (single injection point for `/backtest/algo`
   + replay), `AlgoBacktestEngine._open_trade`, `ManualBacktestEngine.place_order`
   (response now returns the applied scale). Floor: `max(0.01, round(vol, 2))`.
   Pipeline-off paths untouched.
7. **Two live fail-open bypasses** (`api/main.py`):
   - `/api/v1/gate/order` fabricated an `approved: True` "healthy" snapshot when none was
     pushed — defeating the documented fail-closed `NO_MECHANISM_SNAPSHOT` (CHANGELOG v0.8.2,
     and this journal's own earlier root-cause entry). **Deleted the block.**
   - `/api/v1/order` appended positions with zero gate involvement. **Routed through
     `_GATE.order(...)`** (same snapshot requirement + armed re-inspection); success response
     shape preserved.
8. Trade-entry metadata: `AlgoBacktestEngine` trades now record
   `regime_at_entry / uncertainty_at_entry / m_t_at_entry` (previously left at defaults).

### Verification (round 1)
19 new tests (`test_backtest_pipeline_gate.py`, `test_dynamic_sizing.py`), updated endpoint
tests, full per-file sweep green, sanity run on synthetic gold: real `m_t` (0.93→0.68),
real $3.65 band (was ±$1,000), ladder `1.0 → 0.98 → 0.5`.

---

## Round 2 — Audit MUST-FIX B1–B4

### Fixed
1. **B1 `vol_expansion_detected` dropped at the API boundary** — the journal §15 *claimed*
   `gate_guard` forwarded it; neither `GateSnapshotReq` nor `gate_guard.order()` contained it
   (classic documented-but-never-wired). The guardian hard rule `LOW_VOLATILITY_EXPANSION`
   was enforced only client-side.
   **How:** field added to `GateSnapshotReq`; forwarded to `inspect_and_dispatch` (which
   already accepted it). Semantics: `False` → refuse, absent/`None` → rule inactive
   (client-attested). Chain-pushed snapshots deliberately omitted the flag at this stage to
   avoid a chain-vs-gate disagreement.
2. **B2 threshold split** — chain approves at `u ≤ 0.60`, dispatch re-inspected at `0.50` →
   snapshots approved by the chain were re-refused at dispatch for nominal u ∈ 0.52–0.56.
   **How:** unified **all dispatch gates at 0.60** (the snapshot authority's value):
   `gate_guard.py`, `ExecutionGate.__init__` default (covers cTrader providers + socket
   interceptor), `realtime_pipeline.py`, and the legacy pipeline.
   `guardian.py`'s default stays 0.50 for explicitly-configured callers.
   **Note:** this made the report's six "u > 0.50" gate statements diverge from dispatch —
   flagged as decision F7, not silently edited (user owns the docx).
3. **B3 pending orders filled after a refusal** — `_check_pending` had no gate check; worse,
   `step_forward` commits `state.gate_approved` *after* `_check_pending`, so a naive
   `state.gate_approved` read would use the previous bar's verdict (a regression test proved
   the fill still happened). **How:** `step_forward` passes its fresh local verdict into
   `_check_pending`; refused pendings are removed and registered as counterfactual shadows
   (`register_blocked_order`); TP/SL exits stay unblocked by design.
4. **B4 raw price-unit radius at four sites** — chain's `inspect_decision`, both
   `realtime_pipeline` calls, and `api/live_mechanisms.py`'s pushed `conformal_radius` all
   passed raw q against the 0.02 relative bound. **How:** all four now pass `q / price`.
   (A fifth raw-q site was found during this round.)

### Verification (round 2)
39 targeted tests pass; full sweep **77/77 files green**; journal Part 2 written with an
explicit correction that round 1's "no dispatch threshold changes" line no longer held.

---

## Round 3 — Full re-runs + docx claim-by-claim cross-check

Nothing was changed in code; everything was *re-run and compared*:

### Exact matches (fresh run == docx)
- **§3.5 15-year table**: 1,895 / 60.53% / 1.62 / $40,066.41 / $1,664.73 (5.43%) / 3.43 /
  24.07; deployed 1.87 / $33,418.09 / $726.83 (3.16%) / 4.11 / 45.98.
- **§3.6** all four era rows; **§3.7** Monte Carlo (43.1%/44.6%/47.0%, 6.8%→0.0%),
  **§3.8** sensor faults 7/7 + 5.2% floor.
- **§3.9 control runs** (from the *package* harness, which has the `ladder`/`conf_shrink`/
  `conf_lever` modes): all four rows exact, including lever-up **$2,213.80** (which proved the
  memory's `$2,292` figure stale — corrected in 3 places).
- **Attribution counts** re-derived by instrumenting the run: u ∈ [0.1649, 0.4355],
  u>0.38 = **1,388**, brake-alone = **79**, below base size = **1,467 (77.4%)**,
  1.5x cap = **41.0%**, binding = **109 (5.8%)** — all exact.
- **§3.3 model heads** (incl. recall + default-0.50-cut numbers from meta keys),
  **§3.9-6 branching** (3.24@100%, 0.203@94.0%, 0.140@71.3%), **§3.4 Logistic Regression
  rows** re-derived exactly on the shipped split, latency ≈3.8µs mean (3.7 measured).

### Flagged (graded, not blockers)
F1 §3.4 RF row unverifiable (no shipped protocol; 16-combo grid didn't reproduce);
F2 §3.1 3-class 1H/4H rows + fold ranges absent from artifacts; F3 package ahead of skeleton
(control modes + 3-estimator branching only in the package); F4 attribution instrumentation
removed (re-created); F5 stale "8 passed" count (now 12); F6 host-hedged latency max;
**F7 report says u>0.50 vs dispatch 0.60 — needs owner decision**; F8 benchmark attempts
(graceful) Dukascopy network calls; F9 archive root meta `input_dim:5`.

---

## Project-level assessment (the turning point)

User asked, without report framing: *does the volatility-expansion model actually give a
usable output, and is this going in the intended direction?* Investigation found:

1. **Every execution path loaded the discarded 3-class head.** `mechanism_pipeline`,
   `replay_engine` fallback, `realtime_pipeline`, and the legacy pipeline all constructed
   `DirichletEvidentialNN(num_classes=3)` → default `models/_archive_3class/` — the report's
   own negative result. Measured on 1-year windows: u = 0.56–0.59 with **99.8–100% of bars
   above 0.50**, regime labels **95–100% `high_volatility`** (label collapse live in
   production) → guardian regime score ~0.27 → composite ~0.64 < 0.65 → approval **5.8%
   (EURUSD 1H), 1.2% (EURUSD 4H)** from score collapse, and **79.6% (XAUUSD)** from price
   scale alone (the absolute radius floor is negligible on gold, ~46% of the budget on FX) —
   accidental, not safe.
2. **The deployed binary heads were wired to nothing** despite healthy measurements
   (u = 0.40/0.22/0.39, zero threshold breaches).
3. **Model-quality reality (honest):** prediction is real at 1H (AUC 0.8179) but barely beats
   LR/RF; XAUUSD head weak (AUC 0.5673, recall 15.75%); **u-error AUC 0.562 (1H) / 0.506
   (4H)** — barely above chance; ECE 0.21–0.30 (worst-calibrated model in its own comparison);
   the sizing ablation's Sharpe lift (3.43→4.11) proves u still carries real signal where
   used. P-CRC (the namesake) binds on 5.8% with zero standalone risk reduction (report's own
   ablation).
4. **Verdict delivered:** the enforcement skeleton deserves the name "safety mechanism"; the
   predictive core was wired wrong, and even corrected it is a weak signal that had never been
   measured where it is used.

---

## Round 4 — Binary head rewired everywhere (approved plan)

### Locked decisions (user)
1. **Regime source = plain rules** — the discarded model leaves every execution path; the
   model keeps only the jobs it earns: **u (ladder + veto)** and **P(expansion) (guardian
   refusal + 1.5x rung + fusion prior)**. (User's academic framing: measured failure →
   discarded → deterministic rules.)
2. **Expansion refusal enforced in the chain** (`False → LOW_VOLATILITY_EXPANSION`),
   matching the report's documented refusal conditions and the frontend's existing check.
   Approval ceiling = expansion-positive rate by design.
3. **No-head assets = sensor-only**: `edl_mode:"none"`, no u veto/expansion rule,
   feed+margin+rules active — never pretend a model exists.

### Implemented
1. **New `layer3_regime/binary_edl.py`** — `BinaryExpansionHead` (loads
   `models/{1h,4h,xauusd_1h}`, validates K=2, official `u = 2/sum(softplus(z)+1)` formula
   cross-checked against `phase8_lib.edl_k2_predict_np`), cached `resolve(symbol, timeframe)`
   (strips `.m/.pro` suffixes; None = sensor-only), `features_4d()` wrapping the
   training-time `multi_tf_features.extract_features` (feature parity is non-negotiable).
2. **`engine/mechanism_pipeline.py`** — archived head removed; regime from the chain's own
   `_rule_classify`; binary u/expansion over the 60-bar window (a *pure function of the last
   ≤60 bars*, which preserves the tail-rebuild exact-equality property); guardian receives
   `vol_expansion_detected` (enforced refusal) + binary u (None-safe); snapshot gains
   `vol_expansion_prob`, `edl_mode`, rule one-hot `beliefs`; sizing uses the head's flag.
3. **R-EECR fusion source-1 trap (caught mid-implementation):** feeding the "edl" mass slot a
   rule-derived one-hot duplicated source 2 and double-counted directional conviction
   (conflict refusals stuck at 32–50%). **Fix:** expansion-weighted directional prior — trend
   direction diluted into THETA by P(expansion); vacuous theta off-trend. A genuinely
   different third source that carries model output. Documented so nobody "simplifies" it back.
4. **`engine/replay_engine.py`** — new `timeframe` ctor param; fallback branch rewritten
   (binary head on tail-60 features, rule regime kept, None → calibration fallback).
5. **`engine/algo_backtest_runner.py`, `api/main.py`, `api/replay_session.py`** — timeframe
   threaded from API payloads (`/backtest/algo`, `/compare`, `/manual/start`, replay sessions)
   into head resolution (payloads already carried it).
6. **`research_suite/backtest_engine.py`** — legacy pipeline: lazy binary resolve by
   `timeframe`, regime from `RegimeClassifier.classify` on real extractor features, binary
   snapshot fields (`expansion_prob`, `vol_expansion`, `edl_mode`), guardian gets the vol flag,
   ladder uses the head's flag (ATR/beliefs heuristic deleted), engines expose `timeframe`.
7. **`layer0_execution/realtime_pipeline.py`** — binary head + rule regime; decision record
   carries `vol_expansion_prob`/`edl_mode`; gate call passes `vol_expansion_detected`.
   Default payload timeframe "1m" has no head → sensor-only (honest, documented).
8. **`layer4_calibration/pcrc.py`** — **absolute floor `0.01` → relative `1e-4 × |prediction|`**
   (the absolute floor ate ~46% of the guardian's radius budget on EURUSD, ~0% on gold —
   a cross-asset bias inside a calibration primitive). Zero-width guard (1e-6) kept in
   `compute_provenance_quantile`; the meaningful floor lives in `calibrate_prediction`.
9. **`api/live_mechanisms.py`** — push now carries the chain-computed `vol_expansion_detected`
   (chain applies the same rule → gate/chain disagreement impossible).
10. **New `tests/test_cross_asset_approval_rates.py`** — calibrated approval bands per asset;
    `edl_mode=="binary"`; mean-u band [0.15, 0.52) that structurally excludes the archived
    head (0.56–0.59); guardian-vocabulary + anti-collapse assertions (META ≤10% of refusals —
    the pathology guard); sensor-only contract; determinism and tail-rebuild with the head
    loaded; legacy parity; **head-mapping dataset-integrity test** (added after the harness
    bug below).

### Results — the before/after the whole session was about

3,000-bar tails, post-warmup, nominal feed:

| Config | Before (discarded head + 0.01 floor) | After (binary + rules + expansion rule) |
|---|---|---|
| Chain EURUSD 1H | score-collapse regime (u>0.50 on 99.8%, 95.1% HIGH_VOL) | **16.8%** (binary, u=0.40, expansion 19%; refusals = LOW_VOL + conflict, META 0) |
| Chain EURUSD 4H | 1.2% approval | **10.9%** (u=0.22) |
| Chain XAUUSD 1H | 79.6% (price-scale accident) | **5.6%** (expansion ceiling 13% + conflict; META 7) |
| Chain no-head | — | **67.7%** sensor-only, rule correctly inactive |
| Legacy EURUSD 1H | 5.8% (8,200 score-low refusals) | **18.8%** (META 0) |

1-year windows:
- **EURUSD legacy ON: 0 trades (8,627 score-collapse refusals) → 6 trades, zero score
  refusals, refusals = expansion rule only, volumes scaled [0.05, 0.08].** OFF arm
  byte-identical across runs (133 trades, −343.20) → OFF path proven untouched.
- Chain 1Y: EURUSD 1.3% (head fires "expansion" on only 2% of 2024–25 bars), XAUUSD 15.6%
  (expansion 27%).

### Verification (round 4)
- Full sweep: **78/78 test files exit 0, zero timeouts** (77 + new cross-asset file).
- **Gold 15-year headline: exact-match re-run after the floor change** (floor inactive on
  gold by design) → published numbers safe.
- Monte Carlo + sensor suite: exact-match.
- Empirical suite shifted where the old floor was binding (P-CRC shift-coverage 96.5%→80.0%,
  branch width 0.13986→0.00140): the old floor was inflating small-scale intervals and their
  apparent coverage; narrower honest intervals expose known undercoverage. §3.9-6 report
  numbers flagged stale (audit D10); report not edited.

### The false alarm (documented, not buried)
An apparent "XAUUSD chain vs legacy disagreement (15.6% vs 0.8%)" was reported as a finding
and then **disproved**: the rerun script's loader hardcoded `symbol="EURUSD.m"`, so the gold
run resolved the *EURUSD* head (its resolver behaved correctly given its input). Proof:
full-history vs 60-bar extraction give `corr(p)=1.0000`, mean |Δp|=0.0000, firing
27.2% vs 27.1% on identical bars — **no feature-context sensitivity exists**. Corrected
legacy XAU run (right symbol): **13.7% approval, binary, u=0.387**. The invalidated row is
marked in the journal; `test_head_mapping_dataset_integrity` now guards the mapping.

### Threshold revalidation table (decision input, no code changed)

Recent 15%-of-data slices, shipped labels, same heads:

| Head | Shipped thr → acc / firing | Recent-optimal (max-accuracy) thr → acc / firing | Reading |
|---|---|---|---|
| EURUSD 1H | 0.490 → 0.811 / 16.5% | 0.515 → 0.817 / 12.3% | Threshold fine; low 1Y firing = calm regime, not miscalibration |
| EURUSD 4H | 0.440 → 0.754 / 15.7% | 0.450 → 0.764 / 7.9% | Minor drift |
| XAUUSD 1H | 0.430 → 0.682 / 22.7% | 0.470 → 0.764 / 1.9% | Max-accuracy selection degenerates to always-say-no (24% positives, 76% baseline) — criterion itself is the question |

---

## Decisions the user locked (why things are the way they are)

1. Academic story: tried a learned approach (3-class regime), measured failure, **discarded
   it, replaced that component with plain rules**; the model stays only where its output
   measurably drives outcomes (u → sizing/veto, p → refusal/rung/prior).
2. Expansion refusal **enforced** chain-side (report's documented conditions).
3. No-head = **sensor-only**, visible via `edl_mode`.
4. Regime = **plain rules** (not retraining — retraining deferred as an evidence-driven
   later step, not a presumed solution).
5. Skeleton-only scope; package copies and report docx are flagged, never silently edited.
6. Round-3 scope: pipeline + fail-open bypasses fixed; everything else graded as flagged.

## Open items (deliberately not done — decisions, not defects)

- **F7**: report's six "u > 0.50" gate statements vs dispatch threshold 0.60 (owner decides).
- Thresholds: treat as chosen policy using the revalidation table; if touching them, use a
  balanced-accuracy/Youden criterion (plain accuracy is degenerate on XAUUSD).
- ~39% R_EECR (fusion "no directional consensus") share — designed behavior, sensitivity
  review optional.
- P-CRC contribution (5.8% binding, zero standalone reduction) — invest or reposition.
- Package↔skeleton sync direction; stale docs (§C–D of the audit); inert CCDRR/trust-scores;
  no git repo; services off.

## File inventory (everything touched this session)

**Code:** `layer3_regime/binary_edl.py` (new),
`engine/mechanism_pipeline.py`, `engine/replay_engine.py`, `engine/algo_backtest_runner.py`,
`research_suite/backtest_engine.py`, `layer0_execution/realtime_pipeline.py`,
`layer0_execution/execution_gate.py`, `layer4_calibration/pcrc.py`, `api/main.py`,
`api/gate_guard.py`, `api/live_mechanisms.py`, `api/replay_session.py`.

**Tests:** `tests/test_cross_asset_approval_rates.py` (new, 8),
`tests/test_backtest_pipeline_gate.py` (new, 10), `tests/test_dynamic_sizing.py` (new, 11),
`tests/test_terminal_endpoints.py` (rewritten), `tests/test_gate_guard.py` (+6).

**Docs:** `docs/MECHANISM_WIRING_AUDIT.md` (new), `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md`
(Parts 1–4), `../../ai_context/PROJECT_MEMORY.md` (canonical memory, corrected + extended).

## Verification ledger (final state)

- Full sweep: **78/78 test files exit 0**, zero timeouts.
- Gold Step 1 (15-year) and Step 2 (Monte Carlo + sensor): **exact published numbers**.
- All report headline tables re-verified exact in round 3; flagged gaps listed F1–F9.
- Host note: two app crashes from 8GB memory pressure during heavy parallel runs; all work
  resumed to completion, no results lost.
