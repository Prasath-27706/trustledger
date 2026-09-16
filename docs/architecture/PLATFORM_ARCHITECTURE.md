# Platform Architecture Specification (Root Design Blueprint)

This document serves as the root architectural specification for the entire trading platform. It establishes the design patterns, subsystem boundaries, data contracts, communication constraints, and extension rules that govern all platform modules.

---

## 1. Platform Vision

The platform combines the highest standards of analysis, execution, and research to serve professional traders, quantitative analysts, and automated systems.

* **Mission**: Build a high-performance, developer-friendly, provider-agnostic trading workspace. It unifies order flow rendering, backtesting, live execution, and AI assistance into a modular architecture.
* **Scope**: 
  * High-fidelity multi-pane charting (Japanese candlesticks, footprints, and DOM ladders).
  * Broker integration wrappers supporting sandbox simulation and live routing.
  * Extensible plugin managers for third-party indicators, drawing tools, and widgets.
  * In-memory replay engines simulating past tick streams for research.
* **Non-Goals**: 
  * Running high-frequency execution algorithms directly in the browser thread.
  * Becoming a direct clearing broker.
  * Supporting third-party plugins without sandboxing permissions.
* **Engineering Philosophy**: "Fidelity first, absolute decoupling, single source of truth, and strict module boundaries."

---

## 2. High-Level System Architecture

The platform uses a layered architecture, strictly separating core engine computations from presentation and connection layers.

```
       +-----------------------------------------------+
       |               User Interface (UI)             |
       +-----------------------------------------------+
           ↓ (Read State / Bind Events)
       +-----------------------------------------------+
       |             Platform Engines Layer            |
       |  (MarketData, Trading, Replay, Chart, etc.)  |
       +-----------------------------------------------+
           ↑ (Unidirectional Updates)
       +-----------------------------------------------+
       |           Platform Event Bus (Pub/Sub)        |
       +-----------------------------------------------+
           ↑ (Normalized Streams)
       +-----------------------------------------------+
       |                Normalizer Layer               |
       +-----------------------------------------------+
           ↑
       +-----------------------------------------------+
       |         External Providers (Brokers/Feeds)    |
       +-----------------------------------------------+
```

* **Application Container**: Renders the frame, manages native system windows, and delegates startup arguments.
* **Core Services**: Core utilities (Loggers, Auth, Crypto, Event Bus).
* **Platform Engines**: State-holding computation engines executing domain logic.
* **Plugins**: Dynamic code extensions loaded in isolated execution contexts.
* **External Providers**: APIs, WebSockets, or file readers translating external connections to the platform.

---

## 3. Core Platform Engines

Platform processes are split into isolated, single-responsibility Engines.

* **MarketDataEngine**: Manages historical tick/bar caches and real-time subscription tables.
* **ChartEngine**: Coordinates viewport coordinates, coordinate conversions, and canvas rendering loops.
* **TradingEngine**: Validates risk parameters, computes account metrics, tracks order lifecycle, and forwards commands.
* **ReplayEngine**: Controls playback states (play, pause, step, speed) for historical simulations.
* **StrategyEngine**: Sandboxes, runs, and gathers benchmarks for automated strategies.
* **IndicatorEngine / DrawingEngine**: Manages registration, serialization, and compilation of indicators and drawing components.
* **WorkspaceEngine**: Manages workspace templates, monitors arrangement, and handles crash recovery states.
* **PluginEngine**: Handles discovery, authorization, sandboxing, and resource allocation for plugins.
* **NotificationEngine**: Dispatches trade fills, risk alerts, and system notices.
* **SettingsEngine / PersistenceEngine**: Handles configurations caching, layout serialization, and database writes.
* **RiskEngine**: Evaluates limits (drawdowns, margin, max lot sizes) before order execution.
* **BrokerEngine**: An abstract broker router that forwards orders to MT5, OANDA, IBKR, etc.
* **AIEngine**: Handles contextual generation of trade journals, patterns explanations, and code drafting.

Engines communicate **exclusively** via the platform-wide Event Bus.

---

## 4. Application State Management

The application state is partitioned into strictly owned domains:

* **Global State** (*App Container*): Active workspace file, login status, connection states.
* **Workspace State** (*WorkspaceEngine*): Active layouts, monitor bounds, window hierarchies.
* **Chart State** (*ChartEngine*): Viewport boundaries, active symbol, timeframe, indicators, drawings.
* **Trading State** (*TradingEngine*): Account balance, margin, positions list, pending orders cache.
* **Replay State** (*ReplayEngine*): Playback index, speed, start/end boundaries, active status.
* **User Preferences** (*SettingsEngine*): Hotkeys, chart themes, broker defaults.
* **Plugin State** (*PluginEngine*): Loaded instances, memory budgets, permission scopes.

---

## 5. Event Architecture

The platform event system acts as the unidirectional messaging backbone. Direct method invocations between subsystems are forbidden.

### Core Event Families
1. **Market Events**: `MARKET_TICK`, `MARKET_QUOTE`, `MARKET_BAR_NEW`, `MARKET_BAR_UPDATE`.
2. **Chart Events**: `CHART_VIEWPORT_CHANGED`, `CHART_SYMBOL_SWITCHED`, `CHART_TIMEFRAME_SWITCHED`.
3. **Workspace Events**: `WORKSPACE_WINDOW_DOCKED`, `WORKSPACE_LAYOUT_SAVED`, `WORKSPACE_CRASH_RECOVERED`.
4. **Trading Events**: `ORDER_SUBMITTED`, `ORDER_FILLED`, `ORDER_CANCELLED`, `POSITION_CLOSED`.
5. **Replay Events**: `REPLAY_PLAY`, `REPLAY_PAUSE`, `REPLAY_STEP_FORWARD`, `REPLAY_RESET`.
6. **AI Events**: `AI_ANNOTATION_READY`, `AI_JOURNAL_DRAFTED`.
7. **Plugin Events**: `PLUGIN_LOADED`, `PLUGIN_UNLOADED`, `PLUGIN_EXCEPTION`.
8. **Lifecycle Events**: `PLATFORM_BOOTSTRAP`, `PLATFORM_SHUTDOWN`, `BROKER_CONNECTED`.

---

## 6. Module Communication Rules

To prevent spaghetti dependencies, communication must conform to these constraints:

* **Allowed**:
  * `Engine` → publishes to → `Event Bus`
  * `Event Bus` → dispatches to → `Engine / Renderer`
  * `UI / Renderer` → dispatches event to → `Event Bus`
* **Forbidden**:
  * `Renderer` → directly invokes → `Broker` (must dispatch `ORDER_SUBMIT_REQUEST` event)
  * `Chart` → directly reads/writes → `Database` (must query `PersistenceEngine` event hooks)
  * `UI` → directly interacts with → `Provider` (must request updates via `MarketDataEngine`)

---

## 7. Platform Lifecycle

### Startup Sequence
```
  [Application Start]
         ↓
  Load Configurations (SettingsEngine)
         ↓
  Load Active Workspace (WorkspaceEngine)
         ↓
  Initialize Core Engines (MarketData, Trading, Chart, etc.)
         ↓
  Initialize Connection Providers
         ↓
  Authenticate Broker Session (BrokerEngine)
         ↓
  Restore Layouts & Charts (ChartEngine)
         ↓
  Subscribe to Instrument Feeds (MarketDataEngine)
         ↓
  [Application Ready]
```

### Shutdown Sequence
1. Publish `PLATFORM_SHUTDOWN_REQUEST`.
2. Suspend live broker execution threads.
3. Save active layout state, drawings, indicators, and preferences.
4. Flush write buffers to local DB/CSV caches.
5. Unload plugins.
6. Disconnect broker sockets and terminate processes.

---

## 8. Workspace Architecture

The workspace layout is persisted as a JSON configuration tree:
* **Layouts**: Docking arrangement, pane ratios, panel positions.
* **Docking Panels**: Absolutely styled grids supporting split-screen layouts.
* **Crash Recovery**: Auto-saves a backup layout configuration every 60 seconds. If an unhandled crash is detected at startup, the layout manager loads the backup state.

---

## 9. Plugin Architecture

Plugins are executed within sandboxed contexts:
* **Discovery**: Scans the designated `/plugins` directory.
* **Registration**: Registers hooks (e.g. pre-render canvas callbacks, market events subscriptions).
* **Permissions**: Access to network, storage, and file writing must be requested inside the plugin manifest.
* **Isolation**: Javascript plugins run in `WebWorkers` or sandboxed frames, preventing them from modifying core platform code.

