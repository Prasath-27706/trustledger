# Mechanism Wiring Audit — "Documented but Not Wired" Findings

Date: 2026-12-01
Method: three independent code-trace passes (entry-point tracing, docs-vs-code
verification, output-discarded tracing). Every finding carries `file:line` evidence
captured at audit time; line numbers drift as code changes, so re-grep if stale.

Grading:
- **MUST-FIX** — safety or correctness impact on live/backtest decisions.
- **FIXED (2026-12-01)** — resolved in this session (see journal entry same date).
- **FLAGGED** — real gap, deliberately not touched this round (user decision).

---

## A. Fixed in this session

| # | Finding | Evidence | Fix |
|---|---------|----------|-----|
| A1 | Legacy `TrustLedgerPipeline` called nonexistent `guardian.evaluate()` → `AttributeError` swallowed → `m_t ≡ 0.0`; hand-rolled gate condition inverted (`m_t > 0.6` blocked the safest bars) and used `u > 0.7` instead of deployed `0.50` | `research_suite/backtest_engine.py:424,431` (pre-fix); `layer2_validation/guardian.py` has no `evaluate` | Now calls `inspect_decision()`; gate = `decision.approved`; failures fail closed (`guardian_error`); relative conformal radius `q/price` |
| A2 | P-CRC never fed in that pipeline — `record_execution()` absent from file, `update_nonconformity()` output unread → conformal band constant `close ± 1.0`, ESS always 0 | `research_suite/backtest_engine.py` (pre-fix); `pcrc.py:96-97` returns `(1.0, 0.0)` on empty history | Settle-then-calibrate per bar at bar-epoch timestamps (mirrors `engine/mechanism_pipeline.py:308-337`) |
| A3 | Provenance decay in legacy pipeline used wall-clock `time.time()` inside a bar-replay loop | `research_suite/backtest_engine.py:408` (pre-fix) | `_bar_epoch()` from bar timestamp |
| A4 | Dynamic sizing ladder (0.5x/1.0x/1.5x) existed only in research code; production engines used constant lots — mechanism outputs computed but never applied to size | `gold_snap_benchmark.py:335-355` (reference); `algo_backtest_runner.py:161-163`, `replay_engine.py` (constant) | Ladder wired into both `TrustLedgerPipeline.size_scale` and `MechanismChain` snapshot; applied in `replay_engine.place_order/place_pending_order`, `AlgoBacktestEngine._open_trade`, `ManualBacktestEngine.place_order` |
| A5 | `POST /api/v1/gate/order` fabricated an `approved: True` "healthy" snapshot when none existed, defeating the documented fail-closed `NO_MECHANISM_SNAPSHOT` (CHANGELOG v0.8.2; journal itself named this bypass) | `api/main.py:1127-1144` (pre-fix); `api/gate_guard.py:250-253` | Block deleted; endpoint falls through to fail-closed refusal |
| A6 | `POST /api/v1/order` appended positions with zero gate/guardian involvement and returned unconditional success | `api/main.py:844-870` (pre-fix) | Routed through `_GATE.order(...)`; refuses `NO_MECHANISM_SNAPSHOT` when nothing was pushed; success response shape preserved |

## B. MUST-FIX — fixed in round 2 (2026-12-01, same session)

