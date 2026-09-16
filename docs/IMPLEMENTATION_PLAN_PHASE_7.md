# Implementation Plan — Phase 7: Trading Engine & Broker Integration

This plan defines the frontend Trading Engine, Broker Integration, and multi-pane chart rendering for the trading terminal.

---

## 1. Subsystem Architecture

```
+---------------------------------------------------------------+
|                       TradingEngine                            |
|  (Order lifecycle state machine, position tracking, risk)     |
+---------------------------------------------------------------+
         |                      |                      |
         v                      v                      v
+------------------+  +------------------+  +---------------------+
|  OrderManager    |  |  PositionManager |  |  RiskManager        |
|  (Submit, cancel,|  |  (Track open     |  |  (Pre-trade checks, |
|   amend orders)  |  |   positions, P&L)|  |   max drawdown,     |
|                  |  |                  |  |   position limits)  |
+------------------+  +------------------+  +---------------------+
         |
         v
+---------------------------------------------------------------+
|                       BrokerEngine                             |
|  (Unified broker interface: Simulation, MT5, OANDA, TwelveData)|
+---------------------------------------------------------------+
         |
         v
+---------------------------------------------------------------+
|                   API Layer (Existing FastAPI backend)         |
|  /api/v1/order, /api/v1/close, /api/v1/broker/connect, /ws/* |
+---------------------------------------------------------------+
```

---

## 2. Core Components

### TradingEngine (JS)
Central coordinator managing order lifecycle. Event-driven state machine:

```
Order States: PENDING → SUBMITTED → FILLED | REJECTED | CANCELLED
                                                  ↓
                                            PARTIAL_FILL
```

### OrderManager
- `submitOrder(symbol, side, volume, sl, tp)` → sends to backend
- `cancelOrder(orderId)` → cancels pending
- `closePosition(ticket)` → closes via backend
- Tracks all orders with unique client-generated IDs

### PositionManager
- Tracks open positions (ticket, symbol, side, volume, entry price, floating P&L)
- Updates on WebSocket tick stream
- Emits events on position changes

### RiskManager
- Pre-trade checks: max position size, max drawdown, daily loss limits
- Post-trade monitoring

### BrokerEngine
- Unified interface: `connect()`, `disconnect()`, `isConnected()`, `submitOrder()`, `closePosition()`, `getAccountInfo()`
- Concrete adapters: SimulationBroker, MT5Broker, OANDABroker, TwelveDataBroker
- Routes to FastAPI backend endpoints

---

## 3. Multi-Pane Chart Rendering

Each workspace pane gets its own OrderFlowChart instance:
- `PaneChartManager` maps pane IDs → OrderFlowChart instances
- Initializes chart on pane canvas when pane becomes active
- Destroys chart when pane is removed
- Shares data across panes via market data cache

---

## 4. UI Integration

- Order ticket form submits through TradingEngine → BrokerEngine → API
- Positions table subscribes to PositionManager events
- Account summary updates from BrokerEngine polling
- Quick trade buttons (BUY/SELL) on chart area

---

## 5. Implementation Order

1. `trading_engine.js` — TradingEngine, OrderManager, PositionManager, RiskManager
2. `broker_engine.js` — BrokerEngine + broker adapters (Simulation, MT5, OANDA)
3. `pane_chart_manager.js` — Multi-pane chart rendering
4. Update `app.js` — Wire trading + broker into init
5. Update `index.html` — Add order form scripts
6. `tests/test_trading_engine.py` — 25+ automated tests
