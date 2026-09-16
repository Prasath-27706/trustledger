# Master Architectural Specification: Broker Connectivity Layer (BCL)

**System Architecture Document**  
**Document Version:** 2.0.0  
**Target Systems:** Professional Multi-Broker Trading Platforms (Sierra Chart / Quantower Grade Architecture)  
**Author:** Principal Software Architect  

> **Revision 2.0.0 highlights**
> 1. Specification made **language-agnostic** (no runtime-specific syntax or assumptions).
> 2. Top-level managers **grouped from 22 to 12 core subsystems**.
> 3. **Single unified event bus** — connector callbacks removed.
> 4. **Fixed-precision monetary types** (`Money`, `Price`, `Quantity`) replace floating point.
> 5. **Persistent Symbol Master Repository** added as a core subsystem.
> 6. **Backpressure and event-priority policies** made explicit.
> 7. **Process-based plugin isolation** (not merely in-process loading).
> 8. Implementation roadmap reordered around a **single vertical slice** (MT5 → tick → chart → order → execution → position).

---

## Executive Summary

The **Broker Connectivity Layer (BCL)** is an enterprise-grade, event-driven, plugin-based connectivity subsystem designed to completely decouple the trading platform (UI, Chart Engine, Indicator Engine, Order Flow, DOM, Strategy Engine, Portfolio, and Risk Manager) from all underlying execution venues, brokers, and data feeds.

No component outside the BCL possesses knowledge of which broker, exchange, or protocol is actively connected. All upstream modules communicate exclusively with universal domain abstractions and standardized event streams provided by the BCL Core Facade.

The specification is **language-agnostic**: all interfaces, models, and policies are defined in a neutral contract notation. Any conforming implementation language may be chosen per layer (e.g., a low-level transport core in a systems language, higher-level orchestration in a managed/scripting language). **Connector plugins run as isolated OS processes**; a crash inside any connector cannot take down the host platform.

```
                                  Trading Platform
+-----------------------------------------------------------------------------------+
|                                                                                   |
|  UI │ Chart Engine │ Drawing Engine │ Indicator Engine │ DOM │ Order Flow         |
|  Replay Engine │ Workspace │ Strategy Engine │ Portfolio │ Risk Manager │ Alerts  |
|                                                                                   |
+------------------------------------------▲----------------------------------------+
                                           │ (Universal Events & Domain Models)
                                           │
                              Broker Connectivity Layer (BCL)
                                           │
            ┌───────────────────────────────┼───────────────────────────────┐
            │                               │                               │
            ▼                               ▼                               ▼
     MT5 Connector                 FIX Connector                 Binance Connector
     (isolated process)           (isolated process)            (isolated process)
            │                               │                               │
            ▼                               ▼                               ▼
      MT5 Terminal                   FIX Gateway                     REST / WS API
```

---

## 1. High-Level Architecture & Core Principles

### 1.1 Architectural Guiding Principles

1. **Broker & Exchange Agnostic**: Core platform logic functions identically whether connected to MetaTrader 5, an institutional FIX session, a crypto exchange (Binance/Bybit), or a direct market data feed (DXFeed/Rithmic).
2. **Protocol Agnostic**: Protocol-specific payloads (binary buffers, JSON-RPC, WebSockets, FIX tags, REST bodies, C-API structs) are normalized inside plugin adapters and never leak into the platform.
3. **Language-Agnostic Contract**: All public interfaces, domain models, and events are defined as neutral contracts. No cross-boundary component depends on another component's implementation language.
4. **Event-Driven Non-Blocking Topology**: All market data ticks, order updates, account changes, and connection state transitions are published asynchronously via low-latency event channels.
5. **Single Event Bus**: All asynchronous notifications flow through one unified, typed event bus. No producer (including connectors) delivers events through bespoke callbacks.
6. **Plugin-Based Architecture & Process Isolation**: Connectors run as **isolated OS processes** loaded dynamically. New connectors can be installed, updated, or hot-swapped at runtime without restarting the platform or modifying core source code, and a connector crash is strictly contained.
7. **Multi-Connection Support**: The BCL natively supports multiple active broker/feed connections simultaneously (e.g., executing orders on Interactive Brokers while streaming market data from DXFeed and hedging on MT5).
8. **Failure Isolation & Resiliency**: A crash, timeout, or network disconnect in one connector process is strictly contained within that process and cannot crash other connectors or the host platform.
9. **Strict Abstraction Boundaries**: Upstream modules are prohibited from dereferencing broker-specific data structures.

---

## 2. Layered Architecture

The BCL enforces a strict 6-layer architecture with single-direction dependency flow:

```mermaid
graph TD
    L1[Layer 1: Platform Consumer Interface] --> L2[Layer 2: BCL Core Orchestration & Public Facade]
    L2 --> L3[Layer 3: Subsystem Managers]
    L3 --> L4[Layer 4: Synchronization & Multi-Tiered Cache Engine]
    L4 --> L5[Layer 5: Plugin Infrastructure & Connector Adapters]
    L5 --> L6[Layer 6: Network Transport & Protocol Translation]
```

### Layer Descriptions

*   **Layer 1: Platform Consumer Interface**: Consists of the platform UI, Charting Engine, Strategy Engine, and Risk Manager. Consumes BCL services strictly via universal event subscriptions and facade interfaces.
*   **Layer 2: BCL Core Orchestration & Public Facade**: Exposes the unified entry points (`IBclEngine`, `IBclEventBus`). Coordinates inter-manager requests and routing logic.
*   **Layer 3: Subsystem Managers**: The grouped domain subsystems (see §5): `ConnectorManager`, `ConnectionManager`, `EventBus`, `MarketDataManager`, `HistoricalDataManager`, `SymbolMaster`, `AccountManager`, `ExecutionManager`, `SyncEngine`, `CacheManager`, `ProtocolTranslator`, `Observability`.
*   **Layer 4: Synchronization & Multi-Tiered Cache Engine**: Manages local in-memory caches, sequence monotonic counters, state reconciliation, and periodic drift detection.
*   **Layer 5: Plugin Infrastructure & Connector Adapters**: Defines the `IBrokerConnector` contract and manages connector process lifecycle, dynamic loading, and capability extraction.
*   **Layer 6: Network Transport & Protocol Translation**: Concrete connector implementations (e.g., `Mt5Connector`, `FixConnector`, `BinanceConnector`) handling WebSockets, TCP sockets, IPC shared memory, or REST endpoints.

