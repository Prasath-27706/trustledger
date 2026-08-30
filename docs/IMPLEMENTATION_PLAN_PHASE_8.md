# Phase 8 — Patent-Mechanism Integration: Live + Replay with Armed Safety Gate

**Status:** Planned (implementation not started)
**Target release:** v0.9.0

## Overview
Run the 3 validated mechanisms — **R-EECR** (evidential conflict resolver), **P-CRC** (provenance-conditioned calibration), **Meta-Cognitive Guardian** — through one shared `MechanismChain` in BOTH replay and live mode, with a unified UI monitor, on-demand scenario injection, and a tamper-resistant armed gate that resists emotional override.

**Hard constraint:** `layer2_validation/`, `layer3_regime/`, `layer4_calibration/` are examiner-validated and **NOT modified**. Only new orchestration is added around them. `layer0_execution/realtime_pipeline.py` is the reference implementation of the full chain and may be reused/imported, not rewritten.

## Verified current gaps (confirmed in code)
- **Replay** (`engine/replay_engine.py:285-299`): uses EDL + heuristic gate `_gate_from(u>0.7 or m<0.6)` and `_m_t_from_u`. R-EECR and P-CRC are never called in replay.
- **Live**: only a 15s poll of `/api/v1/regime`. Manual live orders go `frontend/app.js:1266 -> /api/v1/order` with no Guardian.
- The real full chain exists only in `layer0_execution/realtime_pipeline.py::step()/settle()` (auto-trading).

---

## Phase A — MechanismChain + Replay (foundation, ship first)

### A1. `engine/mechanism_pipeline.py` (NEW) — `MechanismChain`
One class, shared by replay and live. Per-bar `evaluate(bar, feed_health) -> dict`:

1. **EDL**: features via `RealDataFeatureExtractor` (layer3_regime.real_data_pipeline); predict via `DirichletEvidentialNN` (weights at `models/edl_weights.npz`) -> regime, epistemic `u`, belief alphas.
2. **R-EECR**: build 3 `BeliefMassFunction`s — (a) EDL beliefs, (b) rule-based classifier output, (c) momentum/tilt signal (spread-aware) -> `resolve_fusion(...)` -> conflict `K`, entropy `H`, discount `lambda`, fused masses, refusal mass.
3. **P-CRC**: forecast next-bar close (regime-modulated momentum); `calibrate_prediction(pred, current_time=bar.ts_epoch)`; **settle previous prediction** via `record_execution(node_id, prev_pred, bar.close, slippage=0, timestamp=bar.ts_epoch)` — provenance graph grows every bar.
4. **Guardian**: `inspect_decision(strategy_id, feed_health, conformal_radius, regime, regime_entropy=H, epistemic_uncertainty=u)` -> real `M_t`, `s_feed/s_drift/s_regime`, approved/refused + reason.
5. Snapshot dict: all values above + running coverage %, provenance node count, ESS.

Helpers:
- `rebuild(bars)` — deterministic ~300-bar warm-up using **exact bar timestamps** (never wall-clock).
- `ScenarioState` (`feed_stale, latency_ms, spread_mult, evidence_conflict`) + `apply_scenario()` / `reset_scenario()`.

**Design decisions:**
- **Timestamp anchoring:** every P-CRC settle/quantile key uses bar timestamps (epoch). Wall-clock only for UI display. This is what makes `rebuild(prefix) == sequential` and live settle correct.
- **Single producer:** when enabled, `MechanismChain.evaluate` is the **sole** producer of the replay `_last_snapshot` / `m_t` / `gate_approved` fields the UI and shadow ledger already consume — no parallel state path.