---

## 10. Broker Architecture

Brokers are abstract interfaces decoupled from charting logic:
* **Unified Interface**: Connects, fetches equity, submits limit/market orders, and monitors position updates.
* **No Direct Connection**: The `ChartEngine` reads only from the `TradingEngine` positions model. It never queries the active broker wrapper directly.

---

## 11. AI Architecture

The `AIEngine` acts as an assistant component reading purely from platform APIs:
* **APIs Ingestion**: Consumes canonical models, trade metrics, and drawing JSON configurations.
* **Modularity**: It is decoupled from renderers; AI annotations are drawn as standard `Drawing` items.

---

## 12. Persistence Architecture

Persistence is decoupled from platform execution:
* **Settings/Layouts**: Stored in a lightweight local JSON database.
* **Market Data**: Tick caches are stored in Parquet or flat binary format. OHLC candle aggregates use CSV files.
* **Logs & Journal**: Standard SQLite database.

---

## 13. Security Architecture

Enforces local data encryption:
* **API Credentials**: Keys (e.g. TwelveData) and broker credentials must be encrypted using AES-256 before writing to disk.
* **Plugin Isolation**: Restricts raw network calls from untrusted plugins.

---

## 14. Performance Architecture

Defines strict resource budgets:
* **Startup time**: Must load in under 1.5 seconds.
* **Memory budget**: Maximum 400MB base RAM consumption.
* **Frame budget**: Chart drawing operations must execute in under 4 milliseconds per frame to maintain a smooth 144Hz/60Hz refresh rate.
* **Virtualization**: Visible arrays are sliced using binary search algorithms on timestamps.

---

## 15. Platform Extension Strategy

New features (e.g. Options chain, portfolio analytics, machine learning strategies) are integrated without changing core systems:
* Create a dedicated sub-engine (e.g. `OptionsEngine`).
* Register it with the event bus.
* Subscribe to `MARKET_TICK` and `BOOK_UPDATE` events.
* Render UI widgets as decoupled layouts managed by the `WorkspaceEngine`.

---

## 16. Architecture Principles

1. **Single Responsibility**: Subsystems own distinct capabilities.
2. **Open/Closed**: Features are extended via plugins, not modifications.
3. **Dependency Injection**: Engines receive event buses and databases via constructors.
4. **SOLID & Clean Architecture**: Clean interfaces separating core logic from side effects.

---

## 17. Documentation Relationships

The relationships between documentation and code follow a strict hierarchy:

```
                  docs/architecture/PLATFORM_ARCHITECTURE.md (Root Blueprint)
                                      ↓
      docs/architecture/MARKET_DATA_ARCHITECTURE.md (Provider Decoupling Spec)
                                      ↓
      docs/architecture/CHART_ENGINE_ARCHITECTURE.md (Visualization Framework Spec)
                                      ↓
      Implementation Documents (Guides / Technical Specs)
                                      ↓
      Source Code (Python FastAPI Backend / JS Canvas Frontend)
```

---

## 18. Implementation Strategy

To minimize technical debt and ensure correctness, the core platform engines must be implemented in the following order:

```
Phase 1: Event Bus & Core Services
      ↓
Phase 2: MarketDataEngine & Normalizers
      ↓
Phase 3: ChartEngine & Viewport Transforms
      ↓
Phase 4: TradingEngine & Broker Abstractions
      ↓
Phase 5: StrategyEngine & Replay playback
```

1. **Phase 1: Event Bus & Core Services**: Establishes the decoupled communications layer.
2. **Phase 2: MarketDataEngine & Normalizers**: Establishes data mapping pipelines before rendering.
3. **Phase 3: ChartEngine & Viewport**: Visualizes the normalized data.
4. **Phase 4: TradingEngine & Broker Abstractions**: Connects charts to real/simulated execution.
5. **Phase 5: StrategyEngine & Replay**: Builds advanced analysis features on top of verified components.

---

## 19. Architectural Governance

Any future feature PR or design change must answer these questions:
1. Which architecture document does it follow?
2. Which platform subsystems are affected?
3. Does it introduce technical debt (e.g. bypasses event bus)?
4. Does it violate dependency rules (e.g. UI directly querying database)?
5. Is it backward compatible?
6. Does it preserve modularity (e.g. written as an engine plugin)?
7. Does it require architecture documentation updates?
