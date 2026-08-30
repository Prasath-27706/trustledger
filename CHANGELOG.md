# Changelog

## v0.9.0 (2026-08-19) — Multi-Timeframe EDL Regime Detection

### Fixed
- **Critical data pipeline bug**: `train_multi_tf.py` had wrong CSV column mapping (`arr[:,4]` was volume not close, `arr[:,2]` was low not high). All 6 models were training on constant volume=100 data. Now reads correct OHLC columns.
- **EDL beliefs calculation**: `multi_tf_edl.py` divided evidence by S instead of alphas by S, producing beliefs that didn't sum to 1.0.
- **Bridge `tf_map`**: Added `"1D"` key to both MT5 and yfinance timeframe maps. Previously `"1D"` silently fell back to `TIMEFRAME_M1`.

### Added
- **Per-timeframe EDL models** (`models/{1m,5m,15m,1h,4h,1d}/`): separate model weights, normalisation stats, and metadata for each timeframe, trained on genuine timeframe-specific candles.
- **`layer3_regime/multi_tf_features.py`** (NEW): shared 4-feature extraction (ATR/close, ADX via proper DI+/DI-/DX/EMA, realised volatility, log return). No Volume Ratio (removed — constant during training).
- **`layer3_regime/multi_tf_edl.py`** (NEW): `MultiTimeframeEDL` class — loads per-timeframe model, runs numpy inference, computes OOD score and distribution status.
- **`scripts/generate_multi_tf_data.py`** (NEW): numpy-efficient 1m→multi-TF resampling. Generates validated OHLCV candles for 5m, 15m, 1H, 4H, 1D from 9.67M 1m bars.
- **`scripts/train_multi_tf.py`** (NEW): per-timeframe EDL training with subsampling (`--max-bars`), proper ADX, per-TF label thresholds. 4→64→64→3 architecture.
- **API**: `/api/v1/regime` now uses `MultiTimeframeEDL` for per-timeframe inference with OOD status in response.
- **Tests**: `tests/test_multi_tf_models.py` — 50 tests covering model artifacts, shapes, inference, beliefs, OOD detection, feature extraction, bridge tf_map, API imports.

### Training Results
| TF | Val Acc | vol_75th | Training Bars |
|----|---------|----------|---------------|
| 1m | 0.9994  | 0.001052 | 179,956 |
| 5m | 0.9992  | 0.001053 | 179,956 |
| 15m| 0.9991  | 0.001051 | 179,956 |
| 1H | 0.9988  | 0.001177 | 145,010 |
| 4H | 0.9948  | 0.002368 | 36,219 |
| 1D | 0.9640  | 0.005863 | 6,000 |

- Full suite green: 368 passed + 1 pre-existing env failure deselected.

## v0.8.3 (2026-08-18) — Phase 8c: Live Mechanism Monitor + Gate Control Center

### Added
- **`api/live_mechanisms.py`** (NEW — `LiveMechanismMonitor`): one `MechanismChain` per tracked (symbol, timeframe) fed with REAL bars as they close and a REAL feed health (measured bridge RTT + live bid/ask spread) on every evaluation.
  - `register()` warms a fresh chain from recent closed history (nominal feed, no emit), primes the armed gate immediately, then detects newly CLOSED bars (a bar that is no longer the newest is evaluated) and runs the full R-EECR → P-CRC → Guardian chain on each close.
  - Rolling window of the last 200 evaluations; `mechanism_update` payloads (event + full chain snapshot + drift `recent`) pushed on every advance.
  - Keeps the armed gate fed with the freshest REAL mechanism snapshot so a live `gate/order` is guard-railed without recompute on the click.
  - `unregister()` / `active_channels()` / `latest()` / `loop_forever()` / `start_background()` (daemon thread, 5s poll).
- **API** (`api/main.py`): `POST /api/v1/mechanisms/register|unregister`, `GET /api/v1/mechanisms/latest|channels`; `GET /api/v1/replay/mechanism` (current replay mechanism + scenario). `/ws/live` now emits `mechanism_update` when the subscribed symbol/timeframe advances (subscribe carries a `timeframe` field). Replaced the `get_regime` nominal gate push with the real-feed monitor feed.
- **MechanismChain** (`engine/mechanism_pipeline.py`): `evaluate(bar, spread=0.0, feed_health=None)` — live-injected real feed health (latency / bid-ask spread / baseline / is_stale) with the 1-pip floor; scenario knobs still apply on top (inert in live); replay behavior unchanged.
- **Frontend** (`frontend/index.html`, `style.css`, `app.js`): new **Mechanism & Gate Monitor** tab (🧠) working in BOTH modes:
  - *Armed Safety Gate Control Center*: status pill (ARMED/DISARMING…/DISARMED), guarded/fail-closed/snapshot line, PIN disarm modal → countdown banner (cancelable) → instant arm, blinking red banner while disarmed, audit-trail viewer.
  - *Mechanism Monitor*: R-EECR (regime, direction, u, H, λ, K, refusal mass, fused masses), P-CRC (prediction, interval band, ESS, coverage %, provenance nodes/retained) with a live prediction-vs-actual conformal-band canvas, and Guardian (S_feed/S_drift/S_regime bars + M_t gauge + refusal reason).
  - *Scenario Injector* (replay only): Stale Feed → STALE_MARKET_FEED, Latency Spike 1500ms, Spread Blowout ×5 → META_COGNITIVE_SCORE_TOO_LOW, Evidence Conflict → R_EECR_REFUSAL_MASS, Reset — with a read-only refusal preview.
  - Live mode swallows the previous 15s regime-poll gate push; live data arrives via WS `mechanism_update` + `/api/v1/mechanisms/latest`.