---

## 3. Repository & Folder Structure

The layout below is **language-neutral**; file extensions are determined by the chosen implementation language per component.

```
bcl/
├── docs/
│   ├── BCL_SPECIFICATION.md
│   └── CONNECTOR_AUTHORING_GUIDE.md
├── bcl_core/
│   ├── facade/
│   │   ├── bcl_facade
│   │   └── interfaces
│   ├── managers/
│   │   ├── connector_manager          (discovery, lifecycle, capabilities)
│   │   ├── connection_manager         (transport, session, auth, heartbeat, recovery)
│   │   ├── market_data_manager
│   │   ├── historical_data_manager
│   │   ├── symbol_master              (canonical symbol + contract repository)
│   │   ├── account_manager
│   │   ├── execution_manager          (orders, positions, trades)
│   │   ├── sync_engine
│   │   ├── cache_manager
│   │   └── observability              (logging, diagnostics, metrics)
│   ├── event_bus/
│   │   ├── event_dispatcher
│   │   ├── event_channels
│   │   ├── event_taxonomy
│   │   ├── backpressure_policy
│   │   └── priority_scheduler
│   ├── models/
│   │   ├── account
│   │   ├── order
│   │   ├── position
│   │   ├── trade
│   │   ├── market_data
│   │   ├── symbol
│   │   ├── money
│   │   ├── capabilities
│   │   └── connection
│   ├── symbol_master/
│   │   ├── symbol_repository          (persistent store)
│   │   ├── symbol_normalizer
│   │   └── contract_catalog
│   ├── runtime/
│   │   ├── worker_pools
│   │   └── ring_buffer
│   ├── cache/
│   │   ├── memory_cache
│   │   └── persistent_store
│   └── diagnostics/
│       ├── logger
│       ├── metrics
│       └── health_inspector
├── plugin_sdk/
│   ├── interface/
│   │   └── ibroker_connector
│   ├── runtime_host/
│   │   ├── process_supervisor        (spawn, monitor, restart connector processes)
│   │   ├── ipc_channel               (host ↔ connector message transport)
│   │   └── shared_memory_slab        (zero-copy market data handoff)
│   └── templates/
│       └── sample_connector_plugin/
└── connectors/
    ├── mt5/
    │   ├── manifest.json
    │   ├── mt5_connector
    │   └── mt5_translator
    ├── fix/
    │   ├── manifest.json
    │   ├── fix_connector
    │   └── fix_translator
    ├── binance/
    │   ├── manifest.json
    │   ├── binance_connector
    │   └── binance_translator
    ├── ctrader/
    ├── ibkr/
    ├── oanda/
    ├── rithmic/
    └── polygon/
```

---

## 4. Package Structure & Dependency Hierarchy

```
[Platform Engine / UI]
         │ (Depends on)
         ▼
[bcl_core.facade]
         │
    ┌────┴─────────────────────────────┐
    ▼                                  ▼
[bcl_core.models]              [bcl_core.event_bus]
    ▲                                  ▲
    │                                  │
[bcl_core.managers] ───────────────────┘
    │
    ▼
[bcl_plugin_sdk.interface (IBrokerConnector)]
    ▲
    │ (Implements, runs in isolated process)
[bcl_connectors.* (Connector Plugins)]
```

### Clean Architecture Dependency Rules
- `bcl_connectors.*` plugins implement `IBrokerConnector` from `bcl_plugin_sdk`.
- `bcl_core.managers` interact with connectors **only** via `IBrokerConnector` over the IPC channel.
- No manager imports or references concrete connector packages.
- Platform consumers import **only** `bcl_core.facade`, `bcl_core.models`, and `bcl_core.event_bus`.
- Cross-process boundaries (host ↔ connector) communicate exclusively via the defined IPC contract and the unified event bus — never via shared in-memory objects or callbacks.

---

## 5. Core Subsystems & Responsibilities

The BCL is organized into **12 core subsystems** (down from 22 manager modules), grouping tightly-coupled responsibilities:

| # | Subsystem | Groups Former Modules | Core Responsibility |
| :--- | :--- | :--- | :--- |
| **1** | **ConnectorManager** | Connector Manager, Plugin Loader, Broker Capability Manager | Discovers, registers, spawns, supervises, and manages the lifecycle of all connector processes; extracts and exposes `BrokerCapabilities`. |
| **2** | **ConnectionManager** | Connection Manager, Session Manager, Authentication Manager, Heartbeat Service, Recovery Manager | Orchestrates transport state, handshakes, auth, credential handling, heartbeat/latency monitoring, reconnect backoff, and circuit breaking. |
| **3** | **EventBus** | Event Dispatcher | The **single** unified typed pub-sub bus with priority scheduling and backpressure enforcement (§8). |
| **4** | **MarketDataManager** | Market Data Manager | Manages real-time L1 quotes, L2 DOM depth, tick streaming, symbol subscriptions, and fan-out distribution. |
| **5** | **HistoricalDataManager** | Historical Data Manager | Coordinates historical bar/tick requests, pagination, gap filling, and historical cache retrieval. |
| **6** | **SymbolMaster** | Symbol Manager (+ new persistent repository) | Normalizes venue symbols into universal IDs; maintains the **persistent Symbol Master Repository** of canonical instruments and per-venue contract specifications (§5.1). |
| **7** | **AccountManager** | Account Manager | Tracks account state, multi-currency balances, total equity, initial/maintenance margin, and leverage rules. |
| **8** | **ExecutionManager** | Order Manager, Position Manager, Trade Manager | Validates, submits, tracks, modifies, and cancels orders; maintains net/hedged positions and floating PnL; records fills, commissions, swaps, and realized PnL. |
| **9** | **SyncEngine** | Synchronization Engine | Initial snapshot hydration, incremental sequence sync, periodic state audits, and drift correction (including Symbol Master reconciliation). |
| **10** | **CacheManager** | Cache Manager | Manages high-performance in-memory ring buffers and persistent cache stores for tick, bar, and order state. |
| **11** | **ProtocolTranslator** | Protocol Translator | Bi-directional translation engine converting connector wire payloads into universal domain models (and back). |
| **12** | **Observability** | Logging, Diagnostics, Metrics | Structured high-speed async logging, real-time health inspection, and operational telemetry collection. |

