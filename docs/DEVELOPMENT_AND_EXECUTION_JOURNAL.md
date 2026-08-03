# TrustLedger — Development & Execution Journal

## Phase 0-5: Foundation (Complete)
- Core foundation, Market Data, Storage/Replay, Chart Engine, Drawing, Indicator
- 8-layer backend stack, FastAPI, MT5 bridge, backtesting
- 97 original tests

---

## Phase 6: Workspace Engine (2026-07-28)

### State Before
- Single fixed chart canvas, no workspace concept
- No layout modes, no tab bar
- No persistence across sessions

### What Was Built
**`frontend/workspace_engine.js`** (560 lines)
- `WorkspaceManager` — CRUD, auto-save, crash recovery, event system
- `Workspace` — name, panes, layout mode, created/modified timestamps
- `PaneState` — symbol, timeframe, drawing state per pane
- `WorkspaceUIBridge` — event-driven DOM sync (tab bar, pane containers)
- `LayoutModeSelector` — 4 modes: single, horizontal split, vertical split, quad grid

**`frontend/index.html`** modifications
- Added `<div id="workspace-tab-bar">` tab bar container
- Added `<div id="layout-mode-group">` layout buttons
- Added `<div id="chart-layout-container">` for dynamic pane rendering

**`frontend/app.js`** modifications
- Workspace engine init in `initApp()` (lines 20-40)
- Auto-runs before chart init for pane-to-canvas mapping

**`frontend/style.css`** modifications
- Workspace tab bar, pane containers, layout mode buttons
- Symbol search modal with backdrop

**Tests**: `tests/test_workspace_engine.py` — 33 tests

### State After
- 130 tests passing (97 + 33)
- Tab bar with create/switch/rename/close, max 20 workspaces
- 4 layout modes with dynamic pane rendering
- Symbol search modal with categorized results + keyboard nav
- localStorage persistence, auto-save every 60s, crash recovery

### Key Decisions
- Workspace state machine tested in Python (fast, deterministic)
- Event-driven UI bridge instead of tight DOM coupling
- Versioned JSON schema (1.0.0) for persistence
- localStorage over IndexedDB (payloads <50KB)

---

## Phase 7: Trading Engine & Broker Integration (2026-07-28)

### State Before
- `placeOrderPayload()` routed directly to REST API (`/api/v1/order`)
- No client-side order state tracking
- No position management (polled from backend)
- No risk management
- Single broker path via REST API only
- Single chart instance, no multi-pane support

### What Was Built

**`frontend/trading_engine.js`** (431 lines)
- `TradeOrder` class — state machine: PENDING → SUBMITTED → FILLED | REJECTED | CANCELLED
- `TradeOrder.transition()` — validates state transitions with metadata (ticket, fillPrice, rejectReason)
- `Position` class — floating P&L on price updates, close with P&L capture
- `RiskManager` — 5 pre-trade checks:
  1. Max position size (default 10 lots)
  2. Max open positions (default 20)
  3. Daily loss limit (default -$2,000)
  4. Max drawdown (default 15%)
  5. Max leverage (default 50x)
- `OrderManager` — order submission via broker, risk validation gate, event emission
- `PositionManager` — CRUD for positions, floating/closed P&L aggregation, price update dispatch
- `TradingEngine` — orchestrator wrapping OrderManager + PositionManager + RiskManager; auto-wires order filled → position opened

**`frontend/broker_engine.js`** (366 lines)
- `BaseBrokerAdapter` — abstract base with status, account info, event system
- `SimulationBroker` — default adapter, always connected, realistic fills with spread
- `MT5Broker` — REST bridge client at `http://localhost:8001`
- `OANDABroker` — v20 API client at `https://api-fxpractice.oanda.com`
- `BrokerEngine` — manages 3 adapters, active adapter switching, event forwarding

**`frontend/pane_chart_manager.js`** (114 lines)
- `PaneChartManager` — Map paneId → OrderFlowChart instance
- `createChart()` — instantiate per-pane chart, guard for undefined OrderFlowChart
- `destroyChart()` / `destroyAll()` — cleanup with dispose
- `updateSymbol()` / `updateTimeframe()` — per-pane config
- `resizeAll()` — bulk resize for layout changes

**`frontend/app.js`** modifications
- Lines 53-69: Init BrokerEngine, TradingEngine, PaneChartManager in `initApp()`
- Lines 91-93: `updateAccountFromBroker()` — reads BrokerEngine account info → updates UI
- Lines 1477-1494: `submitQuickOrder()` — routes through TradingEngine when available, fallback to legacy REST API
- Lines 1496-1525: `updatePositionsTable()` — reads TradingEngine positions → renders table with P&L coloring
- Lines 1527-1536: `quickClosePosition()` — closes via TradingEngine, updates UI
- Lines 1655-1675: `submitBrokerConnection()` — dual path: local BrokerEngine first, REST API fallback

**`frontend/index.html`** modifications
- Added script refs: `broker_engine.js`, `trading_engine.js`, `pane_chart_manager.js`

**Tests**: `tests/test_trading_engine.py` — 43 tests covering 8 categories

### State After
- 173 tests passing (97 + 33 + 43)
- Full order lifecycle managed client-side
- Pre-trade risk checks for 5 dimensions
- 3 broker adapters with unified interface
- Multi-pane chart association via PaneChartManager
- Dual-path broker connection (local engine first, REST fallback)
- Real-time position table with floating P&L

### Key Decisions
- SimulationBroker default adapter — no credentials needed for dev/testing
- OrderManager async — `submitOrder()` returns Promise for UI responsiveness
- RiskManager as standalone class — decoupled from engine for testability
- Python test suite mirrors JS logic exactly — enables fast deterministic testing
- PaneChartManager guards against undefined OrderFlowChart — safe in any load order
- BrokerEngine forwards all adapter events — single listener point for UI updates
- MT5/OANDA credentials never stored client-side — passed through to adapter on connect

### Edge Cases Handled
- Close non-existent ticket → error response
- Submit oversized order → REJECTED with reason
- Max positions reached → REJECTED
- Bid/ask tick → mid-price calculation
- Cancel already-final order → error
- Missing chart library → null return from PaneChartManager
- Broker API offline → fallback to SimulationBroker
- Multiple positions with different symbols tracked independently

### Engineering Notes
- `TradingEngine.updatePrices()` callback not yet integrated into live WebSocket feed (requires `initLiveWebSocket` refactoring)
- MT5 bridge URL hardcoded to `localhost:8001` — should be configurable
- OANDA adapter uses fxPractice URL (sandbox) — live trading requires URL swap
- No persistent order history beyond in-memory arrays
- `updatePositionsTable()` called after every order/close — could be optimized with event-driven update