- **Tests**: `tests/test_live_mechanisms.py` (11 tests) — closed-bar detection (exactly one update per close), full snapshot shape, latest endpoint, recent-window capping, gate fed real feed health (2 submissions: warm-up prime + advance), stale/high-latency tick hard-refusal while staying live, unregister, and `evaluate(..., feed_health=...)` S_feed/refusal wiring.
- Full suite green: 318 passed + 1 pre-existing env failure deselected.

## v0.8.2 (2026-08-18) — Phase 8b: Armed Safety Gate

### Added
- **`api/gate_guard.py`** (NEW — `ArmedGate`): server-side tamper-resistant gate that resists emotional override. Fully orchestration-only; wraps the examiner-validated `layer0_execution/execution_gate.py` (one refusal mechanism, one audit trail).
  - State machine `armed` | `pending_disarm` | `disarmed`; module singleton auto-rearms on API restart; survives frontend refresh.
  - `disarm(pin)`: fail-closed if `GATE_DISARM_PIN` unset; wrong-PIN sliding-window rate limit (5/min); correct PIN only starts the countdown (`GATE_DISARM_DELAY_S`, default 300s) — never an instant disarm.
  - `cancel_disarm()` / `arm()` instant; auto-rearm after `GATE_MAX_DISARMED_S` (default 4h), checked on every call.
  - Append-only JSONL audit at `state/gate_audit.jsonl`.
  - `order()`: armed/pending → evaluate the **cached mechanism snapshot** (async snapshot pushes, no EDL/P-CRC recompute on the click) and forward through `ExecutionGate` (cached feed health + regime + radius); degraded snapshot or hard Guardian refusal is reported with its reason and never dispatches. Disarmed → forwards unguarded but audits `unguarded: true`. No snapshot cached → fail closed `NO_MECHANISM_SNAPSHOT`. Dispatch/network errors are refusals, never partial state.
- **Gate API** (`api/main.py`): `POST /api/v1/gate/disarm|cancel|arm|snapshot|order`, `GET /api/v1/gate/status|audit`. `GET /api/v1/regime` now pushes a live mechanism snapshot into the gate so the existing 15s frontend poll keeps it fresh.
- **Frontend** (`frontend/app.js`): live order calls re-routed to `/api/v1/gate/order`; refusal reasons surfaced; unguarded forwards flagged.
- **Tests**: `tests/test_gate_guard.py` (18 tests) — PIN + countdown required, instant cancel, auto-rearm, fail-closed, rate limit, audit trail, order refuse/forward incl. ExecutionGate hard-refusal on a snapshot that *claims* approved.
- Full suite green (307 passed, 1 pre-existing env failure deselected).
- Demo PIN configured in `trustledger-api.service` via `GATE_DISARM_PIN=2718` (change it with `systemctl --user edit`).

## v0.8.1 (2026-08-18) — Phase 8a: Patent Mechanism Chain in Replay

### Added
- **`engine/mechanism_pipeline.py`** (`MechanismChain`): ONE full-chain per-bar evaluator shared by replay (and later live) — EDL → R-EECR → P-CRC → Guardian. Pure orchestration; the examiner-validated layer2/3/4 classes are untouched.
  - EDL regime beliefs + epistemic uncertainty u
  - R-EECR: 3 `BeliefMassFunction`s (EDL regime, rule classifier, momentum) fused via `resolve_fusion` → conflict K, regime entropy H, discount λ, refusal mass
  - P-CRC: forecast next-bar close, `calibrate_prediction` keyed on BAR timestamps (never wall-clock), settle prior prediction each bar via `record_execution` → provenance graph grows every bar, running coverage tracked
  - Guardian: real S_feed/S_drift/S_regime + M_t + approved/refused + reason
  - `rebuild(bars)` deterministic warm-up — bit-identical to a sequential run (seek-safe), with P-CRC history retention (last 60 settled outcomes) so per-bar cost stays ~2 ms and a tail-only rebuild gives an identical snapshot to a full-prefix rebuild.
  - Injectable `ScenarioState` knobs, each mapped to a specific refusal path:
    - `feed_stale` → `STALE_MARKET_FEED`
    - `spread_mult` (≥~5) → S_feed collapse → `META_COGNITIVE_SCORE_TOO_LOW`
    - `latency_ms` → S_feed degradation (hard refusal only above 2000 ms → `STALE_MARKET_FEED`)
    - `evidence_conflict` → rule + momentum sources adversarial → `R_EECR_REFUSAL_MASS`