**Design rationale for grouping:**
- **ConnectionManager** owns the entire connection *lifecycle* (establish → authenticate → heartbeat → recover) so state transitions are single-authored.
- **ExecutionManager** unifies order → fill → position → trade because they are one atomic lifecycle; splitting them forces cross-manager coordination for every fill.
- **ConnectorManager** owns everything about connector *provisioning*; capability extraction is just a manifest query.
- **Observability** consolidates all cross-cutting telemetry behind one subsystem.

### 5.1 Symbol Master Repository (core subsystem)

The **Symbol Master** is a *persistent, versioned* subsystem, not merely an in-memory mapping:

- **Canonical instrument registry**: a unique universal ID per tradable instrument (e.g., `EURUSD`, `BTCUSDT`, `ES`).
- **Venue mapping table**: `universal_id ↔ (venue, raw_symbol)` for every supported venue, including normalization rules (`EUR/USD`, `EURUSD`, `EUR_USD`).
- **Contract catalog**: per venue + instrument: contract size, tick size, digits, min/max/step volume, margin rules, swap long/short, trade mode.
- **Persistence**: repository survives restarts (append-only ledger with snapshotting); schema-versioned for migrations.
- **Change propagation**: contract/spec updates are published as typed events (`SymbolUpdated`, `ContractSpecUpdated`) so caches and UI re-validate.
- **Reconciliation**: `SyncEngine` verifies local symbol state against connector-provided symbol lists during hydration and periodic drift audits (§12).

---

## 6. Connector Interface Definition (`IBrokerConnector`)

Defined in **language-neutral contract notation**. Conventions:

- `Result<T>` is the standard success/failure envelope `{ ok: bool, value?: T, error?: Error }`. Implementations may map this to native error-handling (exceptions, error codes, or monadic types).
- `Credentials`, `Config` are opaque structures whose concrete shape is per-venue and never exposed to the platform.
- **All asynchronous notifications are delivered exclusively through the unified EventBus (§8). No callback registration exists on this interface.**

```
interface IBrokerConnector {
    // --- Lifecycle & Connection ---
    Result<bool>  initialize(config: Config)
    Result<bool>  shutdown()
    Result<bool>  connect(credentials: Credentials)
    Result<bool>  disconnect()
    Result<bool>  reconnect()
    Result<bool>  authenticate(credentials: Credentials)
    ConnectionStatus  getConnectionStatus()
    bool          isConnected()

    // --- Information & Capabilities ---
    BrokerCapabilities       getCapabilities()
    Result<AccountSummary>   getAccount()
    Result<List<Symbol>>     getSymbols()
    Result<List<ContractSpecification>>
                             getContractSpecifications(symbolId?: string)

    // --- State Queries ---
    Result<List<Position>>   getPositions()
    Result<List<Order>>      getOrders()
    Result<List<Trade>>      getTrades()

    // --- Market Data Subscriptions ---
    Result<bool>  subscribeSymbol(symbolId: string)
    Result<bool>  unsubscribeSymbol(symbolId: string)
    Result<bool>  subscribeDepth(symbolId: string)
    Result<bool>  unsubscribeDepth(symbolId: string)

    // --- Historical Data ---
    Result<List<Bar>>  getHistoricalBars(request: HistoricalRequest)
    Result<List<Tick>> getHistoricalTicks(request: HistoricalRequest)

    // --- Order Routing & Execution ---
    Result<OrderResult>  placeOrder(request: OrderRequest)
    Result<OrderResult>  modifyOrder(orderId: string, request: OrderRequest)
    Result<OrderResult>  cancelOrder(orderId: string)
    Result<OrderResult>  closePosition(positionId: string, volume?: Quantity)

    // --- Telemetry ---
    Result<Duration>  ping()
}
```

**Contract rules:**
1. A connector publishes events (fills, ticks, connection state) onto the EventBus; it never returns event streams to callers.
2. Every method that reaches the venue must honor the caller-supplied `idempotencyKey` (§13, `OrderRequest`).
3. No broker-specific object or concept may leak beyond this boundary.

---

## 7. Connector Lifecycle & State Machine

Every connector transitions through a strictly enforced state machine:

```mermaid
stateDiagram-v2
    [*] --> UNINITIALIZED
    UNINITIALIZED --> DISCONNECTED : initialize()
    DISCONNECTED --> CONNECTING : connect()
    CONNECTING --> AUTHENTICATING : Socket Opened
    AUTHENTICATING --> SYNCING : Auth Success
    SYNCING --> CONNECTED : Initial State Hydrated
    CONNECTED --> DEGRADED : High Latency / Packet Drop
    DEGRADED --> CONNECTED : Health Restored
    CONNECTED --> RECONNECTING : Heartbeat Missed / Socket Lost
    DEGRADED --> RECONNECTING : Transport Drop
    RECONNECTING --> AUTHENTICATING : Transport Restored
    RECONNECTING --> ERROR : Max Retries Exceeded
    AUTHENTICATING --> ERROR : Auth Failed
    CONNECTING --> ERROR : Connection Refused
    CONNECTED --> DISCONNECTING : disconnect()
    DISCONNECTING --> DISCONNECTED : Cleanup Complete
    ERROR --> DISCONNECTED : Reset / Re-init
    DISCONNECTED --> SHUTDOWN : shutdown()
    SHUTDOWN --> [*]
```

### State Transitions & Invariants Matrix

