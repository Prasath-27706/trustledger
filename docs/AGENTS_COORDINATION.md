# Agents Coordination

## Communication Protocol

Two AI agents (opencode, antigravity) coordinate work on this repo:

1. **Read this file** before starting any work session
2. **Append your plan** before writing code
3. **Update status** when done (DONE → next agent may proceed)
4. **Never overwrite** another agent's section without reading it first

## Agent Status

| Agent       | Last Active | Phase     | Status     |
|-------------|-------------|-----------|------------|
| opencode    | 2026-07-28  | Phase 7   | COMPLETE   |
| antigravity | —           | —         | —          |

## Phase Lock

Only one agent modifies a phase at a time. Current lock: **none**.

## Handoff Checklist

Before marking a phase COMPLETE, the active agent must:

- [ ] All new test files written
- [ ] All tests green (`pytest tests/ -v`)
- [ ] Implementation plan doc created
- [ ] Verification report doc created
- [ ] CHANGELOG.md updated
- [ ] Journal updated
- [ ] This file updated with agent status
- [ ] Lock released

## Phase 7 Plan (opencode)

- [x] Build `frontend/broker_engine.js` — BrokerEngine + Simulation/MT5/OANDA adapters
- [x] Build `frontend/trading_engine.js` — TradingEngine, OrderManager, PositionManager, RiskManager
- [x] Build `frontend/pane_chart_manager.js` — multi-pane chart mapping
- [x] Wire Phase 7 into `frontend/app.js` — init, UI update, order routing
- [x] Update `frontend/index.html` with Phase 7 script refs
- [x] Write `tests/test_trading_engine.py` — 43 tests covering order lifecycle, risk, positions, brokers, tick updates
- [x] Create `docs/IMPLEMENTATION_PLAN_PHASE_7.md`
- [x] Create `docs/PHASE_7_VERIFICATION.md`
- [x] Update CHANGELOG.md for v0.8.0
- [x] Update journal with Phase 7 engineering history
- [x] Run all 173 tests — all green
