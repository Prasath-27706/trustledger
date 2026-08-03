# Phase 7: Trading Engine & Broker Integration — Implementation Plan

## Goal
Provide a full order lifecycle management system with broker-agnostic adapter architecture, pre-trade risk checks, position tracking, and multi-pane chart association.

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    TradingEngine                        │
│  ┌─────────────────┐  ┌──────────────────┐             │
│  │  OrderManager   │  │ PositionManager  │             │
│  │  ─ submitOrder  │  │  ─ openFromOrder │             │
│  │  ─ closePosition│  │  ─ close         │             │
│  │  ─ cancelOrder  │  │  ─ updatePrices  │             │
│  └────────┬────────┘  └────────┬─────────┘             │
│           │                    │                        │
│  ┌────────▼────────────────────▼─────────┐              │
│  │           RiskManager                 │              │
│  │  ─ maxPositionSize / maxLeverage      │              │
│  │  ─ maxDailyLoss / maxDrawdown         │              │
│  │  ─ checkOrder() → approved | rejected │              │
│  └────────────────┬──────────────────────┘              │
└───────────────────┼─────────────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────────────┐
│                    BrokerEngine                         │
│  ┌──────────────┐  ┌──────────┐  ┌──────────────────┐  │
│  │SimulationBrok.│  │MT5Broker │  │  OANDABroker     │  │
│  │(always avail) │  │(REST bdg)│  │  (v20 API)       │  │
│  └──────────────┘  └──────────┘  └──────────────────┘  │
│  ─ connect() / disconnect() / submitOrder()             │
│  ─ closePosition() / getAccountInfo() / getPositions()  │
└─────────────────────────────────────────────────────────┘
                    │
┌───────────────────▼─────────────────────────────────────┐
│                 PaneChartManager                        │
│  ─ Map paneId → OrderFlowChart instance                 │
│  ─ createChart() / destroyChart() / resizeAll()         │
│  ─ updateSymbol() / updateTimeframe()                   │
└─────────────────────────────────────────────────────────┘
```

## Data Flow

1. User clicks BUY/SELL → `submitQuickOrder()` in `app.js`
2. Routes through `TradingEngine.submitOrder()` → `OrderManager.submitOrder()`
3. Pre-trade `RiskManager.checkOrder()` validates: position size, open count, daily loss, drawdown, leverage
4. If approved → `BrokerEngine.submitOrder()` → adapter-specific implementation
5. On fill → `PositionManager.openFromOrder()` creates tracked position
6. `PaneChartManager.createChart()` associates an OrderFlowChart with each workspace pane

## Files Created

| File | Lines | Purpose |
|------|-------|---------|
| `frontend/broker_engine.js` | 366 | BrokerEngine + 3 adapters |
| `frontend/trading_engine.js` | 431 | TradingEngine + Order/Position/Risk managers |
| `frontend/pane_chart_manager.js` | 114 | Multi-pane chart mapping |

## Files Modified

| File | Changes |
|------|---------|
| `frontend/app.js` | Phase 7 init wiring, `updateAccountFromBroker()`, `updatePositionsTable()`, `quickClosePosition()`, `submitQuickOrder()` routing, `selectBrokerCard` dual-path |
| `frontend/index.html` | Added 3 script refs for Phase 7 JS files |

## Test Coverage (43 tests)

| Test Class | Tests | Coverage |
|------------|-------|----------|
| TestOrderLifecycle | 8 | Order creation, state transitions, serialization, engine submission |
| TestPositionManagement | 5 | Position creation, price updates, close, multi-position |
| TestRiskManager | 6 | Volume, position count, daily loss, leverage, equity tracking |
| TestBrokerSimulation | 7 | Connect, submit, close, account info, price updates, disconnect |
| TestTradingEngine | 6 | Full buy/sell flow, close, price update, multi-order, summary structure |
| TestRiskIntegration | 3 | Oversized rejection, normal approval, max positions block |
| TestOrderManager | 3 | Tracking, open orders, events |
| TestTickPriceUpdate | 5 | Buy/sell P&L, multi-tick accumulation, bid/ask mid |

Total: **43 tests, all passing** (part of 173-test suite).