| Current State | Target State | Triggering Event / Method | Action / Handshake Required |
| :--- | :--- | :--- | :--- |
| `UNINITIALIZED` | `DISCONNECTED` | `initialize(config)` | Load drivers, parse config, allocate buffers. |
| `DISCONNECTED` | `CONNECTING` | `connect(credentials)` | Open TCP/WebSocket socket or IPC connection. |
| `CONNECTING` | `AUTHENTICATING` | Socket Established | Send auth handshake / login frame. |
| `AUTHENTICATING` | `SYNCING` | Auth Response Success | Query accounts, orders, positions, symbols. |
| `SYNCING` | `CONNECTED` | Hydration Complete | Enable real-time subscriptions and order routing. |
| `CONNECTED` | `RECONNECTING` | Heartbeat Missed / Disconnect | Pause order routing, switch UI status, start backoff. |
| `RECONNECTING` | `AUTHENTICATING` | Network Socket Re-opened | Re-authenticate session. |
| `RECONNECTING` | `ERROR` | Max Retries Reached | Trigger Circuit Breaker, notify user, isolate process. |
| `CONNECTED` | `DISCONNECTING` | `disconnect()` | Cancel active subscriptions, flush caches, close socket. |

---

## 8. Unified Event Bus & Event Taxonomy

### 8.1 Single Event Bus

The BCL uses **one unified, typed Publisher-Subscriber Event Bus**. This is the *only* delivery mechanism for asynchronous notifications across the whole system — including all connector-originated events. There are **no per-connector callbacks, listener registries, or ad-hoc event mechanisms** anywhere in the BCL.

```
                          [BCL Event Bus]
                                 │
   ┌───────────────┬────────────┴────────┬───────────────────┐
   ▼               ▼                     ▼                   ▼
 Market Data    Execution          Account & Risk      Connection & Health
 Channel        Channel            Channel             Channel
 ├─ TickReceived ├─ OrderPlaced    ├─ AccountUpdated   ├─ ConnectionEstablished
 ├─ QuoteUpdated ├─ OrderRejected  ├─ MarginChanged    ├─ ConnectionLost
 ├─ BarClosed    ├─ OrderModified  └─ BalanceChanged   ├─ ReconnectStarted
 └─ DepthUpdated ├─ OrderCancelled                     ├─ ReconnectCompleted
                 ├─ PositionOpened                     └─ HeartbeatLost
                 ├─ PositionClosed
                 ├─ TradeExecuted
                 └─ SymbolUpdated / ContractSpecUpdated
```

### 8.2 Event Priority Classes

Events are classified and scheduled by priority. Higher-priority events are always dequeued and dispatched before lower-priority events; the scheduler is strict-priority with no starvation for the highest class and quota-based fairness below it.

| Class | Priority | Channels / Events |
| :--- | :--- | :--- |
| **CRITICAL** | 0 (highest) | Execution & Risk: `OrderPlaced`, `OrderRejected`, `OrderModified`, `OrderCancelled`, `PositionOpened`, `PositionClosed`, `TradeExecuted`, `AccountUpdated`, `MarginChanged`, `BalanceChanged`, `ConnectionLost` |
| **NORMAL** | 1 | Market Data: `TickReceived`, `QuoteUpdated`, `BarClosed`, `DepthUpdated`, `SymbolUpdated`, `ContractSpecUpdated` |
| **BACKGROUND** | 2 (lowest) | Telemetry & Lifecycle: `HistoryDownloaded`, `ReconnectStarted`, `ReconnectCompleted`, `HeartbeatLost`, `DegradedModeEntered` |

### 8.3 Backpressure & Slow-Consumer Policy

Every channel is a **bounded** queue. The system never buffers without limit; each channel class has an explicit overflow policy:

| Channel | Queue Bound | Overflow Policy | Rationale |
| :--- | :--- | :--- | :--- |
| **Market Data** | Bounded ring buffer (configurable, e.g. 4096) | **Drop-oldest** (stale ticks dropped by monotonic `sequenceId`). | Market data is by definition replaceable; only the latest state matters. Prevents memory blow-up under tick bursts. |
| **Execution & Account** | Bounded queue (configurable, e.g. 1024) | **Retain / apply producer backpressure** — never drop. If full, pause order routing to that venue and raise `BackpressureEngaged`. | Order/account events are lossless-critical; dropping a fill corrupts state. |
| **Telemetry / Lifecycle** | Bounded queue (configurable, e.g. 512) | **Coalesce or drop-newest** when overloaded. | Non-critical; sample loss is acceptable. |

**Per-subscriber slow-consumer handling (all channels):**
- Each subscriber has a processing quota and a bounded hand-off queue.
- A subscriber that cannot keep up is **demoted**: market-data subscribers receive coalesced snapshots (last value + delta summary) instead of raw tick streams; they are never allowed to block the producer or other subscribers.
- Execution-channel subscribers that lag trigger an operator/health alert but never lose events (their queue grows to the retained bound, then routing pauses).

**Ordering guarantees:**
- Strict FIFO within a channel per topic (e.g., per symbol, per order id).
- Cross-channel ordering is enforced by the `SyncEngine` using monotonic sequence numbers and a bounded reorder buffer (see §12).

---

## 9. Sequence Diagrams

### 9.1 Initial Connection, Authentication & State Synchronization

```mermaid
sequenceDiagram
    autonumber
    participant UI as Platform UI
    participant CM as Connection Manager
    participant AM as Auth (in ConnectionManager)
    participant SE as Sync Engine
    participant Cache as Cache Manager
    participant Driver as MT5 / FIX Connector (process)
    participant Venue as Broker / Server

    UI->>CM: connect(broker_id, credentials)
    CM->>Driver: connect(credentials)
    Driver->>Venue: Open Transport Socket (TCP/WS)
    Venue-->>Driver: Socket Ack
    CM->>AM: authenticate(session)
    AM->>Driver: authenticate(credentials)
    Driver->>Venue: Submit Auth Frame / Logon
    Venue-->>Driver: Auth Success
    Driver-->>AM: Auth Success
    AM-->>CM: Session Authenticated
    CM->>SE: start_initial_sync()
    SE->>Driver: get_account(), get_positions(), get_orders(), get_symbols()
    Driver->>Venue: Request Snapshot
    Venue-->>Driver: Account, Positions, Orders, Symbols Payload
    Driver-->>SE: Normalized Domain Objects
    SE->>Cache: Hydrate Cache (Account, Positions, Orders)
    SE->>SymbolMaster: Verify/Register Venue Symbols & Contracts
    SE->>UI: Publish Event: ConnectionEstablished
    UI->>UI: Update UI Badge: CONNECTED (Active Account ID)
```