### A2. `engine/replay_engine.py` wiring
- `__init__`: create chain when `pipeline_enabled=True`.
- `reveal_bar()`: replace the heuristic block with `chain.evaluate(bar, feed_health_from(latency, spread))`; extend `_last_snapshot` with `conflict_k, entropy, discount, refusal_mass, conformal_radius, interval_lower, interval_upper, ess, s_feed, s_drift, s_regime, provenance_nodes, coverage`.
- `jump_to()` / seek path: `chain.rebuild(bars_window)`; clear stale settle state so seek leaves no residue.
- `register_blocked_order()`: keep the counterfactual shadow ledger; attach `refusal_reason`.
- `pipeline_enabled=False` -> naive baseline unchanged (`compare_pipeline` still works).

### A3. Scenario injection — `api/main.py`
`POST /api/v1/replay/scenario` — body `{session_id, feed_stale, latency_ms, spread_mult, evidence_conflict}`; `{reset: true}` clears.

Knob -> refusal-path mapping:
- `feed_stale` -> `STALE_MARKET_FEED`
- `latency_ms` -> `S_feed` penalty
- `spread_mult` -> feeds the momentum/tilt source -> Dempster `K` spike + refusal mass -> `META_COGNITIVE_SCORE_TOO_LOW` / R-EECR refusal

### A4. Tests — `tests/test_mechanism_pipeline.py`
- Determinism (same bars -> same snapshot)
- Conflict injection -> high `K` + refusal mass
- Feed degradation -> Guardian refuses with reason
- Settle loop grows provenance and computes coverage %
- `rebuild(prefix) == sequential` (timestamp-anchored)
- Extend replay tests: scenario flips `gate_approved`; blocked orders land in shadow ledger

---

## Phase B — Armed Safety Gate (independent, ships after A)

### B1. `api/gate_guard.py` (NEW) — module-level `ArmedGate`
- State: `armed` (default) | `pending_disarm` | `disarmed`; survives UI refresh; auto-rearms on API restart.
- `disarm(pin)`: fail-closed if `GATE_DISARM_PIN` env unset; wrong-PIN rate limit (5/min, sliding window) + audit; correct -> `pending_until = now + GATE_DISARM_DELAY_S` (default 300).
- `cancel_disarm()` (instant), `arm()` (instant), `status()`.
- Auto-rearm after `GATE_MAX_DISARMED_S` (default 4h), checked on every call.
- `audit_entries()`: append-only JSONL at `state/gate_audit.jsonl`.
- `order(snapshot, req)`: armed -> `guardian.inspect_decision` on the **latest cached mechanism snapshot + cached feed health** (no synchronous recompute -> no added click latency) -> refuse with reason, or forward through existing `layer0_execution/execution_gate.py` (wraps it — one audit trail, not a parallel refusal mechanism); disarmed -> forward but log `unguarded: true`.

### B2. Endpoints + frontend re-route
- `POST /api/v1/gate/disarm`
- `POST /api/v1/gate/cancel`
- `POST /api/v1/gate/arm`
- `GET /api/v1/gate/status`
- `GET /api/v1/gate/audit`
- `POST /api/v1/gate/order`

Re-route live order calls in `frontend/app.js:1266, 1863, 2234` to `/api/v1/gate/order`.

### B3. Tests — `tests/test_gate_guard.py`
PIN + delay required; cancel is instant; auto-rearm; fail-closed without PIN; rate limit; audit entries written; `order()` refuses when armed/degraded, forwards with `unguarded: true` when disarmed.

---

## Phase C — Live mechanism monitor + unified frontend

### C1. `api/main.py` — live mechanism monitor
Background task per active symbol: poll bridge `/history` every ~5s; on each newly closed bar (detect by timestamp) -> `chain.evaluate` with REAL feed health (measured bridge latency + real tick spread). Rolling history (last 200). Push `mechanism_update` over the existing `/ws/live` WebSocket + `GET /api/v1/mechanisms/latest`. P-CRC predictions settle on next bar close — provenance grows continuously in live mode too.

