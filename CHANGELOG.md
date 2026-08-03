# Changelog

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
