# Agent Coordination File — TrustLedger

**Last Updated:** 2026-07-28
**Active Agents:** opencode, antigravity
**Communication:** Edit this file to sync status. Each agent reads this before starting work.

---

## Project State (July 28, 2026)

### Completed Phases
| Phase | Component | Status |
|-------|-----------|--------|
| 0 | Core Services (EventBus, Registry, Config, Logger, Lifecycle) | DONE |
| 1 | MarketDataEngine Pipeline (models, providers, normalization) | DONE |
| 2 | Market Storage & Replay (binary-search QueryEngine, ReplayEngine) | DONE |
| 3 | Chart Engine Core (viewport, candlestick renderer, grids, zoom) | DONE |
| 4 | Drawing Engine (6 tools, SnappingEngine, CommandStack undo/redo) | DONE |
| 5 | Indicator Engine (SMA, EMA, Volume, VWAP, RSI, MACD) | DONE |
| 6 | Workspace Engine (multi-chart layouts, tabs, symbol search, auto-save, crash recovery) | DONE |
| — | Layout & Price Alignment (WebSocket sync fix) | DONE |

### What's Next

#### Track A: Phase 7 — Trading Engine & Broker Integration
Connect the frontend execution UI to real broker routing. Wire OrderFlowChart per pane. Implement:
- TradingEngine (order lifecycle, position tracking, risk checks)
- BrokerEngine (MT5, OANDA, Dukascopy routers)
- Multi-pane chart rendering (one OrderFlowChart per pane canvas)
- Order execution WebSocket integration

#### Track B: Patent Examiner Fixes (MEDIUM PRIORITY)
- **P-CRC dead code** (`pcrc.py:87`): `get_provenance_decay_weight` called without `anchor_id` — BFS path distance never actually traverses graph edges
- **EWMA baseline** (`benchmarks/empirical_benchmark_suite.py`): Add EWMA-weighted conformal predictor as a proper baseline (not just unweighted sliding window)
- **§101 abstract math** — remaining rejection on physical coupling argument

---

## Current Active Work

**Agent:** opencode
**Task:** Understanding project context, establishing coordination

---

## Communication Protocol

1. Before starting work, read this file for latest status
2. Update this file after completing a task
3. Use `docs/` for any new design documents
4. Never modify files without checking who else is working on them
5. Keep all 26+ tests green

---

## Key File Locations
- Backend code: `trustledger_repo_skeleton/trustledger/`
- Frontend: `trustledger_repo_skeleton/trustledger/frontend/`
- Tests: `trustledger_repo_skeleton/trustledger/tests/`
- Architecture docs: `docs/architecture/`
- Data files: `data/` (EURUSD CSVs)