- **Replay wiring** (`engine/replay_engine.py`): when `pipeline_enabled`, `step_forward()` and `jump_to()` use `MechanismChain` as the sole source of regime/u/m_t/gate_approved; `get_state()` exposes a `mechanism` view (conflict, fusion, interval, ESS, S-scores, coverage, provenance_nodes, scenario, refusal_reason); `set_scenario()`/`get_scenario()`/`get_mechanism_summary()` added. Legacy heuristic path retained for pipeline-off / compare.
- **Scenario API**: `POST /api/v1/replay/scenario` (replay_session.py passthrough + main.py endpoint; `reset:true` restores nominal).
- **Tests**: `tests/test_mechanism_pipeline.py` (16 tests) — determinism (incl. beyond the retention window), `rebuild ≡ sequential`, tail-rebuild ≡ full-rebuild, all four refusal paths, read-only scenario preview, provenance growth, engine integration (gate flip → blocked order → shadow ledger), jump rebuild, pipeline-off fallback.
- Full suite green (289 passed, 1 pre-existing env failure deselected).

## v0.8.0 (2026-07-28) — Phase 7: Trading Engine & Broker Integration

### Added
- **TradingEngine** (`frontend/trading_engine.js`): Full order lifecycle management with state machine (PENDING → SUBMITTED → FILLED | REJECTED | CANCELLED)
- **OrderManager**: Order submission, cancellation, open/final order tracking, event emission
- **PositionManager**: Position creation from filled orders, price update with floating P&L, close tracking
- **RiskManager**: Pre-trade checks for max position size, max open positions, daily loss limit, drawdown, leverage
- **BrokerEngine** (`frontend/broker_engine.js`): Unified broker interface with 3 adapters
  - **SimulationBroker**: Default local simulator with realistic fills
  - **MT5Broker**: REST bridge client for MetaTrader 5
  - **OANDABroker**: v20 API client for OANDA fxTrade
- **PaneChartManager** (`frontend/pane_chart_manager.js`): Map workspace pane IDs to OrderFlowChart instances
- **app.js wiring**: Phase 7 init in `initApp()`, `updateAccountFromBroker()`, `updatePositionsTable()`, `quickClosePosition()`, dual-path broker connection
- **index.html**: 3 new script references (broker_engine.js, trading_engine.js, pane_chart_manager.js)
- **Tests**: 43 new tests in `tests/test_trading_engine.py` (order lifecycle, positions, risk, brokers, tick updates)
- **Docs**: `IMPLEMENTATION_PLAN_PHASE_7.md`, `PHASE_7_VERIFICATION.md`, `AGENTS_COORDINATION.md`

## v0.7.0 (2026-07-28) — Phase 6: Workspace Engine

### Added
- **WorkspaceManager** (`frontend/workspace_engine.js`): Multi-workspace management with create/switch/rename/close (max 20)
- **Layout modes**: single, horizontal split, vertical split, quad grid
- **Symbol search modal**: Categorized results with keyboard navigation
- **Persistence**: JSON serialization to localStorage, auto-save every 60s, crash recovery
- **WorkspaceUIBridge**: Event-driven UI bridge from manager to DOM
- **LayoutModeSelector**: DOM-based layout mode toggle widget
- **app.js wiring**: Workspace init, layout container, tab bar rendering
- **index.html**: Tab bar, layout group, chart container
- **style.css**: ~150 lines of workspace/pane/tab/modal styles
- **Tests**: 33 new tests in `tests/test_workspace_engine.py` (CRUD, layouts, serialization, auto-save, events)
- **Docs**: `IMPLEMENTATION_PLAN_PHASE_6.md`, `PHASE_6_VERIFICATION.md`

## v0.6.0 — Phases 0-5 Complete

### Added
- Core foundation (market models, type hierarchy)
- Market Data Engine (TwelveData, Dukascopy adapters)
- Storage & Replay (tick storage, candle replay)
- Chart Engine (OrderFlowChart with footprint, DOM, indicators)
- Drawing Engine (trend lines, fib, rectangles, text labels, tool system)
- Indicator Engine (VWAP, SMA, EMA, Bollinger, Volume Profile)
- 8-layer backend stack (Layer 0-7 stubs)
- FastAPI backend (market data, orders, P-CRC, Guardian, R-EECR endpoints)
- MT5 REST bridge server
- Backtesting suite with Monte Carlo and stress testing
- 97 backend/integration tests