| # | Finding | Evidence | Fix |
|---|---------|----------|-----|
| B1 | **`vol_expansion_detected` dropped at the API boundary.** Frontend sends it (`frontend/app.js:3875`) but `GateSnapshotReq` had no such field and `gate_guard.order()` never forwarded it — the guardian hard rule `LOW_VOLATILITY_EXPANSION` was unreachable server-side. Journal §15 claimed backend forwarding that did not exist (a documented-never-wired gap). | `api/main.py:895-912` (pre-fix), `api/gate_guard.py:281-288` (pre-fix), `docs/DEVELOPMENT_AND_EXECUTION_JOURNAL.md:583` | Field added to `GateSnapshotReq`; forwarded as `vol_expansion_detected=snap.get(...)` to `inspect_and_dispatch` (which already accepted it). Semantics: `False` → refuse, absent/`None` → rule inactive (client-attested flag; the frontend already enforces the same rule client-side). Chain-pushed snapshots deliberately do NOT carry the flag — otherwise the gate would disagree with the chain's approval (the B2 failure mode). |
| B2 | **Threshold split: chain approves at `u ≤ 0.60`, dispatch re-refused at `u > 0.50`.** Snapshots approved with nominal u ∈ 0.52–0.56 were re-refused at dispatch — exactly the band `PROJECT_MEMORY.md:187` says 0.60 was introduced to protect. | `engine/mechanism_pipeline.py:107` vs `api/gate_guard.py:71` (pre-fix), `layer0_execution/execution_gate.py:25` (pre-fix) | All dispatch gates unified at **0.60** (the snapshot authority's value): `gate_guard.py`, `ExecutionGate.__init__` default (covers cTrader providers, socket interceptor), `realtime_pipeline.py`, and the legacy `TrustLedgerPipeline`. `guardian.py` default stays 0.50 for explicitly-configured callers (backtest registry, benchmarks, tests). Test: `test_dispatch_guardian_matches_chain_threshold`, `test_nominal_band_snapshot_not_re_refused_on_threshold`. |
| B3 | **Pending orders fill after a refusal.** `_check_pending` resolved triggered limit/stop orders with no gate check; the gate only blocked new placements. | `engine/replay_engine.py:823` (pre-fix) | Triggered pendings are now gate-checked against **this bar's fresh verdict** (passed from `step_forward` — the state copy lags one step and was the reason a naive `state.gate_approved` read still filled). Refused pendings are removed and registered as counterfactual shadows (`register_blocked_order`), matching market-order enforcement. Deferred (`next_open`) fills are decided at trigger time, same as market orders. Exits (TP/SL) remain unblocked by design. |
| B4 | **Conformal radius scale mismatch: raw price-unit `quantile_q` against `max_conformal_radius = 0.02` (~2% relative bound).** On XAUUSD a real dollar radius exceeds 0.02 → permanent `CONFORMAL_RADIUS_EXCEEDED`. | `engine/mechanism_pipeline.py:376`, `layer0_execution/realtime_pipeline.py:238,252`, `api/live_mechanisms.py:300` (all pre-fix) | All four sites now pass `quantile_q / price` (relative): the chain's `inspect_decision`, both realtime-pipeline calls, and the live snapshot push (`conformal_radius` field). Test: `test_gold_priced_bars_do_not_trip_radius_refusal` (gold-priced bars, asserts no radius refusal and `s_drift > 0.5`). |

## B2/B3. FIXED — Round 3 (2026-12-01, Part 4): discarded head off every execution path

| # | Finding | Fix |
|---|---------|-----|
| R3-1 | **The archived 3-class head (the report's negative result) was THE model on every enforcement path** — `mechanism_pipeline.py`, `replay_engine.py` fallback, `realtime_pipeline.py`, `research_suite/backtest_engine.py` all `DirichletEvidentialNN(num_classes=3)` → `models/_archive_3class/`. Measured: u 0.56–0.59 (99.8–100% > 0.50), regime labels 95–100% `high_volatility` → approval 5.8%/1.2% (EURUSD, score collapse) and accidental 79.6% (XAUUSD, price scale). The deployed binary heads were wired to nothing. | New `layer3_regime/binary_edl.py` adapter; all four paths resolve `BinaryExpansionHead(symbol, timeframe)` with training-time features; **regime = plain rules** (chain `_rule_classify` / `RegimeClassifier.classify`); snapshots carry `edl_mode` (`binary`/`none`); headless assets run sensor-only. `/api/v1/edl` (self-labeled legacy demo) and the training verifier are the only remaining archived-head users. |
| R3-2 | **Absolute PCRC floor `0.01` was a cross-asset radius bias**: ~46% of the guardian's 0.02 radius budget on EURUSD, ~0% on gold. | Floor is now relative (`1e-4 × |prediction|`) in `calibrate_prediction()`; `compute_provenance_quantile` keeps only a 1e-6 zero-width guard. Gold 15-year headline re-verified **exact-match**; small-scale synthetic numbers shifted (see D10). |
| R3-3 | **Expansion refusal existed everywhere except where decisions are made** (frontend-only + demo paths; chain never passed the flag). | Chain/legacy/realtime now compute `vol_expansion_detected` from the head and enforce `LOW_VOLATILITY_EXPANSION`; the chain-pushed gate snapshot carries the same chain-computed flag (no gate/chain disagreement possible). |
| R3-4 | **No cross-asset approval test existed** — nothing would have caught the 1.2%–79.6% spread. | New `tests/test_cross_asset_approval_rates.py`: per-asset calibrated bands, `edl_mode=="binary"`, mean-u band [0.15, 0.52) that structurally excludes the archived head, guardian-vocabulary + anti-collapse assertions, sensor-only contract, head-loaded determinism/tail-rebuild. |
| R3-5 | **R-EECR source-1 trap (found during implementation):** the discarded model's directional mass has no honest replacement; a rule-derived one-hot duplicated source 2 and kept conflict refusals at 32–50%. | Source 1 = expansion-weighted directional prior (trend direction diluted into THETA by P(expansion); vacuous theta off-trend). Documented so it is not "simplified" back. |

**New approval baselines** (3,000-bar tails): chain EURUSD 1H 16.8%, 4H 10.9%, XAUUSD 5.6%
(expansion-rate ceiling), no-head 67.7%, legacy EURUSD 18.8% — refusals exclusively from the
documented vocabulary. Old-wiring 1Y windows for contrast: EURUSD 0 trades (8,627 score-low
refusals), XAUUSD alive only by price-scale accident.

## C. FLAGGED — functional but off the decision path

| # | Finding | Evidence |
|---|---------|----------|
| C1 | **CCDRR ledger inert.** `propose_and_commit()` is called only from a test; engine is instantiated and read live, so `/api/v1/ledger` always returns `[]` and `/ws/live` always reports `ledger_entries: 0` — only writer is test-only. | `layer6_reconciliation/ccdrr.py:152`; caller `tests/test_integration_closed_loop.py:181`; readers `api/main.py:418,3551` |
| C2 | **Trust scores never update.** `GET /api/v1/trust-scores` serves `CalibrationEngine` state, but `record_outcome` is reachable only via `journal.feed_calibration_engine`, which has zero callers → constant Beta(1,1) ≈ 0.293. | `layer4_calibration/engine.py:57`; `layer7_journal/journal.py:56,66` |
| C3 | **Dead/test-only calibration surface:** `CalibrationEngine.brier_score` never called anywhere; `fractional_kelly_size` only in a test. | `layer4_calibration/engine.py:71,83` |
| C4 | **EDL weights doc mismatch** — *[RESOLVED 2026-12-01 Part 4]*: the deployed `MechanismChain` previously loaded `models/_archive_3class/edl_weights.npz` (contradicting `PROJECT_MEMORY.md:184`). | `layer3_regime/evidential_edl.py:23-25`; `engine/mechanism_pipeline.py:103` (pre-fix) | Now resolved: no execution path loads the archived head (see R3-1); binary heads wired per symbol/timeframe. |
| C5 | **"P-CRC dynamic sizing" label is misleading.** Registry mode `conformal risk control (p-crc dynamic sizing)` sizes only off EDL u; no `ProvenanceConformalController` import exists in the file. | `backtest/strategy_registry.py:1334,753-755` |
| C6 | **Misc computed-then-discarded:** `AccountAgent.validate_claim` test-only; `Portfolio.can_trade()` never called; `MT5ExecutionGateway` assigned unused in the realtime-order handler; `realtime_pipeline.py:249-255` recomputes `m_t` post-dispatch for the record (not the gate's value). | `layer5_accounts/account_agent.py:57`; `engine/algo_backtest_runner.py:117`; `api/main.py:965`; `layer0_execution/realtime_pipeline.py:249-255` |
| C7 | **`regime_entropy` never reaches the guardian on the order path.** `ExecutionGate.inspect_and_dispatch` has no entropy parameter → guardian always uses default `0.2` there, while the chain passes the fused entropy. | `layer0_execution/execution_gate.py:43-50`; `guardian.py:93` |
| C8 | **`TCPSocketInterceptor` / eBPF gate are demo-only.** Real orders go through `ExecutionGate.inspect_and_dispatch`; the socket interceptor runs only against a fake packet in `/api/v1/socket-gate/inspect`. | `api/main.py:804-826`; order paths `api/gate_guard.py:281`, `realtime_pipeline.py:234` |

## D. FLAGGED — documentation claims that do not match the code

| # | Claim | Reality |
|---|-------|---------|
| D1 | `PROJECT_MEMORY.md:612-615`: "canonical refusal: feed latency above 100 ms (`guardian.py + ebpf_gate.py + execution_gate.py`)" | Guardian stale threshold is **2000 ms** (`guardian.py:54`); 100 ms exists only in `ebpf_gate.py` and the backtest registry — not on the armed order path |
| D2 | `PROJECT_MEMORY.md:193`: "`ebpf_gate.py` is the actual enforcement path ... blocks the outbound order before the socket write" | Reachable only via the demo endpoint + tests; live orders never touch it |
| D3 | Journal #35: "eBPF In-Kernel ... drops packets at kernel line-rate / XDP-TC hook" | `layer0_execution/ebpf/order_filter.bpf.c` contains a policy helper only — no `SEC("xdp")` entrypoint, no BPF map, no loader/attach anywhere; `PROJECT_MEMORY.md:194-195` itself forbids the "deployed breaker" wording |
| D4 | `PROJECT_MEMORY.md:77`: "top-5 OBI ... for Meta-Cognitive Guardian liquidity risk telemetry" | OBI computed in layer-1 providers only; `inspect_decision` has no OBI/depth parameter and nothing passes one |
| D5 | `PROJECT_MEMORY.md:187`: single global `max_epistemic_uncertainty=0.60` | Chain uses 0.60, gate uses 0.50 (see B2); memory also says canonical 0.50 at `:613` — internally inconsistent |
| D6 | `IMPLEMENTATION_PLAN_PHASE_8.md`: "Status: Planned (implementation not started)" + promised `docs/PHASE_8_VERIFICATION.md` | Phase 8 A/B/C shipped as v0.8.1–v0.8.3 (`CHANGELOG.md:31-80`); verification doc never written |
| D7 | `docs/AGENTS_CONTEXT.md:72-80` critical findings: "P-CRC does not use the provenance graph / BFS dead code", "EWMA baseline missing" | Both fixed: `pcrc.py:100-116` anchors BFS; EWMA baseline exists (`benchmarks/empirical_benchmark_suite.py:78-121`) |
| D8 | `PATENTABILITY_AUDIT.md` §5 "gaps": `inspect_decision` never called in production, `execution_gate.py` "(proposed)", closed-loop test "(proposed)", API endpoints "hardcoded empty" | All outdated: production call sites exist, `execution_gate.py` + `tests/test_integration_closed_loop.py` exist, `api/main.py` is ~4,300 lines |
| D10 | Report §3.9-6 branching numbers and its "quantile floored at 0.01 / 0.020-wide pinned interval" caveat, plus the §3.9-6-related empirical suite values (P-CRC shift coverage 96.5%, branch width 0.140) | **Stale since 2026-12-01 Part 4:** the absolute floor was replaced by a relative one (R3-2). Re-run values: P-CRC shift coverage **80.0%**, width **0.01046**, branch isolated width **0.00140**, tick width **0.00107**; standard/EWMA baselines and 50%/0% pollution unchanged. The narrower honest intervals expose known weighted-quantile undercoverage. Report not edited (flagged for the owner). |

## E. Verified good (checked, matches docs)

- Per-bar settle of previous prediction → `record_execution` at bar epochs: `engine/mechanism_pipeline.py` evaluate path; replay/live both call `chain.evaluate` per bar.
- Guardian inspects before CCDRR commit: `ccdrr.py:173-202` (the audit doc's contrary §5.1 is the stale one).
- Gate knob numbers (300 s disarm delay, 4 h auto-rearm, 5-attempt rate limit, fail-closed w/o PIN, JSONL audit) match `gate_guard.py`.
- Scenario → refusal mapping (`feed_stale`, `evidence_conflict`, `spread_mult`, `latency_ms`) matches code and tests.
- M_t hull constants 0.4/0.4/0.2 and thresholds `0.65 / 0.02 / 0.50` match `guardian.py`.
- Engine gate enforcement is real: refused orders become counterfactual shadows at `replay_engine.py` place_order (`GATE_BLOCKED`), pending placement blocked too.
- Refusals are surfaced end-to-end: API responses, websocket payloads, frontend panels render `REFUSED · reason (m_t=…)`.
- Legacy backtest gate enforcement sites: `research_suite/backtest_engine.py` algo loop (strategy hook skipped) and manual `place_order` (rejected response).

## F. Environment notes

- The folder is **not a git repository** (`fatal: not a git repository`) — no diff trail exists behind journal logging; consider `git init` to restore one.
- Three divergent code copies exist (`trustledger_repo_skeleton` live; two stale
  `TrustLedger_Project_Package` trees plus a duplicate `(2)`) — shipped zips contain
  pre-Nov-28 L2/frontend code. Skeleton-only is the confirmed policy. Divergence detail
  (found 2026-12-01): the **package is ahead of the skeleton in research_suite** —
  `gold_snap_benchmark.py` there has the `ladder`/`conf_shrink`/`conf_lever` control
  modes and `benchmarks/empirical_benchmark_suite.py` the three-estimator branching
  control (397 vs 341 lines), both needed to reproduce report §3.9 controls and §3.9-6;
  the skeleton cannot reproduce them as-is. Sync direction needs a decision.
- A second stale memory copy exists at `trustledger_repo_skeleton/trustledger/ai_context/PROJECT_MEMORY.md`
  (489 lines, last modified Nov 6) while the canonical master is the workspace-root
  `ai_context/PROJECT_MEMORY.md` (749+ lines, updated Dec 1). Do not edit the inner copy;
  consider deleting or replacing it with a pointer to avoid split-brain context.
- `trustledger-api` / `trustledger-frontend` / `trustledger-bridge` services inactive and
  disabled at user level; only `trustledger-idle-watcher` runs; no listeners on
  8000/8001/8080. Flagged in case live recording was expected.