### 9.2 Order Routing, Execution & Position Update Flow

```mermaid
sequenceDiagram
    autonumber
    participant Engine as Strategy / UI
    participant OM as Execution Manager
    participant Driver as Broker Connector (process)
    participant Venue as Broker / Exchange
    participant PM as Position (in ExecutionManager)
    participant EB as Event Bus

    Engine->>OM: submit_order(OrderRequest)
    OM->>OM: Validate Request, Assign System Order ID & idempotency key
    OM->>Driver: place_order(OrderRequest)
    Driver->>Venue: Translate & Send order frame / REST POST
    Venue-->>Driver: Execution Report (Filled)
    Driver-->>EB: Publish Event: TradeExecuted, OrderFilled
    Driver-->>OM: OrderResult (SUCCESS, Fill Price, Deal ID)
    OM->>PM: process_fill(TradeExecution)
    PM->>PM: Recalculate Net Position & Floating PnL
    EB-->>Engine: Asynchronous Trade Notification
```

---

## 10. Class Diagram & Design Pattern Mappings

```
┌────────────────────────────────────────────────────────────────────────┐
│                              BclFacade                                 │
│  (Facade Pattern: single interface to Platform Engine)                │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │
       ┌───────────────────────────┼────────────────────────────┐
       ▼                           ▼                            ▼
┌──────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│ ConnectorManager │    │ ConnectionManager│    │    EventBus      │
│ (Factory Pattern)│    │  (State Pattern) │    │ (Observer, Prio) │
└────────┬─────────┘    └──────────────────┘    └──────────────────┘
         │  (spawns / supervises, IPC)
         ▼
┌────────────────────────────────────────────────────────────────────────┐
│                    IBrokerConnector (in isolated process)              │
│   (Adapter Pattern: uniform contract for all connector drivers)        │
└────────┬─────────────────────────┬────────────────────────┬───────────┘
         │                         │                        │
         ▼                         ▼                        ▼
┌──────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│   Mt5Connector   │    │   FixConnector   │    │ BinanceConnector │
└──────────────────┘    └──────────────────┘    └──────────────────┘
```

### Design Pattern Mappings

| Design Pattern | Target BCL Subsystem | Architectural Rationale |
| :--- | :--- | :--- |
| **Adapter** | `IBrokerConnector` & concrete connectors | Wraps vendor-specific SDKs/APIs into universal methods. |
| **Facade** | `BclFacade` | Provides a unified entry point for platform UI and Strategy Engine. |
| **Factory Method** | `ConnectorManager` | Dynamically instantiates connector processes from configuration. |
| **Observer / Pub-Sub** | `EventBus` | Decouples event producers (market data, connectors) from consumers (charts/DOM). |
| **Strategy** | `SyncEngine` | Swappable reconciliation strategies (snapshot vs incremental). |
| **State** | `ConnectionManager` | Enforces valid lifecycle state transitions for connections. |
| **Command** | `ExecutionManager` | Encapsulates order requests as immutable command objects. |
| **Repository** | `CacheManager`, `SymbolMaster` | Clean data-access interface for in-memory states and the persistent symbol store. |
| **Circuit Breaker** | `ConnectionManager` | Prevents cascading failures during prolonged server outages. |
| **Supervisor** | `ConnectorManager` | Restarts crashed connector processes with backoff (process isolation). |
| **Object Pool / Slab** | `CacheManager` / shared-memory slab | Minimizes allocation pressure on high-frequency tick paths. |

---

## 11. Concurrency & Process Model

To guarantee **no UI freezing** and low, bounded execution latencies, the BCL uses an explicit multi-threaded execution architecture **within the host process**, plus **isolated processes** for connector plugins:

```
[Hardware Network Sockets]
       │
       ├─► Host Thread 1: Connection & Socket Reader Thread (TCP / WS I/O)
       ├─► Host Thread 2: Market Data Ring Buffer (L1 Ticks & L2 Depth)
       ├─► Host Thread 3: Historical Sync Worker Thread (Async HTTP / Pagination)
       ├─► Host Thread 4: Order Routing Thread (Priority Queue Execution)
       ├─► Host Thread 5: Event Bus Dispatcher Thread (Priority Fan-Out)
       ├─► Host Thread 6: Cache & State Persistence Worker
       ├─► Host Thread 7: Recovery & Reconnect Worker (Exponential Backoff)
       ├─► Host Thread 8: Heartbeat Ping/Pong Health Monitor
       │
       └─► Host Thread 9: Main Platform UI Thread (Non-Blocking Render Loop)

[Connector Processes]  (one or more OS processes, isolated)
       │
       ├─► Connector I/O loop: transport read/write, translator, protocol state
       ├─► IPC channel: host ↔ connector message transport
       └─► Shared-memory slab: zero-copy market data handoff (host Tier-1)
```

### Thread Safety & Allocation Discipline
- **Ring Buffers**: Market data ticks use single-producer single-consumer (SPSC) lock-free ring buffers between the socket reader thread and cache manager. Buffer entries are pre-allocated slabs; the hot path is **allocation-minimizing** (implementations must avoid per-tick heap allocation).
- **Copy-on-Write / Immutable Snapshots**: Account and position states are exposed as immutable snapshots so UI rendering threads never block order execution threads. Implementations must ensure snapshot publication is lock-free (single-writer publication; multi-reader wait-free reads).
- **Process Boundary**: connector plugins run in separate OS processes (§14). Host ↔ connector communication crosses the process boundary **only** through the IPC channel and shared-memory slab; a connector process cannot mutate host memory.

---

## 12. Synchronization Engine & State Reconciliation

To guarantee state agreement between local memory and broker servers, the Sync Engine executes 4 synchronization algorithms:

```mermaid
graph TD
    A[Connection Established] --> B[1. Initial Snapshot Hydration]
    B --> C[2. Incremental Sequence Sync]
    C --> D[3. Periodic Drift Audit - Every 30s]
    D -- Disconnect Detected --> E[4. Recovery State Reconciliation]
    E --> C
```

### Synchronization Strategies

1. **Initial Snapshot Hydration**: Upon connection, request account balances, open positions, active orders, trade history, **and the venue symbol list**. Caches and the **Symbol Master** are populated before `ConnectionEstablished` is published.
2. **Incremental Sequence Sync**: Real-time execution reports update local states using monotonically increasing sequence IDs (`seqNum`). Out-of-order packets are held in a **bounded** reorder buffer (max window, e.g. 256) and dropped when the window overflows.
3. **Periodic Drift Audit**: Every 30 seconds, background workers hash local position/order/symbol state and compare against a server checksum. Any divergence triggers an automated silent delta sync.
4. **State Reconciliation & Conflict Resolution**: If server state and local state conflict post-reconnect, **Server State takes precedence** except for un-acknowledged pending local orders within their timeout window. Symbol/contract catalog divergences are resolved against the Symbol Master's canonical records and republished as update events.

---

## 13. Universal Domain Data Models

All domain models are **immutable value types** defined in language-neutral notation. Monetary and price quantities use **fixed-precision decimal** types — **never binary floating point** — to guarantee exact ledger-grade arithmetic and to avoid cross-venue rounding discrepancies.

### 13.1 Value Types

```
// Fixed-precision decimal, exact arithmetic, scale defined per field.
// Implementations must use a decimal/rational type or scaled integers.

Currency  = ISO 4217 code ("USD", "EUR") or crypto code ("USDT", "BTC")

Money = {
    amount:   FixedPrecision(scale 8)   // exact, ledger-safe
    currency: Currency
}

Price = FixedPrecision(scale = venue-negotiated, typically 4-8)   // exact bid/ask/last/levels

Quantity = FixedPrecision(scale 6)     // exact volume / lots / units
Duration = integer nanoseconds         // elapsed time

FixedPrecision(n)  // decimal with exactly n fractional digits, exact compare/add/sub/mul
```

### 13.2 Domain Models

```
enum ConnectionStatus { UNINITIALIZED, DISCONNECTED, CONNECTING, AUTHENTICATING,
                        SYNCING, CONNECTED, DEGRADED, RECONNECTING, ERROR }

enum OrderSide   { BUY, SELL }
enum OrderType   { MARKET, LIMIT, STOP, STOP_LIMIT, TRAILING_STOP }
enum OrderStatus { PENDING, ACCEPTED, PARTIALLY_FILLED, FILLED,
                   CANCELLED, REJECTED, EXPIRED }
enum PositionSide { LONG, SHORT, NET }

AccountSummary {
    accountId:    string
    brokerName:   string
    currency:     Currency
    balance:      Money
    equity:       Money
    marginUsed:   Money
    freeMargin:   Money
    leverage:     FixedPrecision(scale 2)
    unrealizedPnl: Money
    realizedPnl:   Money
    isLive:        boolean
    updatedAt:     Timestamp
}

Symbol {
    symbolId:       string            // universal ID: EURUSD
    rawSymbol:      string            // broker raw symbol: EURUSD.r / EUR_USD
    baseCurrency:   Currency
    quoteCurrency:  Currency
    tickSize:       Price
    minVolume:      Quantity
    maxVolume:      Quantity
    volumeStep:     Quantity
    description:    string
}

ContractSpecification {
    symbolId:      string
    contractSize:  Quantity
    marginDivider: FixedPrecision(scale 6)
    swapLong:      Money
    swapShort:     Money
    digits:        int
    tradeMode:     string
}

Tick {
    symbolId:    string
    timestamp:   Timestamp
    bid:         Price
    ask:         Price
    last:        Price
    volume:      Quantity
    sequenceId:  int64
}

Bar {
    symbolId:  string
    timeframe: string
    timestamp: Timestamp
    open:      Price
    high:      Price
    low:       Price
    close:     Price
    volume:    Quantity
}

MarketDepthLevel {
    price:       Price
    volume:      Quantity
    ordersCount: int
}

MarketDepth {
    symbolId:  string
    timestamp: Timestamp
    bids:      List<MarketDepthLevel>
    asks:      List<MarketDepthLevel>
}

Order {
    orderId:         string
    clientOrderId:   string
    idempotencyKey:  string
    symbolId:        string
    side:            OrderSide
    orderType:       OrderType
    status:          OrderStatus
    quantity:        Quantity
    filledQuantity:  Quantity
    price:           Price | null
    stopPrice:       Price | null
    stopLoss:        Price | null
    takeProfit:      Price | null
    parentOrderId:   string | null   // for OCO / bracket leg linkage
    created_at:      Timestamp
    updatedAt:       Timestamp
}

Position {
    positionId:     string
    symbolId:       string
    side:           PositionSide
    volume:         Quantity
    entryPrice:     Price
    currentPrice:   Price
    unrealizedPnl:  Money
    stopLoss:       Price | null
    takeProfit:     Price | null
    openedAt:       Timestamp
}

// Hedging venues hold both a long and a short leg on the same symbol.
PositionGroup {
    groupId:    string
    symbolId:   string
    legs:       List<Position>      // e.g. one LONG + one SHORT
    netVolume:  Quantity
    netUnrealizedPnl: Money
}

Trade {
    tradeId:     string
    orderId:     string
    positionId:  string
    symbolId:    string
    side:        OrderSide
    volume:      Quantity
    price:       Price
    commission:  Money
    swap:        Money
    pnl:         Money
    executedAt:  Timestamp
}

BrokerCapabilities {
    supportsHedging:         boolean
    supportsNetting:         boolean
    supportsDom:             boolean
    supportsLevel2:          boolean
    supportsBracketOrders:   boolean
    supportsTrailingStops:   boolean
    supportsOco:             boolean
    supportsPartialFills:    boolean
    supportsTickHistory:     boolean
    supportsCrypto:          boolean
    supportsForex:           boolean
    supportsFutures:         boolean
}

HistoricalRequest {
    symbolId:  string
    timeframe: string
    startTime: Timestamp
    endTime:   Timestamp
    limit:     int
}

OrderRequest {
    symbolId:        string
    side:            OrderSide
    orderType:       OrderType
    quantity:        Quantity
    price:           Price | null
    stopPrice:       Price | null
    stopLoss:        Price | null
    takeProfit:      Price | null
    clientOrderId:   string | null
    idempotencyKey:  string | null   // retry-safe: same key ⇒ no duplicate venue order
    parentOrderId:   string | null   // for OCO / bracket leg linkage
}

OrderResult {
    success:          boolean
    orderId:          string | null
    clientOrderId:    string | null
    errorMessage:     string | null
    executionTimeMs:  Duration
}
```