### C2. Frontend — unified Mechanism Monitor + Gate Control
1. **Mechanism Monitor panel** (both modes, one component): R-EECR (fused regime, conflict K, entropy H, lambda, refusal mass) / P-CRC (prediction vs actual with interval band, radius, ESS, coverage %, provenance node count) / Guardian (S-score bars, M_t gauge, gate status + refusal reason). Replay: from extended snapshot. Live: from WS pushes.
2. **Scenario controls** (replay only): toggle buttons — Stale Feed, Latency Spike, Spread Blowout, Evidence Conflict — each labeled with the refusal path it triggers + reset.
3. **Gate Control Center**: armed indicator; disarm flow = PIN modal -> persistent countdown banner (cancellable); audit trail viewer; prominent red banner while disarmed.
4. Refusal toasts show reason + which S-score failed; replay keeps the counterfactual shadow ledger.

Files: `frontend/index.html`, `frontend/style.css`, `frontend/app.js`, `frontend/replay_engine.js` (consume extended snapshot).

### C3. Tests
- Live monitor test with a fake bridge fetcher (newly closed bar detected -> evaluate -> push)
- WS `mechanism_update` message shape test

---

## Phase D — Verification & docs
1. Full pytest suite passes (existing 274 + new suites).
2. Replay: step through bars -> monitor panel updates every bar; provenance node count grows; inject "Stale Feed" -> gate blocks + reason shown; inject "Evidence Conflict" -> K spikes, refusal mass grows, Guardian refuses.
3. Live: connect broker -> per-bar `mechanism_update` pushes; place order while armed with degraded conditions -> refused with reason; disarm requires PIN + 5-min countdown; cancel is instant.
4. Seek/jump in replay leaves no stale mechanism state.
5. Write `docs/PHASE_8_VERIFICATION.md`, CHANGELOG `v0.9.0`, `DECISIONS.md` entry (timestamp anchoring + gate design).

---

## Key risks (from code review, built into the design)
1. **P-CRC timestamp anchoring** — settle key must be the bar timestamp, never arrival/wall-clock time. Highest risk; tested first.
2. **Replay dual state path** — avoided by making the chain the sole `_last_snapshot` producer when enabled.
3. **Live order latency** — gate evaluates the cached snapshot; never blocks the order click on recompute.
4. **Gate / ExecutionGate overlap** — gate endpoint wraps `execution_gate.py` (one refusal mechanism, one audit trail).

## Corrections vs. original proposal (verified against code)
- Existing test count is 274 `def test_` across 42 files (not 173).
- `guardian.inspect_decision` requires `strategy_id` as first positional arg.
- `resolve_fusion` signature is `resolve_fusion(mass_functions, regime: Regime)`.

## Definition of Done
- All 4 phases pass their tests + walkthroughs.
- All existing 274 tests stay green.
- Docs updated: `PHASE_8_VERIFICATION.md`, `CHANGELOG.md` v0.9.0, `DECISIONS.md`.

## File manifest
| File | Action |
|---|---|
| `engine/mechanism_pipeline.py` | NEW — MechanismChain |
| `engine/replay_engine.py` | EDIT — wire chain, extend snapshot, seek rebuild |
| `api/gate_guard.py` | NEW — ArmedGate |
| `api/main.py` | EDIT — scenario endpoint, gate endpoints, live monitor task |
| `frontend/index.html` | EDIT — monitor panel, scenario controls, gate control center |
| `frontend/style.css` | EDIT — panel/banner/gauge styles |
| `frontend/app.js` | EDIT — live monitor consumption, gate re-route, gate UI |
| `frontend/replay_engine.js` | EDIT — consume extended snapshot, scenario toggles |
| `tests/test_mechanism_pipeline.py` | NEW |
| `tests/test_gate_guard.py` | NEW |
| `tests/` (replay/live extensions) | EDIT |
| `docs/IMPLEMENTATION_PLAN_PHASE_8.md` | THIS FILE |
| `docs/PHASE_8_VERIFICATION.md` | NEW |
| `CHANGELOG.md` | EDIT — v0.9.0 |
| `DECISIONS.md` | EDIT — timestamp anchoring + gate design entries |