### 13.3 Monetary Rules

- All `Money` arithmetic is exact fixed-precision; rounding is explicit and venue-aware (per instrument `digits` / tick size).
- Multi-currency totals (e.g., a portfolio across USD/EUR/USDT accounts) are **never summed directly**; they require explicit FX conversion through a configured reference currency before aggregation.
- Commissions and swaps are always carried as `Money` on the `Trade`, never folded silently into `pnl`.

---

## 14. Plugin Architecture & Process Isolation

Connectors are packaged as self-contained plugins that execute in **their own OS process**, isolated from the host and from one another.

### 14.1 Plugin Manifest (`manifest.json`)

```json
{
  "pluginId": "com.bcl.connector.mt5",
  "name": "MetaTrader 5 Driver",
  "version": "1.0.0",
  "author": "Trading Systems Team",
  "entryComponent": "mt5_connector",
  "runtime": "process",                    // execution boundary: isolated OS process
  "ipcChannels": ["message_bus", "shared_memory_slab"],
  "supportedProtocols": ["REST", "IPC_SHARED_MEM"],
  "capabilities": {
    "supports_hedging": true,
    "supports_dom": true,
    "supports_bracket_orders": true
  }
}
```

### 14.2 Isolation & Hot-Swapping Workflow

1. **Process Isolation (mandatory)**: `ProcessSupervisor` launches each connector as a separate OS process with a constrained resource budget (heap, CPU, file descriptors). A connector crash, hang, or memory-exhaustion is contained: the supervisor observes the exit, collects the exit reason, and executes the recovery policy without affecting the host or other connectors.
2. **IPC Contract**: The host and connector communicate over the defined IPC channel (e.g., a versioned message bus for commands/events; a shared-memory slab for zero-copy market data handoff). All payloads crossing the boundary are validated against strict schemas.
3. **Failure Containment**: On process exit, the supervisor publishes `ConnectorCrashed`, quarantines the connector, and — per the circuit-breaker policy (§16) — restarts with exponential backoff or disables it permanently after max retries.
4. **Zero-Downtime Hot-Swapping**:
   - Step 1: Spawn the new plugin version in a fresh process.
   - Step 2: Transfer state / subscription list via the IPC channel.
   - Step 3: Atomically switch routing in `ConnectorManager` (publication barrier; in-flight commands drained).
   - Step 4: Gracefully terminate the old connector process.
5. **Versioning**: plugin manifests are schema-versioned; incompatible manifests are refused at load with a clear diagnostic.

---

## 15. Multi-Tiered Cache Architecture

To enable instant UI rendering and offline chart browsing, the BCL implements a 3-tier cache structure:

```
[Incoming Data Stream]
        │
        ▼
┌────────────────────────────────────────────────────────┐
│ Tier 1: L1 In-Memory Ring Buffer Cache                 │
│ (Allocation-minimizing SPSC buffers for Ticks & Quotes)│
└───────────────────────┬────────────────────────────────┘
                        │
                        ▼
┌────────────────────────────────────────────────────────┐
│ Tier 2: In-Memory Domain State Repository              │
│ (Immutable snapshots of Accounts/Positions/Orders)     │
└───────────────────────┬────────────────────────────────┘
                        │
                        ▼
┌────────────────────────────────────────────────────────┐
│ Tier 3: Persistent Disk Store (LMDB / SQLite / Parquet)│
│ (Historical Bars, Ticks, Trade Ledger; schema-versioned)│
└────────────────────────────────────────────────────────┘
```

Tier 3 stores are schema-versioned with migration paths; persisted caches must survive restarts and upgrade cleanly.

---

## 16. Error Recovery Architecture & Resiliency

### 16.1 Circuit Breaker Pattern

To prevent network spam during major broker outages, the ConnectionManager uses a 3-state Circuit Breaker:

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN : Failed Connects > 5
    OPEN --> HALF_OPEN : Backoff Timer Expires (e.g. 30s)
    HALF_OPEN --> CLOSED : Test Ping / Connect Success
    HALF_OPEN --> OPEN : Test Ping Failed
```

### 16.2 Exponential Backoff with Jitter

Reconnect delays follow exponential backoff with full random jitter to prevent server thundering herd problems:

$$\text{Delay} = \min\left(\text{MaxDelay}, \text{BaseDelay} \times 2^{\text{attempt}}\right) + \text{RandomJitter}(0, 1)$$

The same policy governs connector **process** restart in `ConnectorManager` (§14.2).

### 16.3 Credential Security

- Credentials are stored only in an OS-managed secure vault (keychain / secret manager), never on disk in plaintext.
- Tokens are scoped to the minimum required permission set and refreshed by `ConnectionManager`.
- All logs and metrics redact credentials, tokens, and passwords before persistence.

---

## 17. Broker Capability Architecture & UI Adaptation

The Platform UI queries `BrokerCapabilities` from `ConnectorManager` upon connection and dynamically adjusts interactive controls:

```
                  [Capability Detection Engine]
                                │
                 Evaluates Broker Capabilities
                                │
       ┌────────────────────────┼────────────────────────┐
       ▼                        ▼                        ▼
SupportsDOM = False      SupportsNetting = True   SupportsBracket = False
       │                        │                        │
       ▼                        ▼                        ▼
Hide DOM Ladder Tab      Switch UI to Netting     Hide SL/TP Bracket
in Drawer Panel          Position Display         Inputs in Quick Trade
```

---

## 18. Implementation Roadmap — Vertical Slice First

The build order is driven by **one end-to-end vertical slice** — a live MT5 feed reaching the chart and a live order returning to a tracked position — before any breadth. Every step ends in a demonstrable, testable increment.

### Phase 1 — Vertical Slice (MT5)

1. **Foundation & Contracts**: Universal domain models (§13), event taxonomy (§8), `IBrokerConnector` (§6), connection state machine (§7), `BclFacade`, and the IPC contract. Frozen early; everything depends on them.
2. **EventBus with priority + backpressure** (§8): typed channels, priority scheduler, bounded queues, slow-consumer policy. Tested with synthetic load before any connector exists.
3. **MT5 Connector (isolated process)** (§14): transport (via existing MT5 bridge) + translator + process supervisor; `ConnectionEstablished` flows to the bus.
4. **Tick Stream** (§11, §15): socket reader → ring buffer → cache → MarketDataManager fan-out; `TickReceived` reaches the host.
5. **Chart**: subscription manager, bar aggregation from ticks, UI rendering from Tier-2 snapshots. *First visible increment: live MT5 price on the chart.*
6. **Order**: ExecutionManager order validation, idempotency keys, order submission over IPC.
7. **Execution**: venue fill → `TradeExecuted`/`OrderFilled` events → trade recording.
8. **Position**: position open/update/close, floating & realized PnL in `Money`. *Slice complete: MT5 order → tracked position with correct PnL.*

**Exit criteria for Phase 1:** the full loop `MT5 → tick → chart → order → fill → position` works end-to-end with all 12 subsystems live, all tests green, and latency/backpressure benchmarks within budget.

### Phase 2 — Multi-Venue Expansion (additive via SDK)
- FIX 4.2 / 4.4 connector (QuickFIX-class gateway), Binance & Bybit WS/REST connectors, Interactive Brokers (IBKR TWS API).
- Each new connector reuses the proven SDK; Symbol Master proves its second real venue mapping.

### Phase 3 — Professional Data & Futures
- DXFeed & Rithmic high-speed tick connectors, cTrader Open API connector, TwelveData / Polygon.io market feeds.
- Advanced execution: SOR across multi-connected venues; synthetic cross-broker basket execution.

### Phase 4 — Portfolio & Multi-Currency
- Cross-currency portfolio normalization (FX conversion to reference currency), consolidated multi-account PnL.

> **Ordering rationale:** breadth (Phase 2+) is deferred until the vertical slice validates the *entire* contract stack end-to-end. Building connectors before the event bus, cache, and process boundary are proven multiplies risk and rework.

---

## 19. Best Practices & Low-Latency Performance Engineering

1. **Allocation-Minimizing Hot Paths**: Pre-allocate tick records in fixed-size ring buffers / shared-memory slabs; the per-tick path must avoid dynamic allocation and garbage-collector pressure regardless of implementation language.
2. **Immutable Value Types**: Domain objects (`Tick`, `Order`, `Position`) are immutable, enabling wait-free read access across render and execution threads.
3. **Interface Segregation**: Subscribers subscribe only to the event channels they require (`MarketDataChannel`, `ExecutionChannel`) and honor the priority/backpressure policy (§8).
4. **Bounded Queues Everywhere**: No unbounded buffers on any channel; overflow behavior is explicit per channel class (§8.3).
5. **Exact Monetary Arithmetic**: All money/prices are fixed-precision decimals; never binary floating point (§13.3).
6. **Log Masking**: Sensitive account credentials, API tokens, and passwords are automatically redacted before writing to any log or metric sink.
7. **Latency Budgets**: Define per-path latency budgets (tick→UI, order→ack, order→fill) and measure them with the metrics subsystem; the circuit breaker and `DEGRADED` state react to budget breach.

---

## 20. Potential Architectural Risks & Mitigation Strategies

| Risk ID | Risk Category | Risk Description | Impact | Mitigation Strategy |
| :--- | :--- | :--- | :--- | :--- |
| **RSK-01** | Allocation Contention | High-frequency tick bursts allocate on the render path. | High | SPSC ring buffers + shared-memory slab handoff; batch UI updates to 60 FPS `requestAnimationFrame` steps; allocation-minimizing hot path (§19). |
| **RSK-02** | Network Partition | Silent socket disconnection during open order execution. | Critical | Dual-heartbeat monitoring (5s ping) and auto-cancel unacknowledged orders on disconnect; idempotency keys prevent duplicate venue orders. |
| **RSK-03** | State Drift | Desynchronization between local state cache and broker server. | High | Periodic checksum audits every 30s; automated delta reconciliation (§12). |
| **RSK-04** | Out-of-Order Ticks | UDP/WebSocket tick arrival out of chronological sequence. | Medium | Bounded monotonic-sequence reorder buffer; drop stale ticks (`tick.seq < last_seq`). |
| **RSK-05** | Rate Limiting | Broker API rejects requests due to HTTP 429 rate-limit errors. | Medium | Token-bucket rate limiters inside each connector; queue-based retry with backoff. |
| **RSK-06** | Connector Process Failure | Third-party connector leaks memory, hangs, or crashes. | High | **Process isolation (§14)** with resource budgets; supervisor restarts with backoff; heap/CPU monitored in `Observability`. |
| **RSK-07** | Concurrency Deadlock | Deadlocks during concurrent order submission & cancellation. | Critical | No nested locks; lock-free queues and actor-style message queues for order execution; single-writer publication for state snapshots. |
| **RSK-08** | Vendor Breaking Changes | Broker updates API payload schemas unexpectedly. | Medium | Validate incoming vendor payloads against strict schemas in the Translator layer; schema-versioned plugin manifests. |
| **RSK-09** | Slow Consumer Backlog | A lagging subscriber stalls the event pipeline. | High | Per-subscriber quotas, coalesced snapshot demotion, and explicit per-channel overflow policies (§8.3). |
| **RSK-10** | Money Precision Error | Floating-point rounding corrupts PnL or balances. | High | Fixed-precision `Money`/`Price`/`Quantity` value types; explicit venue-aware rounding (§13.3). |

---

*End of Architecture Specification.*
