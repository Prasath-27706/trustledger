# PHASE 10 — Backtesting Engine Architecture

**Date:** 2026-08-27
**Revision:** 2 (incorporating 8 architectural revisions)
**Status:** DESIGN — awaiting approval before implementation
**Scope:** Reusable, extensible, causally-safe algorithmic backtesting platform

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Design Principles](#2-design-principles)
   - 2.1 [Non-Negotiable Rules](#21-non-negotiable-rules)
   - 2.2 [Decision Timing Model](#22-decision-timing-model)
   - 2.3 [Architectural Patterns](#23-architectural-patterns)
3. [Architecture Overview](#3-architecture-overview)
4. [Module 1: DataEngine](#4-module-1-dataengine)
5. [Module 2: ReplayCore](#5-module-2-replaycore)
6. [Module 3: StrategyLayer](#6-module-3-strategylayer)
7. [Module 4: ExecutionSimulator](#7-module-4-executionsimulator)
8. [Module 5: PortfolioRiskEngine](#8-module-5-portfolioriskengine)
9. [Module 6: TrustLedgerIntegration](#9-module-6-trustledgerintegration)
10. [Module 7: OptimizationEngine](#10-module-7-optimizationengine)
11. [Module 8: AnalyticsEngine](#11-module-8-analyticsengine)
12. [Module 9: VisualizationEngine](#12-module-9-visualizationengine)
13. [Event Lifecycle & Data Flow](#13-event-lifecycle--data-flow)
14. [Order Lifecycle](#14-order-lifecycle)
15. [Causality & Lookahead Prevention](#15-causality--lookahead-prevention)
16. [Walk-Forward Methodology](#16-walk-forward-methodology)
17. [Storage & Report Format](#17-storage--report-format)
    - 17.5 [Experiment Manifest & Reproducibility](#175-experiment-manifest--reproducibility)
18. [Testing Strategy](#18-testing-strategy)
19. [MT5 Validation Boundary](#19-mt5-validation-boundary)
20. [Existing Component Reuse](#20-existing-component-reuse)
21. [Phased Implementation Plan](#21-phased-implementation-plan)
22. [Architecture Consistency Gate](#22-architecture-consistency-gate)

---

## 1. Executive Summary

This document specifies a first-class quantitative backtesting and research
environment inside TrustLedger. The system is designed as the PRIMARY research
engine, with MT5 Strategy Tester serving only as a secondary validation layer.

**Core design goals:**
- Causal safety: strategies see only information available at the current replay timestamp
- Generic strategy interface: TopBottomEA is one implementation, not the architecture
- Extensible: new strategies, execution models, and analytics without engine rewrites
- Optimizable: parameter sweeps, walk-forward, train/val/test separation
- TrustLedger-native: predictions available as an independent feature/filter layer
- Reproducible: deterministic runs, versioned configurations, audit-friendly

**Key architectural decision:** The backtester owns the data pipeline, replay loop,
execution simulation, and analytics. TrustLedger predictions are injected as a
feature provider — strategies consume them through a `PredictionProvider` interface,
not through direct model calls.

---

## 2. Design Principles

### 2.1 Non-Negotiable Rules

1. **One replay loop.** There is exactly one chronological market replay path.
   No strategy, optimizer, or analytics module may iterate bars independently.

2. **One fill function.** `ExecutionSimulator.fill()` is the single enforcement
   point for all order execution. No strategy may bypass it.

3. **One state object.** `ReplayState` is the single source of truth for cursor
   position, current bar, and open positions during replay.

4. **No lookahead.** At replay time T, strategy/model inputs depend only on
   data available through T. This is enforced structurally, not by convention.

5. **No production coupling.** Backtest code never imports from production
   trading code. Production models and APIs remain untouched.

6. **Separation of concerns.** Data, replay, strategy, execution, portfolio,
   analytics, and visualization are independent modules with defined interfaces.

### 2.2 Decision Timing Model

The engine supports three decision timing modes. The first canonical research
experiment uses **BAR_CLOSE** explicitly.

| Mode | Decision Point | Indicator Data | Fill Price | Determinism |
|------|---------------|----------------|------------|-------------|
| **BAR_CLOSE** | After bar T closes | data[0..T] fully formed | Bar T+1 open | Fully deterministic |
| INTRABAR | During bar T formation | data[0..T] partial (current bar forming) | Current tick price | Depends on tick generation |
| TICK | On each tick within bar T | data[0..T-1] + current tick | Current tick price | Depends on tick data |

#### BAR_CLOSE (Canonical Research Mode)

This is the default and ONLY mode for the first canonical TrustLedger research
experiment. It is intentionally chosen for deterministic, reproducible, and
causally clean experimentation.

**Causal sequence in BAR_CLOSE mode:**

```
Bar T closes (fully formed, all OHLCV values finalized)
    │
    ▼
Strategy calculates indicators using data ≤ T  (data[0..T])
    │
    ▼
TrustLedger prediction generated using data ≤ T  (data[0..T])
    │
    ▼
Strategy generates candidate order(s)
    │
    ▼
TrustLedger SignalFilter accepts/rejects candidate order
    │
    ▼
ExecutionSimulator receives the accepted order
    │
    ▼
Market order fills at Bar T+1 open
```

**Important distinction from original MQL5 TopBottomEA:**

The original TopBottomEA (Phase 9 audit) uses `OnTick()` with shift-0
indicators (`iBands(0,1,20,2.0,0,0,1,0)` and `iWPR(0,1,Volatility,0)`),
meaning it can make decisions while the current candle is still forming.
This is INTRABAR behavior.

- **Phase 10 BAR_CLOSE mode** = canonical research mode (deterministic,
  reproducible, causally clean). This is NOT an exact reproduction of the
  original MQL5 timing.
- **Original MQL5 tick/intrabar behavior** = future fidelity mode
  (requires tick data or generated ticks for faithful replication).
- **INTRABAR/TICK support** can be implemented later after the canonical
  BAR_CLOSE engine is validated. Do NOT implement TICK/INTRABAR now.

### 2.3 Architectural Patterns

| Pattern | Where Applied | Purpose |
|---------|--------------|---------|
| Strategy Pattern | `Strategy.on_data()` | Strategies are interchangeable |
| Observer Pattern | `ReplayState` subscribers | UI/analytics decoupled from engine |
| Template Method | `BacktestRunner.run()` | Fixed loop, customizable strategy |
| Facade Pattern | `PortfolioView` | Read-only account view for strategies |
| Provider Pattern | `PredictionProvider` | TrustLedger injected, not coupled |
| Pure Functions | `ExecutionSimulator` | Unit-testable in isolation |
| Configuration Object | `BacktestConfig`, `ExperimentManifest` | Reproducible runs |

---

## 3. Architecture Overview

### 3.1 High-Level Module Map

```
┌─────────────────────────────────────────────────────────────────┐
│                    BacktestConfig (frozen)                       │
│  symbol, timeframe, date_range, account, strategy_params,       │
│  execution_params, optimization_params                          │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     BacktestRunner                              │
│  owns: DataEngine, ReplayCore, ExecutionSimulator,             │
│        PortfolioRiskEngine, AnalyticsEngine                     │
│  drives: the ONE replay loop                                    │
└─────────────────────────────────────────────────────────────────┘
        │           │            │            │           │
        ▼           ▼            ▼            ▼           ▼
   ┌─────────┐ ┌─────────┐ ┌──────────┐ ┌─────────┐ ┌─────────┐
   │  Data   │ │ Replay  │ │Execution │ │Portfolio│ │Analytics│
   │ Engine  │ │  Core   │ │ Simulator│ │  Risk   │ │ Engine  │
   └─────────┘ └─────────┘ └──────────┘ └─────────┘ └─────────┘
        │           │            │            │           │
        ▼           ▼            ▼            ▼           ▼
   ┌─────────────────────────────────────────────────────────────┐
   │              TrustLedger Integration Layer                   │
   │  PredictionProvider, SignalFilter, ComparisonEngine          │
   └─────────────────────────────────────────────────────────────┘
                              │
                              ▼
   ┌─────────────────────────────────────────────────────────────┐
   │              OptimizationEngine                             │
   │  GridSearch, RandomSearch, WalkForward, ParameterSweep      │
   └─────────────────────────────────────────────────────────────┘
                              │
                              ▼
   ┌─────────────────────────────────────────────────────────────┐
   │              VisualizationEngine                            │
   │  ReportGenerator, ChartRenderer, Dashboard                  │
   └─────────────────────────────────────────────────────────────┘
```

### 3.2 Module Dependency Rules

```
DataEngine        → (no internal deps)
ReplayCore        → DataEngine (reads bars)
ExecutionSimulator→ (no internal deps, pure functions)
PortfolioRisk     → ExecutionSimulator (applies fills)
StrategyLayer     → ReplayCore (reads state), TrustLedger (reads predictions)
TrustLedger       → DataEngine (reads features), Models (loads weights)
OptimizationEngine→ BacktestRunner (orchestrates runs)
AnalyticsEngine   → BacktestRunner results (computes metrics)
VisualizationEngine→ AnalyticsEngine results (renders charts)
```

**Forbidden dependencies:**
- Strategy → ExecutionSimulator (strategies emit Orders, not Fills)
- Analytics → ReplayCore (analytics post-processes results, not live state)
- TrustLedger → Strategy (predictions are independent of strategy)
- Any module → Production code (`layer3_regime/multi_tf_edl.py` is research-only)

---

## 4. Module 1: DataEngine

**Purpose:** Load, validate, and serve historical OHLCV/multi-timeframe data with
strict timestamp handling, gap detection, and future-data protection.

### 4.1 Interface Design

```python
@dataclass(frozen=True)
class DataRange:
    """Immutable time range specification."""
    start: datetime
    end: datetime

@dataclass(frozen=True)
class BarSeries:
    """Validated, gap-detected, immutable bar series."""
    symbol: str
    timeframe: str
    bars: Tuple[OHLCVBar, ...]          # immutable sequence
    gaps: List[Tuple[datetime, datetime]] # detected session gaps
    metadata: Dict[str, Any]             # source, row_count, date_range

class DataEngine:
    """Load, validate, and serve historical data."""

    def load(self, symbol: str, timeframe: str,
             date_range: Optional[DataRange] = None) -> BarSeries:
        """Load bars from disk/CSV with validation."""
        ...

    def load_multi_tf(self, symbol: str,
                      timeframes: List[str],
                      date_range: Optional[DataRange] = None) -> Dict[str, BarSeries]:
        """Load multiple timeframes, aligned to common date range."""
        ...

    def validate(self, series: BarSeries) -> DataValidationReport:
        """Check OHLC consistency, gaps, duplicates, flat candles."""
        ...

    def detect_gaps(self, series: BarSeries,
                    threshold_seconds: int = 120) -> List[GapInfo]:
        """Identify session boundaries and missing bars."""
        ...

    def get_subseries(self, series: BarSeries,
                      start: datetime, end: datetime) -> BarSeries:
        """Extract a sub-range without copying underlying data (view)."""
        ...
```

### 4.2 Data Validation Rules

| Check | Description | Action |
|-------|-------------|--------|
| OHLC consistency | high >= max(open,close), low <= min(open,close) | Reject bar, log warning |
| Duplicate timestamps | Two bars with same timestamp | Keep first, discard second |
| Flat candles | high == low (ATR collapse) | Flag with `is_flat=True` |
| Negative prices | Any price <= 0 | Reject bar |
| Timestamp order | Monotonically increasing | Enforce via sort |
| Session gaps | Gap > threshold_seconds | Record in `gaps` list |
| Future data | Bar timestamp > current time | Reject (never in backtest) |

### 4.3 Data Source Abstraction

```python
class DataSource(ABC):
    """Abstract data provider."""

    @abstractmethod
    def read_bars(self, symbol: str, timeframe: str,
                  start: datetime, end: datetime) -> List[OHLCVBar]:
        ...

class CSVDataSource(DataSource):
    """Read from multi_tf CSV files."""
    ...

class ParquetDataSource(DataSource):
    """Read from Parquet files (for tick data)."""
    ...

class MT5BridgeDataSource(DataSource):
    """Read from MT5 bridge HTTP API (for validation only)."""
    ...
```

### 4.4 Existing Component Reuse

- **`core/storage.py` → `HistoricalBarStorage`**: JSON-based bar storage.
  Reuse for persistence; add CSV/Parquet readers for the multi_tf data.
- **`state/replay_state.py` → `OHLCVBar`**: Already defined. Use as-is.
- **`scripts/generate_multi_tf_data.py`**: Gap-aware resampling pipeline.
  Move validated logic into `DataEngine.validate()`.

---

## 5. Module 2: ReplayCore

**Purpose:** Deterministic chronological market replay. The ONE stepping engine
that all strategies and analytics drive through.

### 5.1 Interface Design

```python
@dataclass
class ReplayCursor:
    """Current position in the replay timeline."""
    bar_index: int
    bar: OHLCVBar
    timestamp: datetime
    is_complete: bool              # True if bar is finalized (not forming)

class ReplayCore:
    """The single stepping engine for all backtesting modes."""

    def __init__(self, data: BarSeries, config: ReplayConfig):
        self._data = data
        self._config = config
        self._cursor = ReplayCursor(bar_index=-1, bar=None,
                                     timestamp=min, is_complete=False)
        self._position_manager = PositionManager()

    @property
    def cursor(self) -> ReplayCursor:
        """Current replay position (read-only)."""
        return self._cursor

    @property
    def positions(self) -> PositionManager:
        """Open position manager."""
        return self._position_manager

    def step_forward(self) -> Optional[OHLCVBar]:
        """Advance to next bar. Returns bar if successful, None if at end."""
        ...

    def step_backward(self) -> Optional[OHLCVBar]:
        """Revert to previous bar (for manual replay undo)."""
        ...

    def jump_to(self, target: datetime) -> Optional[OHLCVBar]:
        """Jump to specific timestamp. Must complete evaluation before returning."""
        ...

    # peek_next() intentionally NOT on public interface
    # Used only internally by ExecutionSimulator (via next_bar parameter)
    # Strategy/Signal/Analytics never access future bars through ReplayCore

    def peek_history(self, n_bars: int) -> List[OHLCVBar]:
        """Look back at last n bars (for indicator computation)."""
        ...

    def is_at_end(self) -> bool:
        """True if no more bars to advance."""
        ...
```

### 5.2 Causality Enforcement

The `ReplayCore` enforces causality through its cursor model:

```
At bar_index = T:
  - cursor.bar = data[T]           (current bar, fully revealed)
  - peek_next() = data[T+1]       (INTERNAL ONLY: used by ExecutionSimulator)
  - peek_history(n) = data[T-n:T] (past bars, available for indicators)
  - NO ACCESS to data[T+2], data[T+3], ...  (future, structurally blocked)
```

**Strategy receives:** `ReplayView` — a read-only facade over `ReplayCore`.
`ReplayView` has NO reference to `peek_next()`. It exposes only:

```python
class ReplayView:
    """Read-only view of replay state for strategies.

    FUTURE DATA IS NOT ACCESSIBLE: This facade deliberately omits peek_next().
    Strategies may only read data[T] and earlier. peek_next() is used
    exclusively by ExecutionSimulator (received as an explicit parameter,
    not via this view).
    """

    def __init__(self, core: ReplayCore):
        self._core = core

    @property
    def current_bar(self) -> OHLCVBar:
        return self._core.cursor.bar

    @property
    def current_time(self) -> datetime:
        return self._core.cursor.timestamp

    @property
    def positions(self) -> ReadOnlyPositionManager:
        return self._core.positions.as_readonly()

    def history(self, n: int) -> List[OHLCVBar]:
        return self._core.peek_history(n)

    def indicator(self, name: str, **params) -> float:
        """Compute indicator value from history (pre-built indicators)."""
        ...

    # NO peek_next() — strategy never sees future bars
    # NO raw bar access — strategy cannot bypass the facade
```

### 5.3 Determinism Guarantee

- All timestamps come from bar data, never from wall clock
- `jump_to()` rebuilds state from scratch (binary search + full evaluation)
- `step_forward()` uses incremental updates (never full rebuild)
- No random state unless explicitly seeded (e.g., random tick generation)
- Same config + same data = same result, always

### 5.4 Existing Component Reuse

- **`engine/replay_engine.py` → `ReplayEngine`**: Already implements stepping,
  fill, SL/TP, pending orders, swap, equity tracking. **Refactor into ReplayCore**
  by extracting the Strategy/UI-specific concerns (MechanismChain, blocked_ledger)
  into separate layers.
- **`engine/replay_engine.py` → `Position`, `ClosedTrade`, `PendingOrder`**:
  Reuse as-is.
- **`engine/fill_simulation.py`**: Already pure functions. Reuse directly.
- **`engine/tick_generator.py`**: Already implements OHLC control ticks.
  Reuse for intrabar fill mode.
- **`state/replay_state.py` → `ReplayState`**: Already defined.
  Adapt to add `ReplayCursor` semantics.

---

## 6. Module 3: StrategyLayer

**Purpose:** Generic strategy interface. TopBottomEA is ONE implementation.
The architecture must support future strategies without rewriting the engine.

### 6.1 Strategy Interface

```python
class Strategy(ABC):
    """Base class for all strategies. Users implement on_data()."""

    name: str = "unnamed"

    @abstractmethod
    def on_data(self, view: ReplayView, portfolio: PortfolioView) -> List[Order]:
        """Called once per bar. Returns orders to execute.

        Args:
            view: Read-only replay state (current bar, history, positions)
            portfolio: Read-only account state (balance, equity, margin)

        Returns:
            List of Order objects (market/limit/stop)
        """
        ...

    def on_start(self, view: ReplayView, data: BarSeries) -> None:
        """Called once before replay begins. Initialize indicators, buffers."""
        ...

    def on_stop(self) -> None:
        """Called once after replay ends. Cleanup resources."""
        ...

    def on_trade_closed(self, trade: ClosedTrade) -> None:
        """Called when a position is closed. Optional hook for adaptation."""
        ...
```

### 6.2 Strategy Config

```python
@dataclass(frozen=True)
class StrategyConfig:
    """Immutable strategy configuration for reproducibility."""
    strategy_class: str              # fully qualified class name
    params: Dict[str, Any]           # strategy-specific parameters
    prediction_provider: Optional[str] = None  # TrustLedger provider ID
    prediction_threshold: Optional[float] = None
```

### 6.3 TopBottomEA Strategy Implementation

```python
class TopBottomStrategy(Strategy):
    """TopBottomEA translated to Python."""

    name = "TopBottomEA"

    def __init__(self, volatility: int = 110, stop_loss: int = 800,
                 take_profit: int = 300, max_spread: float = 50.0,
                 magic: int = 888999):
        self.volatility = volatility
        self.stop_loss = stop_loss
        self.take_profit = take_profit
        self.max_spread = max_spread
        self.magic = magic
        self._bb_upper = None
        self._bb_lower = None
        self._wpr = None

    def on_start(self, view: ReplayView, data: BarSeries) -> None:
        """Initialize BB and WPR indicators."""
        # Pre-compute indicator buffers from historical data
        ...

    def on_data(self, view: ReplayView, portfolio: PortfolioView) -> List[Order]:
        """Replicate TopBottomEA entry/exit logic."""
        bar = view.current_bar

        # Update indicators
        self._update_indicators(bar, view.history(30))

        # Entry conditions
        orders = []
        if self._check_spread(bar):
            if self._check_bb_squeeze():
                if self._check_wpr_oversold():
                    orders.append(Order(side="BUY", size=portfolio.calc_lots(...)))
                elif self._check_wpr_overbought():
                    orders.append(Order(side="SELL", size=portfolio.calc_lots(...)))

        return orders
```

### 6.4 Strategy Discovery

```python
class StrategyRegistry:
    """Registry of available strategies."""

    _strategies: Dict[str, Type[Strategy]] = {}

    @classmethod
    def register(cls, strategy_class: Type[Strategy]):
        cls._strategies[strategy_class.name] = strategy_class

    @classmethod
    def get(cls, name: str) -> Type[Strategy]:
        return cls._strategies[name]

    @classmethod
    def list_all(cls) -> List[str]:
        return list(cls._strategies.keys())
```

### 6.5 Existing Component Reuse

- **`engine/algo_backtest_runner.py` → `Strategy` ABC**: Already defined with
  `on_data(bar, portfolio) -> List[Order]`. Adapt to use `ReplayView` instead
  of raw `OHLCVBar`.
- **`engine/algo_backtest_runner.py` → `Portfolio`**: Already provides read-only
  facade. Rename to `PortfolioView`, extend with margin/exposure.
- **`engine/algo_backtest_runner.py` → `SMAStrategy`**: Reference implementation.
  Keep as example.

---

## 7. Module 4: ExecutionSimulator

**Purpose:** Simulate realistic order execution. Supports bid/ask, spread,
slippage, commission, swap, market/limit/stop orders.

### 7.1 Interface Design

```python
@dataclass(frozen=True)
class ExecutionConfig:
    """Per-symbol execution parameters."""
    symbol: str
    point: float = 0.0001
    spread_points: float = 0.0
    commission_per_lot: float = 0.0
    commission_apply_on: str = "both"  # "open"|"close"|"both"
    swap_long_points: float = 0.0
    swap_short_points: float = 0.0
    lot_size: float = 100000
    leverage: float = 100.0
    min_lot: float = 0.01
    max_lot: float = 100.0
    lot_step: float = 0.01
    slippage_model: Optional[Callable] = None

class ExecutionSimulator:
    """Stateless execution simulator. All methods are pure functions.

    NOTE ON FUTURE DATA ACCESS:
    This is the ONLY component that receives next_bar (data[T+1]).
    It receives it as an explicit parameter from BacktestRunner, NOT
    through ReplayView. This is structural enforcement:
      - ReplayView has no peek_next()
      - Strategy/Signal/Analytics never see next_bar
      - BacktestRunner passes next_bar only to ExecutionSimulator.fill_market()
    """

    def __init__(self, config: ExecutionConfig):
        self.config = config

    def fill_market(self, order: Order, bar: OHLCVBar,
                    next_bar: OHLCVBar) -> Fill:
        """Fill market order at next bar's open with spread/slippage.

        Args:
            order: The order to fill
            bar: Current bar (for context/spread calculation)
            next_bar: Next bar (T+1) — ONLY source of future data in the system
        """
        ...

    def fill_limit(self, order: Order, bar: OHLCVBar) -> Optional[Fill]:
        """Fill limit order if price reached within bar."""
        ...

    def fill_stop(self, order: Order, bar: OHLCVBar) -> Optional[Fill]:
        """Fill stop order if price triggered within bar."""
        ...

    def resolve_sl_tp(self, position: Position, bar: OHLCVBar
                      ) -> Optional[Tuple[str, float]]:
        """Check if SL/TP hit within bar. Returns (reason, price) or None."""
        ...

    def apply_spread(self, mid_price: float, side: str) -> float:
        """Return bid or ask from mid price."""
        if side == "BUY":
            return mid_price + self.config.spread_points * self.config.point / 2
        else:
            return mid_price - self.config.spread_points * self.config.point / 2

    def apply_slippage(self, price: float, side: str, size: float) -> float:
        """Apply slippage model if configured."""
        if self.config.slippage_model:
            return self.config.slippage_model(price, side, size)
        return price

    def calc_commission(self, lots: float, event: str) -> float:
        """Calculate commission for open/close event."""
        ...

    def calc_swap(self, position: Position, bars_held: int) -> float:
        """Calculate swap for overnight position."""
        ...

    def calc_margin(self, lots: float) -> float:
        """Calculate required margin."""
        return lots * self.config.lot_size / self.config.leverage
```

### 7.2 Fill Model Details

| Order Type | Fill Price | Timing |
|-----------|------------|--------|
| Market | next_bar.open ± spread ± slippage | Bar N decision → Bar N+1 fill |
| Buy Limit | limit_price (or better) | Within bar (intrabar) |
| Sell Limit | limit_price (or better) | Within bar (intrabar) |
| Buy Stop | trigger_price + slippage | Within bar (intrabar) |
| Sell Stop | trigger_price - slippage | Within bar (intrabar) |
| SL (long) | sl_price - slippage | Within bar, conservative (stop-first) |
| TP (long) | tp_price (or better) | Within bar, after SL check |
| SL (short) | sl_price + slippage | Within bar, conservative |
| TP (short) | tp_price (or better) | Within bar, after SL check |

### 7.3 Conservative Stop-First Convention

When both SL and TP are crossed within a single bar:
- **SL fills first** (worst case for the trader)
- This prevents optimistic bias in backtest results
- Enforced in `resolve_sl_tp()` — SL checked before TP

### 7.4 Existing Component Reuse

- **`engine/fill_simulation.py`**: Already implements `simulate_fill()`,
  `resolve_position_exit()`, `resolve_pending_trigger()`. **Reuse directly.**
- **`engine/account_config.py` → `AccountConfig`**: Already has spread,
  commission, swap, margin. **Reuse as ExecutionConfig.**
- **`engine/tick_generator.py` → `control_ticks()`**: Already generates
  OHLC control ticks for intrabar fills. **Reuse directly.**

---

## 8. Module 5: PortfolioRiskEngine

**Purpose:** Position sizing, risk management, exposure tracking, drawdown
monitoring, and multi-position support.

### 8.1 Interface Design

```python
@dataclass
class AccountState:
    """Current account state (read-only view for strategies)."""
    balance: float
    equity: float
    margin_used: float
    margin_free: float
    unrealized_pnl: float
    open_positions: List[Position]
    leverage: float

class PortfolioRiskEngine:
    """Manages account state, position sizing, and risk limits."""

    def __init__(self, config: RiskConfig):
        self._balance = config.initial_balance
        self._equity_peak = config.initial_balance
        self._positions: List[Position] = []
        self._closed_trades: List[ClosedTrade] = []
        self._config = config

    def apply_fill(self, fill: Fill) -> Position:
        """Apply execution fill to account. Returns new position."""
        ...

    def close_position(self, ticket: int, price: float,
                       timestamp: datetime, reason: str) -> ClosedTrade:
        """Close position, update balance, return trade."""
        ...

    def calc_position_size(self, side: str, entry_price: float,
                           sl_price: float) -> float:
        """Calculate position size based on risk model."""
        ...

    def calc_drawdown(self) -> float:
        """Current drawdown from equity peak."""
        ...

    def calc_max_drawdown(self) -> float:
        """Maximum drawdown over entire history."""
        ...

    def get_account_state(self) -> AccountState:
        """Read-only account state for strategies."""
        ...

    def check_risk_limits(self) -> RiskCheckResult:
        """Verify margin, drawdown, exposure limits."""
        ...
```

### 8.2 Position Sizing Models

```python
class PositionSizer(ABC):
    """Abstract position sizing strategy."""

    @abstractmethod
    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str) -> float:
        ...

class FixedLotSizer(PositionSizer):
    """Fixed lot size."""
    def __init__(self, lots: float = 0.01):
        self.lots = lots

class RiskPercentSizer(PositionSizer):
    """Risk X% of equity per trade, based on SL distance."""
    def __init__(self, risk_pct: float = 1.0):
        self.risk_pct = risk_pct

class KellySizer(PositionSizer):
    """Fractional Kelly criterion sizing."""
    def __init__(self, fraction: float = 0.5):
        self.fraction = fraction

class CompoundingSizer(PositionSizer):
    """Compound interest: risk% of equity / 1000000 (like TopBottomEA)."""
    def __init__(self, risk_pct: float = 40.0):
        self.risk_pct = risk_pct
```

### 8.3 Risk Limits

```python
@dataclass(frozen=True)
class RiskConfig:
    """Risk management configuration."""
    initial_balance: float = 10000.0
    max_drawdown_pct: float = 20.0        # stop trading if exceeded
    max_position_pct: float = 50.0        # max % of equity in one position
    max_total_exposure_pct: float = 100.0 # max total exposure
    max_positions: int = 10               # max concurrent positions
    margin_call_level: float = 50.0       # margin call at 50% margin level
```

### 8.4 Existing Component Reuse

- **`engine/replay_engine.py` → `_calc_pnl()`**: P&L calculation. Reuse.
- **`engine/replay_engine.py` → `_equity()`, `_unrealized()`**: Equity calc. Reuse.
- **`engine/replay_engine.py` → `get_metrics()`**: Win rate, profit factor, etc.
  Extract into AnalyticsEngine; keep portfolio math here.
- **`layer4_calibration/engine.py` → `fractional_kelly_size()`**: Kelly sizing.
  Reuse for KellySizer.

---

## 9. Module 6: TrustLedger Integration

**Purpose:** Make TrustLedger predictions available to strategies as an
independent feature/filter layer. Do NOT tightly couple VOL_EXPANSION to
any specific strategy.

### 9.1 Prediction Provider Interface

```python
class PredictionProvider(ABC):
    """Abstract provider for regime/volatility predictions."""

    @abstractmethod
    def predict_at(self, timestamp: datetime, bar: OHLCVBar,
                   history: List[OHLCVBar]) -> Prediction:
        """Return prediction available at the given timestamp.

        CRITICAL: This method must only use data available through `timestamp`.
        The `history` parameter contains bars up to and including the current bar.
        """
        ...

    @abstractmethod
    def get_feature_names(self) -> List[str]:
        """Return names of prediction features for analytics."""
        ...

@dataclass(frozen=True)
class Prediction:
    """Prediction result at a point in time."""
    timestamp: datetime
    vol_expansion_prob: float
    belief_high_vol: float
    belief_trending: float
    belief_ranging: float
    uncertainty: float
    ood_score: float
    regime: str
    features: Optional[Dict[str, float]] = None
```

### 9.2 Concrete Providers

```python
class EDLPredictionProvider(PredictionProvider):
    """TrustLedger EDL-K2 model predictions."""

    def __init__(self, model_path: str, timeframe: str,
                 norm_stats_path: str):
        self._model = self._load_model(model_path)
        self._norm_stats = self._load_norm(norm_stats_path)
        self._timeframe = timeframe
        self._feature_extractor = FeatureExtractor()

    def predict_at(self, timestamp, bar, history) -> Prediction:
        features = self._feature_extractor.extract(history)
        return self._model.predict(features, self._timeframe)

class RFPredictionProvider(PredictionProvider):
    """Random Forest VOL_EXPANSION predictions."""
    ...

class PrecomputedPredictionProvider(PredictionProvider):
    """Read precomputed predictions from CSV file."""
    def __init__(self, csv_path: str):
        self._predictions = self._load_csv(csv_path)

    def predict_at(self, timestamp, bar, history) -> Prediction:
        return self._predictions.get(timestamp)
```

### 9.3 Signal Filter Layer

```python
class SignalFilter:
    """Applies TrustLedger predictions as a trade filter.

    Does NOT make trading decisions. Only filters strategy signals.
    """

    def __init__(self, provider: PredictionProvider,
                 min_vol_expansion: float = 0.0,
                 max_uncertainty: float = 1.0):
        self._provider = provider
        self._min_vol_expansion = min_vol_expansion
        self._max_uncertainty = max_uncertainty

    def should_trade(self, view: ReplayView) -> bool:
        """Check if current conditions meet filter criteria."""
        prediction = self._provider.predict_at(
            view.current_time, view.current_bar, view.history(50)
        )
        if prediction is None:
            return True  # No prediction = don't filter
        return (prediction.vol_expansion_prob >= self._min_vol_expansion
                and prediction.uncertainty <= self._max_uncertainty)

    def get_prediction(self, view: ReplayView) -> Optional[Prediction]:
        """Get raw prediction for analytics."""
        return self._provider.predict_at(
            view.current_time, view.current_bar, view.history(50)
        )
```

### 9.4 Strategy Integration Pattern

Strategies receive predictions through the `ReplayView`, not through direct
model calls:

```python
class TopBottomStrategyWithFilter(Strategy):
    """TopBottomEA + TrustLedger filter."""

    def __init__(self, signal_filter: SignalFilter, **ea_params):
        self._filter = signal_filter
        self._ea = TopBottomStrategy(**ea_params)

    def on_data(self, view, portfolio) -> List[Order]:
        # Get base strategy signals
        base_orders = self._ea.on_data(view, portfolio)

        # Apply TrustLedger filter
        if not self._filter.should_trade(view):
            return []  # Block all entries

        return base_orders
```

### 9.5 Existing Component Reuse

- **`layer3_regime/multi_tf_edl.py` → `MultiTimeframeEDL`**: Already implements
  per-TF inference. Wrap as `EDLPredictionProvider`.
- **`layer3_regime/multi_tf_features.py` → `extract_features()`**: Feature
  extraction. Reuse inside providers.
- **`scripts/phase8_lib.py`**: EDL-K2 model loading. Reuse for RF predictions.

---

## 10. Module 7: OptimizationEngine

**Purpose:** Parameter sweeps, grid search, random search, walk-forward
optimization with train/val/test separation and parameter locking.

### 10.1 Interface Design

```python
@dataclass(frozen=True)
class OptimizationConfig:
    """Optimization run configuration."""
    method: str  # "grid"|"random"|"walk_forward"
    param_space: Dict[str, ParamSpace]
    objective: str  # "sharpe"|"profit_factor"|"calmar"|"custom"
    n_trials: int = 100           # for random search
    walk_forward_splits: int = 5
    train_pct: float = 0.6
    val_pct: float = 0.2
    test_pct: float = 0.2
    lock_params_before_oos: bool = True

class ParamSpace:
    """Parameter search space."""
    def __init__(self, values: List[Any] = None,
                 low: float = None, high: float = None,
                 step: float = None, log_scale: bool = False):
        ...

class OptimizationResult:
    """Results of an optimization run."""
    best_params: Dict[str, Any]
    best_score: float
    all_trials: List[TrialResult]
    walk_forward_results: Optional[WalkForwardResult] = None

class OptimizationEngine:
    """Run parameter optimization over backtest configurations."""

    def grid_search(self, base_config: BacktestConfig,
                    param_space: Dict[str, ParamSpace],
                    objective: str) -> OptimizationResult:
        """Exhaustive grid search over parameter combinations."""
        ...

    def random_search(self, base_config: BacktestConfig,
                      param_space: Dict[str, ParamSpace],
                      objective: str, n_trials: int) -> OptimizationResult:
        """Random search over parameter space."""
        ...

    def walk_forward(self, base_config: BacktestConfig,
                     param_space: Dict[str, ParamSpace],
                     objective: str, n_splits: int) -> WalkForwardResult:
        """Walk-forward optimization with OOS validation."""
        ...
```

### 10.2 Walk-Forward Architecture

```
Full Data: [==========================================]
Split 1:   [====TRAIN====][==VAL==][====TEST====]
Split 2:        [====TRAIN====][==VAL==][====TEST====]
Split 3:             [====TRAIN====][==VAL==][====TEST====]
Split 4:                  [====TRAIN====][==VAL==][====TEST====]
Split 5:                       [====TRAIN====][==VAL==][====TEST====]

Per split:
  1. Grid/random search on TRAIN+VAL → best params
  2. LOCK params (no further optimization)
  3. Run locked params on TEST → OOS result
  4. Aggregate OOS results across splits

Final: Report = mean ± std of OOS results across splits
```

### 10.3 Anti-Overfitting Measures

| Measure | Implementation |
|---------|---------------|
| Train/Val/Test split | Strict temporal separation, no shuffle |
| Parameter locking | Params frozen before OOS evaluation |
| Multiple metrics | Sharpe, profit factor, Calmar, custom |
| Walk-forward stability | Report std across folds, not just mean |
| PBO (Probability of Backtest Overfitting) | Computed on optimization results |
| Min trades threshold | Reject configurations with < N trades |
| Out-of-sample-only reporting | Final metrics from TEST only |

### 10.4 Existing Component Reuse

- **`layer2_validation/pbo.py` → `compute_pbo()`**: Already implements PBO.
  Reuse for optimization validation.
- **`scripts/phase8_head_to_head.py`**: Walk-forward evaluation logic.
  Extract and generalize.

---

## 11. Module 8: AnalyticsEngine

**Purpose:** Compute comprehensive backtest metrics including standard
financial metrics and ML/TrustLedger-specific signal quality metrics.

### 11.1 Standard Financial Metrics

```python
@dataclass
class FinancialMetrics:
    """Standard backtest performance metrics."""
    # Return metrics
    total_return: float
    total_return_pct: float
    cagr: float

    # Risk metrics
    max_drawdown: float
    max_drawdown_pct: float
    max_drawdown_bars: int
    max_drawdown_duration: int     # bars in drawdown
    recovery_bars: int             # bars to recover from max DD

    # Ratio metrics
    sharpe_ratio: float
    sortino_ratio: float
    calmar_ratio: float
    profit_factor: float
    reward_risk_ratio: float

    # Trade metrics
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    avg_trade_pnl: float
    avg_winner: float
    avg_loser: float
    max_trade_profit: float
    max_trade_loss: float
    avg_hold_bars: float
    max_win_streak: int
    max_loss_streak: int

    # Cost metrics
    total_commission: float
    total_swap: float
    net_profit: float
    gross_profit: float
    gross_loss: float

    # Exposure metrics
    avg_exposure: float
    max_exposure: float
    exposure_pct: float

    # Time metrics
    start_date: datetime
    end_date: datetime
    total_bars: int
    trading_days: int
```

### 11.2 MAE/MFE Metrics

```python
@dataclass
class TradeExtremes:
    """Maximum Adverse Excursion / Maximum Favorable Excursion per trade."""
    ticket: int
    mae: float            # worst unrealized loss during trade
    mfe: float            # best unrealized profit during trade
    mae_pct: float        # MAE as % of entry
    mfe_pct: float        # MFE as % of entry
    mae_bar_idx: int      # bar where MAE occurred
    mfe_bar_idx: int      # bar where MFE occurred
    exit_reason: str

@dataclass
class MAEMFEProfile:
    """Aggregate MAE/MFE analysis."""
    trades: List[TradeExtremes]
    avg_mae: float
    avg_mfe: float
    median_mae: float
    median_mfe: float
    mae_distribution: Dict[str, float]  # percentile buckets
    mfe_distribution: Dict[str, float]
    suggested_sl: float    # optimal SL based on MAE profile
    suggested_tp: float    # optimal TP based on MFE profile
```

### 11.3 Monthly/Yearly Breakdown

```python
@dataclass
class PeriodicBreakdown:
    """Monthly/yearly performance breakdown."""
    period: str            # "2024-01" or "2024"
    return_pct: float
    trades: int
    win_rate: float
    profit_factor: float
    max_drawdown_pct: float
    sharpe_ratio: float
    avg_exposure_pct: float
```

### 11.4 ML/TrustLedger Signal Metrics

```python
@dataclass
class SignalMetrics:
    """ML model signal quality analysis."""
    # Signal coverage
    total_bars: int
    signals_generated: int
    signal_coverage_pct: float     # % of bars with a signal

    # Accepted/rejected trades
    strategy_signals_total: int
    signals_accepted: int
    signals_rejected: int
    acceptance_rate: float

    # Conditional lift
    base_win_rate: float           # strategy win rate without filter
    filtered_win_rate: float       # strategy win rate with filter
    win_rate_lift: float           # filtered - base

    base_profit_factor: float
    filtered_profit_factor: float
    profit_factor_lift: float

    # Losing trades avoided
    losing_trades_without_filter: int
    losing_trades_with_filter: int
    losing_trades_avoided: int
    losing_avoidance_rate: float   # % of losing trades avoided

    # Winning trades rejected (type II error)
    winning_trades_without_filter: int
    winning_trades_with_filter: int
    winning_trades_rejected: int
    winning_rejection_rate: float  # % of winning trades incorrectly rejected

    # Probability bucket analysis
    probability_buckets: Dict[str, Dict[str, float]]
    # {"0.0-0.2": {"count": N, "win_rate": X, "avg_pnl": Y}, ...}

    # Model comparison
    model_vs_baseline: Optional[Dict[str, float]] = None
```

### 11.5 Analytics Engine Interface

```python
class AnalyticsEngine:
    """Compute all analytics from backtest results."""

    def compute_financial(self, trades: List[ClosedTrade],
                          equity_curve: List[float],
                          config: BacktestConfig) -> FinancialMetrics:
        ...

    def compute_mae_mfe(self, trades: List[ClosedTrade],
                        bars: BarSeries) -> MAEMFEProfile:
        ...

    def compute_monthly(self, trades: List[ClosedTrade],
                        equity_curve: List[float]) -> List[PeriodicBreakdown]:
        ...

    def compute_yearly(self, trades: List[ClosedTrade],
                       equity_curve: List[float]) -> List[PeriodicBreakdown]:
        ...

    def compute_signal_quality(self, trades_without_filter: List[ClosedTrade],
                               trades_with_filter: List[ClosedTrade],
                               predictions: List[Prediction]) -> SignalMetrics:
        ...

    def compute_comparison(self, baseline: FinancialMetrics,
                           filtered: FinancialMetrics) -> ComparisonMetrics:
        """Side-by-side comparison of two strategy variants."""
        ...
```

### 11.6 Existing Component Reuse

- **`engine/replay_engine.py` → `get_metrics()`**: Already computes win rate,
  profit factor, Sharpe, max drawdown, streaks, restoration factor, reliability
  factor. **Extract into AnalyticsEngine.**
- **`engine/algo_backtest_runner.py` → `BacktestReport`**: Already has equity
  curve, monthly returns, PBO score. **Extend with MAE/MFE and signal metrics.**
- **`scripts/phase8_economic.py`**: Predictive validation logic.
  Adapt for signal metrics.

---

## 12. Module 9: VisualizationEngine

**Purpose:** Generate an interactive research dashboard — not just static PNGs.
Researchers need to zoom, pan, compare, and drill into trades interactively.
The VisualizationEngine outputs structured data contracts; rendering is decoupled
from data preparation.

### 12.1 Architecture: Data-First, Rendering Decoupled

```
VisualizationEngine
  │
  ├── Computes structured data (JSON-serializable dataclasses)
  ├── Generates static PNGs (matplotlib — fallback/CI environments)
  ├── Generates interactive HTML (Plotly.js — optional, preferred)
  └── Data contracts are independent of rendering framework

Rendering Options (user chooses):
  ├── Option A: matplotlib PNGs (always available, no browser dependency)
  ├── Option B: Plotly.js interactive HTML (zoom, pan, hover, compare)
  └── Option C: Both (PNGs for archive, HTML for research)
```

**Key principle:** Data contracts are defined first. Rendering framework is
swappable. The VisualizationEngine never locks to a specific frontend.

### 12.2 Data Contracts (Framework-Independent)

```python
@dataclass
class EquityCurveData:
    """Structured equity curve data for rendering."""
    bar_indices: List[int]
    timestamps: List[str]
    equity: List[float]
    balance: List[float]
    margin: List[float]
    drawdown_pct: List[float]
    peak_equity: float

@dataclass
class TradeMarkerData:
    """Trade entry/exit markers for price chart."""
    trade_id: int
    side: str               # "BUY" | "SELL"
    entry_bar: int
    entry_price: float
    entry_time: str
    exit_bar: Optional[int]
    exit_price: Optional[float]
    exit_time: Optional[str]
    pnl: float
    exit_reason: str
    is_accepted: bool       # accepted by TrustLedger filter?
    probability: Optional[float]

@dataclass
class PriceBarData:
    """OHLC bar data for price chart."""
    bar_indices: List[int]
    timestamps: List[str]
    open: List[float]
    high: List[float]
    low: List[float]
    close: List[float]

@dataclass
class SignalData:
    """TrustLedger signal data for probability chart."""
    bar_indices: List[int]
    timestamps: List[str]
    probabilities: List[float]
    threshold: float
    accepted: List[bool]    # which bars had accepted trades

@dataclass
class MonthlyHeatmapData:
    """Monthly performance heatmap data."""
    years: List[int]
    months: List[int]
    returns: List[List[float]]   # [year][month]
    trade_counts: List[List[int]]

@dataclass
class MAEMFEData:
    """MAE/MFE scatter data."""
    trade_ids: List[int]
    mae: List[float]        # max adverse excursion (negative = loss)
    mfe: List[float]        # max favorable excursion (positive = gain)
    pnl: List[float]        # realized P&L
    duration_bars: List[int]

@dataclass
class DashboardData:
    """Complete dashboard data bundle (JSON-serializable)."""
    experiment_id: str
    manifest: ExperimentManifest
    equity: EquityCurveData
    trades: List[TradeMarkerData]
    price: PriceBarData
    signal: Optional[SignalData]
    monthly: MonthlyHeatmapData
    mae_mfe: MAEMFEData
    comparison: Optional["DashboardComparisonData"]
    raw_metrics: Dict[str, Any]    # FinancialMetrics as dict

@dataclass
class DashboardComparisonData:
    """Side-by-side comparison data."""
    variant_a: EquityCurveData
    variant_b: EquityCurveData
    variant_a_name: str
    variant_b_name: str
    delta_metrics: Dict[str, float]
```

### 12.3 VisualizationEngine Interface

```python
class VisualizationEngine:
    """Generate interactive research dashboard.

    Responsibilities:
      1. Compute DashboardData from BacktestResults (data contracts)
      2. Generate static PNGs (matplotlib — always available)
      3. Generate interactive HTML (Plotly.js — if plotly available)
      4. Output ReportBundle with both PNGs and JSON data
    """

    def compute_dashboard_data(self, results: BacktestResults,
                                bars: BarSeries) -> DashboardData:
        """Convert BacktestResults to structured dashboard data."""
        ...

    def generate_static_charts(self, data: DashboardData,
                                output_dir: str) -> ReportBundle:
        """Generate matplotlib PNGs + static HTML (always works)."""
        ...

    def generate_interactive_dashboard(self, data: DashboardData,
                                        output_dir: str) -> str:
        """Generate Plotly.js interactive HTML (zoom, pan, hover)."""
        ...

    def generate_report(self, results: BacktestResults,
                        bars: BarSeries,
                        output_dir: str,
                        interactive: bool = True) -> ReportBundle:
        """Full report generation (static + interactive if available)."""
        ...
```

### 12.4 ReportBundle Output

```python
@dataclass
class ReportBundle:
    """All generated report artifacts."""
    # Static charts (always generated)
    summary_html: str              # main report page
    equity_chart: str              # equity curve PNG
    drawdown_chart: str            # drawdown curve PNG
    price_chart: str               # price with entries/exits PNG
    monthly_heatmap: str           # monthly performance heatmap PNG
    trade_distribution: str        # trade P&L distribution PNG
    mae_mfe_chart: str             # MAE/MFE scatter PNG
    signal_analysis: str           # TrustLedger signal quality PNG
    comparison_chart: str          # baseline vs filtered comparison PNG

    # Interactive dashboard (optional)
    interactive_html: Optional[str]  # Plotly.js dashboard HTML

    # Structured data (always generated — for API/custom visualization)
    dashboard_data_json: str       # DashboardData as JSON
    raw_data: Dict[str, Any]       # FinancialMetrics + all chart data
```

### 12.5 Interactive Dashboard Layout

The interactive HTML dashboard has four panels:

```
┌──────────────────────────────────────────────────────────────┐
│  Header: Experiment ID | Config Summary | Manifest Link      │
├──────────────────────────────────────────────────────────────┤
│  Panel 1: Equity Curve (zoomable)                           │
│    - Equity line + Balance line                              │
│    - Drawdown overlay (secondary axis)                       │
│    - Vertical markers at trade entries/exits                 │
│    - Hover: show bar index, equity value, drawdown           │
├────────────────────────┬─────────────────────────────────────┤
│  Panel 2: Price Chart │  Panel 3: TrustLedger Probability   │
│  (zoomable)           │  (zoomable, linked to Panel 2)       │
│  - OHLC bars          │  - Probability line                  │
│  - Trade markers      │  - Threshold line                    │
│  - SL/TP levels       │  - Accepted/rejected markers        │
│  - Hover: O/H/L/C     │  - Hover: probability value         │
├────────────────────────┴─────────────────────────────────────┤
│  Panel 4: Trade Table (sortable, filterable)                 │
│  - Entry/exit times, prices, P&L, duration, reason           │
│  - Click trade → highlight on price chart                    │
│  - Filter by: accepted/rejected, long/short, profit/loss     │
└──────────────────────────────────────────────────────────────┘
```

### 12.6 Required Visualizations

| Visualization | Type | Interactive? | Data Source |
|--------------|------|-------------|-------------|
| **Equity Curve** | Line chart | Yes (zoom, pan) | equity_curve, balance_curve |
| **Drawdown Curve** | Area chart | Yes (linked to equity) | equity_curve |
| **Price Chart + Entries** | OHLC candlestick | Yes (zoom, pan) | bars, trades |
| **SL/TP Levels** | Horizontal lines | Yes (hover) | trades, positions |
| **TrustLedger Probability** | Line chart | Yes (zoom, linked) | predictions |
| **Probability Threshold** | Horizontal line | Yes (hover) | config, predictions |
| **Accepted/Rejected Trades** | Color-coded markers | Yes (click) | trades, filter_log |
| **Trade Distribution** | Histogram | Yes (bin control) | trades |
| **MAE/MFE** | Scatter plot | Yes (hover, zoom) | trade_extremes |
| **Monthly Performance** | Heatmap | Yes (hover) | periodic_breakdown |
| **Baseline vs Filtered** | Dual equity curves | Yes (sync zoom) | two BacktestResults |
| **Probability Buckets** | Bar chart | Yes (hover) | signal_metrics |
| **Losing Trades Avoided** | Waterfall chart | Yes (hover) | signal_metrics |

### 12.7 Rendering Implementation

**Static (matplotlib — always available):**

```python
def plot_equity_curve_static(data: EquityCurveData, output_dir: str) -> str:
    """Generate static equity curve PNG."""
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 8), height_ratios=[3, 1])

    ax1.plot(data.bar_indices, data.equity, label='Equity', color='blue')
    ax1.plot(data.bar_indices, data.balance, label='Balance', color='green', alpha=0.7)
    ax1.set_ylabel('Value ($)')
    ax1.legend()
    ax1.set_title('Equity Curve')

    ax2.fill_between(data.bar_indices, data.drawdown_pct, 0, color='red', alpha=0.3)
    ax2.set_ylabel('Drawdown (%)')
    ax2.set_xlabel('Bar Index')

    path = os.path.join(output_dir, 'equity_curve.png')
    plt.savefig(path, dpi=150, bbox_inches='tight')
    plt.close()
    return path
```

**Interactive (Plotly.js — optional, preferred for research):**

```python
def plot_equity_curve_interactive(data: EquityCurveData, output_dir: str) -> str:
    """Generate interactive equity curve HTML (Plotly.js)."""
    import plotly.graph_objects as go

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=data.bar_indices, y=data.equity,
                             name='Equity', line=dict(color='blue')))
    fig.add_trace(go.Scatter(x=data.bar_indices, y=data.balance,
                             name='Balance', line=dict(color='green', dash='dot')))
    fig.add_trace(go.Scatter(x=data.bar_indices, y=data.drawdown_pct,
                             name='Drawdown %', yaxis='y2', fill='tozeroy',
                             line=dict(color='red', fillcolor='rgba(255,0,0,0.3)')))

    fig.update_layout(
        title='Equity Curve',
        xaxis_title='Bar Index',
        yaxis_title='Value ($)',
        yaxis2=dict(title='Drawdown %', overlaying='y', side='right'),
        hovermode='x unified',
        template='plotly_white',
    )

    path = os.path.join(output_dir, 'equity_curve_interactive.html')
    fig.write_html(path, include_plotlyjs='cdn')
    return path
```

### 12.8 Fallback Behavior

| Environment | Static PNGs | Interactive HTML | Data JSON |
|-------------|-------------|-----------------|-----------|
| CI/test | Yes | No (plotly not installed) | Yes |
| Local dev | Yes | Yes | Yes |
| Production | Yes | Yes | Yes |

If `plotly` is not installed, `generate_interactive_dashboard()` raises
`ImportError` and the caller falls back to static PNGs only. The `DashboardData`
JSON is always generated regardless of rendering availability.

---

## 13. Event Lifecycle & Data Flow

### 13.1 Single Backtest Run Lifecycle

```
1. BacktestRunner.__init__(config)
   ├── DataEngine.load(symbol, timeframe, date_range)
   │   └── Returns BarSeries (validated, gap-detected)
   ├── ExecutionSimulator(config.execution)
   │   └── Stateless, ready to fill orders
   ├── PortfolioRiskEngine(config.risk)
   │   └── Initial balance set
   ├── StrategyRegistry.get(config.strategy)
   │   └── Instantiate strategy with params
   ├── SignalFilter (if TrustLedger enabled)
   │   └── Load prediction provider
   └── AnalyticsEngine
       └── Ready to compute metrics

2. BacktestRunner.run()
   ├── ReplayCore.__init__(bars, replay_config)
   ├── strategy.on_start(view, bars)
   ├── FOR EACH bar in bars:
   │   ├── ReplayCore.step_forward()
   │   │   ├── Advance cursor
   │   │   ├── Check SL/TP on existing positions
   │   │   ├── Check pending orders
   │   │   ├── Apply swap if rollover
   │   │   └── Update equity curve
   │   ├── orders = strategy.on_data(view, portfolio_view)
   │   ├── FOR EACH order:
   │   │   ├── SignalFilter.should_trade(view) → accept/reject
   │   │   ├── IF accepted:
   │   │   │   ├── ExecutionSimulator.fill_market(order, bar, next_bar)
   │   │   │   ├── PortfolioRiskEngine.apply_fill(fill)
   │   │   │   └── Record trade
   │   │   └── IF rejected:
   │   │       └── Record rejected signal (for analytics)
   │   └── AnalyticsEngine.record_bar_state(...)
   ├── strategy.on_stop()
   ├── Close remaining positions at last bar
   └── AnalyticsEngine.compute_all(trades, equity_curve, config)

3. Report Generation
   ├── AnalyticsEngine.compute_financial()
   ├── AnalyticsEngine.compute_mae_mfe()
   ├── AnalyticsEngine.compute_monthly/yearly()
   ├── AnalyticsEngine.compute_signal_quality() (if applicable)
   ├── VisualizationEngine.generate_report()
   └── Return BacktestResults + ReportBundle
```

### 13.2 Data Flow Diagram

```
BarSeries ──────────────────────────────────────────────────┐
     │                                                      │
     ▼                                                      │
ReplayCore ──cursor──→ ReplayView ──→ Strategy.on_data()   │
     │                     │                    │            │
     │                     │              ┌─────┘            │
     │                     │              ▼                  │
     │                     │         List[Order]             │
     │                     │              │                  │
     │                     │              ▼                  │
     │                     │    ExecutionSimulator.fill()    │
     │                     │              │                  │
     │                     │              ▼                  │
     │                     │         List[Fill]              │
     │                     │              │                  │
     │                     │              ▼                  │
     │                     │    PortfolioRiskEngine.apply()  │
     │                     │              │                  │
     │                     │              ▼                  │
     │                     │      AccountState updated       │
     │                     │              │                  │
     │                     ▼              ▼                  │
     │              PositionManager    EquityCurve           │
     │                     │              │                  │
     │                     └──────────────┘                  │
     │                              │                        │
     │                              ▼                        │
     │                     AnalyticsEngine                   │
     │                              │                        │
     │                              ▼                        │
     │                     BacktestResults                   │
     │                              │                        │
     │                              ▼                        │
     │                     VisualizationEngine               │
     │                              │                        │
     │                              ▼                        │
     │                        ReportBundle                   │
     │                                                      │
     └──────────────────────────────────────────────────────┘
                         (bar series read by all)
```

### 13.3 TrustLedger Data Flow

```
DataEngine ──bars──→ PredictionProvider.predict_at()
                          │
                          ▼
                     FeatureExtractor.extract(history)
                          │
                          ▼
                     MultiTimeframeEDL.predict(features)
                          │
                          ▼
                     Prediction(vol_expansion, beliefs, u, ood)
                          │
                          ▼
                     SignalFilter.should_trade(view)
                          │
                     ┌────┴────┐
                     │         │
                  accept     reject
                     │         │
                     ▼         ▼
              Strategy      Signal logged
              gets orders   for analytics
```

---

## 14. Order Lifecycle

### 14.1 Order States

```
                    ┌──────────┐
                    │ CREATED  │  Strategy emits Order
                    └────┬─────┘
                         │
                         ▼
                    ┌──────────┐
                    │ PENDING  │  Awaiting execution
                    └────┬─────┘
                         │
              ┌──────────┼──────────┐
              │          │          │
              ▼          ▼          ▼
         ┌────────┐ ┌────────┐ ┌─────────┐
         │ FILLED │ │CANCELLED│ │ REJECTED│
         └────┬───┘ └────────┘ └─────────┘
              │
              ▼
         ┌────────┐
         │  OPEN  │  Position alive
         └────┬───┘
              │
              ▼
         ┌─────────┐
         │  CLOSED │  Final state
         └─────────┘
```

### 14.2 Order Data Model

```python
@dataclass(frozen=True)
class Order:
    """Immutable order specification."""
    side: str                    # "BUY" | "SELL"
    size: float                  # lot size
    order_type: str = "MARKET"   # "MARKET"|"LIMIT"|"STOP"
    symbol: str = "EURUSD"
    tp_price: Optional[float] = None
    sl_price: Optional[float] = None
    limit_price: Optional[float] = None   # for LIMIT orders
    stop_price: Optional[float] = None    # for STOP orders
    order_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    strategy_id: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

@dataclass
class Fill:
    """Execution report."""
    order_id: str
    price: float
    size: float
    timestamp: str
    side: str
    symbol: str
    commission: float = 0.0
    slippage: float = 0.0

@dataclass
class Position:
    """Open position."""
    ticket: int
    side: str
    size: float
    entry_price: float
    entry_time: str
    entry_bar_idx: int
    symbol: str
    tp_price: Optional[float] = None
    sl_price: Optional[float] = None
    commission_paid: float = 0.0

@dataclass
class ClosedTrade:
    """Realized trade."""
    ticket: int
    side: str
    size: float
    symbol: str
    entry_price: float
    entry_time: str
    entry_bar_idx: int
    exit_price: float
    exit_time: str
    exit_bar_idx: int
    pnl: float
    commission: float
    swap: float
    exit_reason: str              # "SL"|"TP"|"SIGNAL"|"MANUAL"|"END_OF_DATA"
    mae: Optional[float] = None
    mfe: Optional[float] = None
    prediction_at_entry: Optional[Prediction] = None
```

---

## 15. Causality & Lookahead Prevention

### 15.1 Causality Invariant

```
At replay time T:
  - Strategy inputs: data[0..T] only
  - TrustLedger prediction: computed from data[0..T] only
  - Prediction TARGET: data[T+1..T+H] (intentional forward label)
  - Order fills: data[T+1] only (next bar open)

No module may access data[T+k] for k > 0 except:
  - Fill simulation (uses data[T+1] for market orders)
  - Analytics (post-hoc, reads all data after replay completes)
```

### 15.2 Enforcement Mechanisms

| Layer | Mechanism | Violation Detection |
|-------|-----------|-------------------|
| DataEngine | `BarSeries` is immutable tuple | TypeError on write attempt |
| ReplayCore | `peek_next()` is internal-only, not on public interface | Compile-time: ReplayView has no `peek_next()` |
| ReplayView | Read-only facade, NO future-data methods | Strategy gets `ReplayView`, not `ReplayCore` |
| PredictionProvider | Receives `history` parameter (bars ≤ T) | Cannot request future bars |
| ExecutionSimulator | `next_bar` received as explicit parameter only | `fill_market(order, bar, next_bar)` — structural |
| AnalyticsEngine | Post-hoc only (runs after replay) | Cannot access during replay |
| BacktestRunner | Orchestrates: passes `next_bar` only to `ExecutionSimulator` | Test: verify only `fill_market` receives `next_bar` |
| Test suite | Lookahead detection tests | Assert no future data in strategy inputs |

### 15.3 Lookahead Test Protocol

```python
def test_no_lookahead(strategy_class, data, config):
    """Verify strategy does not access future data."""
    # Instrument strategy to log all data accesses
    accessor = DataAccessTracker()
    view = TrackingReplayView(accessor)

    runner = BacktestRunner(config)
    runner.run()

    # Verify all accesses were to data[T] or earlier
    for access in accessor.log:
        assert access.bar_idx <= access.replay_idx, (
            f"Lookahead detected: strategy accessed bar {access.bar_idx} "
            f"while replay was at bar {access.replay_idx}"
        )
```

### 15.4 Training/Inference Separation

| Phase | Data Used | Labels Used | Purpose |
|-------|-----------|-------------|---------|
| Training | data[0..N] | data[T+1..T+H] | Learn mapping features → future |
| Validation | data[N+1..M] | data[T+1..T+H] | Tune hyperparameters |
| Testing | data[M+1..P] | Never | OOS evaluation only |
| Backtest replay | data[0..P] | None (inference only) | Strategy evaluation |

**Key:** During backtest replay, predictions are made at each bar T using only
data[0..T]. The prediction "targets" (future labels) are NOT available to the
strategy. This is enforced by the `PredictionProvider` interface which receives
only `history` (bars ≤ T).

---

## 16. Walk-Forward Methodology

### 16.1 Walk-Forward Protocol

```
Step 1: Split data into K folds (temporal, no shuffle)
Step 2: For each fold i:
  a. TRAIN window: folds[0..i-1] (in-sample)
  b. TEST window: fold[i] (out-of-sample)
  c. Optimize params on TRAIN → best_params_i
  d. Lock params (no further optimization)
  e. Evaluate locked params on TEST → oos_result_i
Step 3: Aggregate OOS results:
  - Mean ± std of metric across folds
  - Equity curve from concatenating OOS periods
  - Trade count, win rate, etc. from OOS only
Step 4: Report = OOS-only performance
```

### 16.2 Parameter Locking

```python
class LockedStrategy(Strategy):
    """Strategy with frozen parameters for OOS evaluation."""

    def __init__(self, base_strategy: Strategy, locked_params: Dict):
        self._strategy = base_strategy
        self._params = locked_params
        # Override strategy params with locked values
        for k, v in locked_params.items():
            setattr(self._strategy, k, v)

    def on_data(self, view, portfolio) -> List[Order]:
        return self._strategy.on_data(view, portfolio)
```

### 16.3 Anti-Overfitting Checklist

- [ ] Temporal split only (no random shuffle)
- [ ] Params locked before OOS evaluation
- [ ] OOS results reported separately from IS results
- [ ] Multiple metrics tracked (not just Sharpe)
- [ ] Min trades threshold (e.g., > 30 trades per fold)
- [ ] PBO score computed
- [ ] Walk-forward stability reported (std across folds)
- [ ] No peeking at OOS data during optimization
- [ ] Final model trained on ALL data only after OOS validation

---

## 17. Storage & Report Format

### 17.1 Output Directory Structure

```
backtest_results/
  {experiment_id}/
    config.json                 # frozen BacktestConfig
    results.json                # BacktestResults as JSON
    metrics.json                # FinancialMetrics
    trades.csv                  # trade-level data
    equity_curve.csv            # bar-level equity data
    monthly_returns.csv         # monthly breakdown
    mae_mfe.csv                 # MAE/MFE per trade
    signal_analysis.json        # TrustLedger signal metrics (if applicable)
    optimization.json           # optimization results (if applicable)
    walk_forward.json           # walk-forward results (if applicable)
    charts/
      equity_curve.png
      drawdown_curve.png
      price_entries_exits.png
      monthly_heatmap.png
      trade_distribution.png
      mae_mfe_scatter.png
      signal_analysis.png       # (if applicable)
      comparison.png            # (if applicable)
    report.html                 # interactive HTML report
```

### 17.2 Configuration Serialization

```python
@dataclass(frozen=True)
class BacktestConfig:
    """Complete, reproducible backtest configuration."""
    # Data
    symbol: str
    timeframe: str
    date_range: Tuple[str, str]    # (start, end) ISO format

    # Strategy
    strategy_name: str
    strategy_params: Dict[str, Any]

    # Execution
    execution: ExecutionConfig

    # Risk
    risk: RiskConfig

    # TrustLedger (optional)
    prediction_provider: Optional[str] = None
    prediction_params: Optional[Dict] = None
    signal_filter: Optional[Dict] = None

    # Replay
    fill_mode: str = "BAR_CLOSE"    # "BAR_CLOSE"|"INTRABAR"|"TICK"

    # Optimization (if applicable)
    optimization: Optional[OptimizationConfig] = None

    def to_json(self) -> str:
        """Serialize to JSON for reproducibility."""
        ...

    @classmethod
    def from_json(cls, json_str: str) -> "BacktestConfig":
        """Deserialize from JSON."""
        ...
```

### 17.3 Report HTML Template

```html
<!DOCTYPE html>
<html>
<head><title>Backtest Report: {experiment_id}</title></head>
<body>
  <h1>Backtest Report</h1>

  <h2>Configuration</h2>
  <pre>{config_json}</pre>

  <h2>Performance Summary</h2>
  <table>{metrics_table}</table>

  <h2>Equity Curve</h2>
  <img src="charts/equity_curve.png">

  <h2>Drawdown</h2>
  <img src="charts/drawdown_curve.png">

  <h2>Trades</h2>
  <img src="charts/price_entries_exits.png">

  <h2>Monthly Performance</h2>
  <img src="charts/monthly_heatmap.png">

  <h2>Trade Distribution</h2>
  <img src="charts/trade_distribution.png">

  <h2>MAE/MFE Analysis</h2>
  <img src="charts/mae_mfe_scatter.png">

  <!-- Conditional sections -->
  <h2>TrustLedger Signal Analysis</h2>
  <img src="charts/signal_analysis.png">

  <h2>Baseline vs Filtered Comparison</h2>
  <img src="charts/comparison.png">
</body>
</html>
```

---

## 17.5 Experiment Manifest & Reproducibility

Every backtest run must be fully reproducible. The `ExperimentManifest`
captures the immutable metadata required for reproducibility.

### 17.5.1 Manifest Structure

```python
@dataclass(frozen=True)
class ExperimentManifest:
    """Immutable metadata that makes a backtest reproducible.

    Generated automatically at the start of every backtest run.
    Stored alongside results. Required for comparison across experiments.
    """
    experiment_id: str                    # "EXP-001-A", "EXP-001-B", etc.
    created_at: str                       # ISO 8601 timestamp
    git_commit: str                       # code version (full SHA)
    config_hash: str                      # SHA-256 of BacktestConfig JSON
    data_version: str                     # data file hash or version tag
    model_version: str                    # TrustLedger model hash (if used)
    random_seed: Optional[int]            # None if fully deterministic
    decision_timing: str                  # "BAR_CLOSE" | "INTRABAR" | "TICK"
    python_version: str                   # e.g., "3.11.7"
    dependency_versions: Dict[str, str]   # {"numpy": "1.26.2", ...}

    # Derived from BacktestConfig
    symbol: str
    timeframe: str
    date_range: Tuple[str, str]
    strategy_name: str
    strategy_params_hash: str             # SHA-256 of strategy params only

    def verify_reproducibility(self, other: "ExperimentManifest") -> bool:
        """Check if two experiments are reproducible (same code+data+config)."""
        return (
            self.git_commit == other.git_commit
            and self.data_version == other.data_version
            and self.model_version == other.model_version
            and self.config_hash == other.config_hash
            and self.random_seed == other.random_seed
        )
```

### 17.5.2 Manifest Generation

```python
class ManifestGenerator:
    """Generate experiment manifest from config + environment."""

    @staticmethod
    def generate(config: BacktestConfig,
                 model_path: Optional[str] = None) -> ExperimentManifest:
        """Create manifest with all reproducibility metadata."""
        import hashlib, sys, subprocess, platform

        # Config hash
        config_json = json.dumps(asdict(config), sort_keys=True, default=str)
        config_hash = hashlib.sha256(config_json.encode()).hexdigest()[:16]

        # Git commit
        try:
            git_commit = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
            ).decode().strip()
        except Exception:
            git_commit = "unknown"

        # Data version (hash of data file header or file modification time)
        data_path = f"data/multi_tf/{config.symbol}_{config.timeframe}.csv"
        data_version = _compute_data_hash(data_path)

        # Model version
        model_version = "none"
        if model_path:
            model_version = _compute_data_hash(model_path)

        # Random seed
        random_seed = config.optimization.seed if config.optimization else None

        return ExperimentManifest(
            experiment_id="",  # assigned by caller
            created_at=datetime.now().isoformat(),
            git_commit=git_commit,
            config_hash=config_hash,
            data_version=data_version,
            model_version=model_version,
            random_seed=random_seed,
            decision_timing=config.fill_mode,
            python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            dependency_versions=_get_dependency_versions(),
            symbol=config.symbol,
            timeframe=config.timeframe,
            date_range=config.date_range,
            strategy_name=config.strategy_name,
            strategy_params_hash=hashlib.sha256(
                json.dumps(config.strategy_params, sort_keys=True, default=str).encode()
            ).hexdigest()[:16],
        )
```

### 17.5.3 Manifest Storage

```json
// experiments/experiment_001/manifest.json
{
  "experiment_id": "EXP-001-A",
  "created_at": "2026-08-24T10:30:00Z",
  "git_commit": "a1b2c3d4e5f6...",
  "config_hash": "f8e7d6c5b4a3...",
  "data_version": "hash_of_eurusd_1h.csv",
  "model_version": "hash_of_edl_model.pkl",
  "random_seed": 42,
  "decision_timing": "BAR_CLOSE",
  "python_version": "3.11.7",
  "dependency_versions": {"numpy": "1.26.2", "pandas": "2.1.4", ...},
  "symbol": "EURUSD",
  "timeframe": "1H",
  "date_range": ["2024-01-01", "2025-12-31"],
  "strategy_name": "TopBottomEA",
  "strategy_params_hash": "a1b2c3d4..."
}
```

### 17.5.4 Reproducibility Test

```python
def test_experiment_reproducibility():
    """Running the same config twice must produce identical results."""
    config = load_config("experiments/experiment_001/config.json")
    manifest1 = BacktestRunner(config).run()
    manifest2 = BacktestRunner(config).run()

    assert manifest1.manifest.verify_reproducibility(manifest2.manifest)
    assert manifest1.trades == manifest2.trades
    assert manifest1.equity_curve == manifest2.equity_curve
```

### 17.5.5 Manifest Requirements

| Field | Source | Reproducibility Purpose |
|-------|--------|------------------------|
| `experiment_id` | Caller | Distinguish experiments |
| `git_commit` | `git rev-parse HEAD` | Code version |
| `config_hash` | SHA-256 of BacktestConfig | Config snapshot |
| `data_version` | Data file hash | Data version |
| `model_version` | Model file hash | Model version |
| `random_seed` | Config.optimization.seed | RNG state |
| `decision_timing` | Config.fill_mode | Timing mode |
| `strategy_params_hash` | SHA-256 of strategy params | Strategy config |
| `python_version` | `sys.version_info` | Runtime environment |
| `dependency_versions` | `pkg_resources` | Library versions |

**Mandatory:** Every backtest run generates a manifest. Manifest is stored
with results. Manifest is included in report HTML. Without manifest, results
are not comparable.

---

## 18. Testing Strategy

### 18.1 Test Pyramid

```
                    ┌─────────────┐
                    │ Integration │  Full backtest runs
                    │   Tests     │  (10-20 tests)
                    └──────┬──────┘
                           │
                    ┌──────┴──────┐
                    │   Module    │  Per-module tests
                    │   Tests     │  (50-100 tests)
                    └──────┬──────┘
                           │
                    ┌──────┴──────┐
                    │    Unit     │  Pure function tests
                    │   Tests     │  (100-200 tests)
                    └─────────────┘
```

### 18.2 Test Categories

| Category | What to Test | Key Assertions |
|----------|-------------|----------------|
| **DataEngine** | Load, validate, gap detection | OHLC consistency, no duplicates |
| **ReplayCore** | Stepping, seeking, causality | Monotonic cursor, no future access |
| **ExecutionSimulator** | Fill, SL/TP, spread, commission | Next-bar fill, stop-first convention |
| **PortfolioRisk** | Sizing, drawdown, margin | Correct P&L, margin calculation |
| **Strategy** | TopBottomEA logic | Entry/exit conditions match MQL5 |
| **TrustLedger** | Prediction injection, filtering | No future data in predictions |
| **Optimization** | Grid/random/walk-forward | Parameter locking, OOS separation |
| **Analytics** | All metric computations | Against known reference values |
| **Integration** | Full backtest run | Reproducible, deterministic |
| **Lookahead** | No future data leakage | Access tracking tests |
| **Timing** | BAR_CLOSE decision model | Causal sequence enforced |
| **Reproducibility** | Manifest + deterministic runs | Same config → same trades |
| **Isolation** | Module independence | Modules don't leak state |

### 18.3 Causality Tests (MANDATORY — fail build if any violate)

```python
class TestCausalityEnforcement:
    """Tests that future data never leaks into strategy/prediction inputs."""

    def test_strategy_replay_view_has_no_peek_next(self):
        """ReplayView must NOT expose peek_next() method."""
        view = ReplayView(mock_core)
        assert not hasattr(view, 'peek_next')

    def test_strategy_cannot_access_future_bars(self):
        """Strategy accessing data[T+k] where k>0 must raise."""
        accessor = DataAccessTracker()
        view = TrackingReplayView(accessor)
        strategy = TopBottomStrategy(view)

        runner = BacktestRunner(config)
        runner.run()

        for access in accessor.log:
            assert access.bar_idx <= access.replay_idx, (
                f"LOOKAHEAD: strategy accessed bar {access.bar_idx} "
                f"while replay was at bar {access.replay_idx}"
            )

    def test_prediction_provider_receives_only_history(self):
        """PredictionProvider.history must contain bars ≤ T, never T+1."""
        provider = TrackingPredictionProvider()
        runner = BacktestRunner(config, prediction_provider=provider)
        runner.run()

        for call in provider.calls:
            history_bars = call.history
            max_bar_idx = max(b.index for b in history_bars)
            assert max_bar_idx <= call.replay_position, (
                f"PREDICTION LOOKAHEAD: provider saw bar {max_bar_idx} "
                f"while replay was at {call.replay_position}"
            )

    def test_execution_simulator_only_receiver_of_next_bar(self):
        """Only fill_market() receives next_bar. No other module does."""
        tracker = DataAccessTracker()
        runner = BacktestRunner(config, data_tracker=tracker)
        runner.run()

        next_bar_accesses = [a for a in tracker.log if a.method == 'next_bar']
        for access in next_bar_accesses:
            assert access.caller == 'ExecutionSimulator.fill_market', (
                f"LEAK: next_bar accessed by {access.caller}"
            )
```

### 18.4 BAR_CLOSE Timing Tests (MANDATORY)

```python
class TestBarCloseTiming:
    """Verify BAR_CLOSE decision model is correctly implemented."""

    def test_bar_close_causal_sequence(self):
        """Bar T closes → indicators use data ≤ T → order fills at T+1 open."""
        bars = [bar_0, bar_1, bar_2, bar_3]
        strategy = RecordingStrategy()
        runner = BacktestRunner(config, strategy=strategy, timing="BAR_CLOSE")
        runner.run()

        # Strategy at bar T must only see data[0..T]
        for t, access in enumerate(strategy accesses):
            max_idx = max(b.index for b in access.visible_bars)
            assert max_idx <= t

        # All fills must be at bar T+1 open price
        for fill in runner.fills:
            assert fill.price == bars[fill.bar_idx + 1].open

    def test_bar_close_indicator_values_finalized(self):
        """Indicators at bar T must use fully formed bar T, not partial."""
        # Create bar where OHLC changes between open and close
        bar_t = OHLCV(open=1.1000, high=1.1050, low=1.0950, close=1.1020)
        bars = [..., bar_t, bar_t_plus_1]

        strategy = IndicatorRecordingStrategy()
        runner = BacktestRunner(config, strategy=strategy)
        runner.run()

        # Strategy sees bar_t.close = 1.1020, NOT the partially formed value
        assert strategy.last_bar_at_T.close == 1.1020

    def test_bar_close_vs_original_mql5_timing_distinction(self):
        """Document that BAR_CLOSE differs from original OnTick() behavior.

        Original MQL5 TopBottomEA uses OnTick() with shift-0 indicators,
        meaning it can fire while bar is still forming (INTRABAR mode).

        BAR_CLOSE mode = indicators computed AFTER bar closes.
        This is NOT a faithful reproduction of MQL5 timing.
        It IS the canonical research mode (deterministic, reproducible).
        """
        # This test documents the distinction, not a behavioral assertion
        pass
```

### 18.5 Reproducibility Tests (MANDATORY)

```python
class TestReproducibility:
    """Verify same config + same data = same result, always."""

    def test_same_config_same_trades(self):
        """Two runs with identical config must produce identical trades."""
        config = load_config("experiments/experiment_001/config.json")
        result1 = BacktestRunner(config).run()
        result2 = BacktestRunner(config).run()

        assert len(result1.trades) == len(result2.trades)
        for t1, t2 in zip(result1.trades, result2.trades):
            assert t1.entry_bar == t2.entry_bar
            assert t1.entry_price == t2.entry_price
            assert t1.exit_bar == t2.exit_bar
            assert t1.exit_price == t2.exit_price
            assert t1.pnl == t2.pnl

    def test_same_config_same_equity_curve(self):
        """Equity curves must be byte-identical for same config."""
        config = load_config("experiments/experiment_001/config.json")
        result1 = BacktestRunner(config).run()
        result2 = BacktestRunner(config).run()

        assert result1.equity_curve == result2.equity_curve

    def test_manifest_deterministic(self):
        """ExperimentManifest must be reproducible for same config."""
        config = load_config("experiments/experiment_001/config.json")
        m1 = ManifestGenerator.generate(config)
        m2 = ManifestGenerator.generate(config)

        assert m1.config_hash == m2.config_hash
        assert m1.data_version == m2.data_version
        assert m1.strategy_params_hash == m2.strategy_params_hash

    def test_deterministic_without_seed(self):
        """Engine must be deterministic even without explicit random seed.
        (No random operations in BAR_CLOSE mode with fixed data.)
        """
        config = BacktestConfig(...)  # no random_seed
        result1 = BacktestRunner(config).run()
        result2 = BacktestRunner(config).run()
        assert result1.trades == result2.trades
```

### 18.6 Strategy Isolation Tests (MANDATORY)

```python
class TestStrategyIsolation:
    """Verify strategies cannot affect each other or the engine."""

    def test_strategy_cannot_modify_bars(self):
        """Strategy must not be able to mutate BarSeries."""
        bars = BarSeries(...)  # immutable tuple
        view = ReplayView(ReplayCore(bars))
        strategy = TopBottomStrategy()

        # Strategy tries to modify bar
        with pytest.raises(TypeError):
            view.bars[0] = OHLCV(...)  # frozen dataclass or tuple

    def test_strategy_cannot_modify_account(self):
        """Strategy PortfolioView must be read-only."""
        portfolio = PortfolioView(account_state)
        # Strategy tries to modify balance
        with pytest.raises(AttributeError):
            portfolio.balance = 999999

    def test_strategy_cannot_access_replay_core(self):
        """Strategy must never see ReplayCore, only ReplayView."""
        strategy = AccessCheckingStrategy()
        runner = BacktestRunner(config, strategy=strategy)
        runner.run()

        assert strategy.replay_core_accessed is False

    def test_trustledger_provider_isolation(self):
        """PredictionProvider must not access engine internals."""
        provider = AccessCheckingProvider()
        runner = BacktestRunner(config, prediction_provider=provider)
        runner.run()

        assert provider.replay_core_accessed is False
        assert provider.execution_simulator_accessed is False
        assert provider.portfolio_risk_accessed is False
```

### 18.7 Timing Resolution Tests (MANDATORY)

```python
class TestTimingResolution:
    """Verify timing mode affects fill behavior correctly."""

    def test_bar_close_fill_at_next_open(self):
        """BAR_CLOSE mode: market order fills at bar T+1 open."""
        config = BacktestConfig(fill_mode="BAR_CLOSE", ...)
        bars = [bar_0, bar_1, bar_2]
        order = Order(side="BUY", size=0.01)
        fill = ExecutionSimulator(config.execution).fill_market(order, bar_0, bar_1)
        assert fill.price == bar_1.open

    def test_bar_close_sl_tp_resolved_on_next_bar(self):
        """BAR_CLOSE mode: SL/TP resolved using bar T+1 data."""
        position = Position(side="BUY", sl=1.0800, tp=1.0900)
        bar_t1 = OHLCV(low=1.0790, high=1.0910)
        result = ExecutionSimulator(config.execution).resolve_sl_tp(position, bar_t1)
        assert result[0] == "SL"  # SL hit first (conservative)

    def test_intrabar_not_implemented_yet(self):
        """INTRABAR mode should raise NotImplementedError until Phase 10H+."""
        config = BacktestConfig(fill_mode="INTRABAR", ...)
        with pytest.raises(NotImplementedError):
            BacktestRunner(config).run()
```

### 18.8 Reference Test Cases

```python
# Test 1: Fill at next bar, not current bar
def test_market_order_fills_at_next_bar_open():
    bars = [bar_0, bar_1, bar_2]
    order = Order(side="BUY", size=0.01)
    fill = simulator.fill_market(order, bar_0, bar_1)
    assert fill.price == bar_1.open

# Test 2: SL before TP (conservative)
def test_sl_before_tp_when_both_crossed():
    position = Position(side="BUY", sl=1.0800, tp=1.0900)
    bar = OHLCV(low=1.0790, high=1.0910)  # both SL and TP crossed
    result = simulator.resolve_sl_tp(position, bar)
    assert result[0] == "SL"  # SL first

# Test 3: No lookahead in strategy
def test_strategy_cannot_access_future_bars():
    # Strategy tries to read data[idx+5]
    # Should fail or be blocked by ReplayView
    ...

# Test 4: Reproducibility
def test_same_config_same_result():
    result1 = BacktestRunner(config).run()
    result2 = BacktestRunner(config).run()
    assert result1.trades == result2.trades
    assert result1.equity_curve == result2.equity_curve

# Test 5: TopBottomEA entry conditions
def test_top_bottom_ea_buy_entry():
    # Simulate BB squeeze + WPR oversold
    # Verify strategy emits BUY order
    ...

# Test 6: ReplayView has no peek_next
def test_replay_view_no_peek_next():
    view = ReplayView(mock_core)
    assert not hasattr(view, 'peek_next')

# Test 7: ExecutionSimulator only receiver of next_bar
def test_only_execution_gets_next_bar():
    tracker = DataAccessTracker()
    runner = BacktestRunner(config, data_tracker=tracker)
    runner.run()
    next_bar_calls = [a for a in tracker.log if a.data == 'next_bar']
    assert all(a.caller == 'ExecutionSimulator.fill_market' for a in next_bar_calls)

# Test 8: Experiment manifest present in results
def test_experiment_manifest_generated():
    result = BacktestRunner(config).run()
    assert result.manifest is not None
    assert result.manifest.experiment_id != ""
    assert result.manifest.config_hash != ""
```

---

## 19. MT5 Validation Boundary

### 19.1 Architecture

```
TrustLedger Backtester (PRIMARY)
  │
  ├── Research result: "Strategy X with TrustLedger filter
  │   improves win rate by Y% on EURUSD 2024-2025"
  │
  ▼
MT5 Strategy Tester (VALIDATION)
  │
  ├── Validate: "Same strategy produces similar results
  │   in MT5's fill model on the same data period"
  │
  ▼
Demo/Live (PRODUCTION)
```

### 19.2 Validation Protocol

1. **Export strategy parameters** from TrustLedger backtest
2. **Implement strategy in MQL5** (or use precomputed prediction file)
3. **Run MT5 Strategy Tester** on same period with same execution config
4. **Compare results:**
   - Total return: within ±15% (different fill models)
   - Trade count: within ±10%
   - Max drawdown: within ±20%
   - Win rate: within ±5%
5. **If divergent:** Investigate fill model differences, not strategy quality

### 19.3 What MT5 Validates

| Aspect | TrustLedger | MT5 | Agreement Required |
|--------|-------------|-----|-------------------|
| Signal generation | Python | MQL5 | Exact (same logic) |
| Fill timing | Next-bar / intrabar | Strategy Tester | Approximate |
| Spread model | Configurable | Broker data | Match config |
| Commission | Configurable | Broker data | Match config |
| Slippage | Configurable | Built-in | Match config |
| Swap | Daily rollover | Broker data | Match config |

### 19.4 What MT5 Does NOT Validate

- TrustLedger prediction accuracy (Python-only)
- Walk-forward optimization (MT5 doesn't support)
- PBO analysis (MT5 doesn't support)
- Multi-strategy portfolio optimization
- ML model comparison (RF vs EDL-K2)

---

## 20. Existing Component Reuse

### 20.1 Components to REUSE Directly

| Component | Location | Reuse As |
|-----------|----------|----------|
| `OHLCVBar` | `state/replay_state.py` | Data model |
| `Order`, `Fill` | `engine/fill_simulation.py` | Execution model |
| `simulate_fill()` | `engine/fill_simulation.py` | Fill function |
| `resolve_position_exit()` | `engine/fill_simulation.py` | SL/TP resolution |
| `resolve_pending_trigger()` | `engine/fill_simulation.py` | Pending order trigger |
| `control_ticks()` | `engine/tick_generator.py` | Intrabar fill support |
| `AccountConfig` | `engine/account_config.py` | Execution config |
| `Position`, `ClosedTrade`, `PendingOrder` | `engine/replay_engine.py` | Position model |
| `MultiTimeframeEDL` | `layer3_regime/multi_tf_edl.py` | Prediction provider |
| `extract_features()` | `layer3_regime/multi_tf_features.py` | Feature extraction |
| `compute_pbo()` | `layer2_validation/pbo.py` | Optimization validation |
| `fractional_kelly_size()` | `layer4_calibration/engine.py` | Kelly sizing |

### 20.2 Components to REFACOR

| Component | Location | Refactor Into |
|-----------|----------|--------------|
| `ReplayEngine` | `engine/replay_engine.py` | Split into `ReplayCore` (stepping) + `MechanismChain` (patent) + `BlockedLedger` (shadows) |
| `AlgoBacktestRunner` | `engine/algo_backtest_runner.py` | Generalize into `BacktestRunner` with `Strategy` interface |
| `Strategy` ABC | `engine/algo_backtest_runner.py` | Extend to accept `ReplayView` instead of raw bar |
| `Portfolio` | `engine/algo_backtest_runner.py` | Rename to `PortfolioView`, add margin/exposure |
| `BacktestReport` | `engine/algo_backtest_runner.py` | Extend with MAE/MFE, signal metrics |

### 20.3 Components to CREATE NEW

| Component | Purpose |
|-----------|---------|
| `DataEngine` | Data loading, validation, gap detection |
| `BarSeries` | Immutable validated bar sequence |
| `ReplayView` | Read-only replay facade for strategies |
| `SignalFilter` | TrustLedger prediction filter layer |
| `PredictionProvider` (ABC) | Abstract prediction interface |
| `EDLPredictionProvider` | TrustLedger EDL inference wrapper |
| `RFPredictionProvider` | Random Forest inference wrapper |
| `PortfolioRiskEngine` | Position sizing, risk limits |
| `PositionSizer` (ABC) | Abstract sizing strategy |
| `OptimizationEngine` | Grid/random/walk-forward |
| `AnalyticsEngine` | Financial + MAE/MFE + signal metrics |
| `VisualizationEngine` | Chart generation + HTML report |

---

## 21. Phased Implementation Plan

### Phase 10A: DataEngine + ReplayCore (Foundation)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/data_engine.py` — DataEngine with CSV/Parquet loading
- `backtest/bar_series.py` — BarSeries, DataValidationReport
- `backtest/replay_core.py` — ReplayCore with stepping/seeking
- `backtest/replay_view.py` — ReplayView read-only facade
- Tests: 30+ tests for data validation, stepping, causality

**Reuse from existing:**
- `OHLCVBar` from `state/replay_state.py`
- Gap detection logic from `scripts/generate_multi_tf_data.py`
- Binary search from `engine/replay_engine.py` → `_binary_search()`

### Phase 10B: ExecutionSimulator + PortfolioRisk (Execution)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/execution.py` — ExecutionSimulator with spread/commission/swap
- `backtest/portfolio.py` — PortfolioRiskEngine with sizing models
- `backtest/sizing.py` — FixedLot, RiskPercent, Kelly, Compounding sizers
- Tests: 40+ tests for fills, SL/TP, commission, margin, sizing

**Reuse from existing:**
- `fill_simulation.py` (pure functions, reuse directly)
- `account_config.py` (ExecutionConfig)
- `_calc_pnl()`, `_equity()` from `replay_engine.py`

### Phase 10C: Strategy + TrustLedger Integration (Strategy)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/strategy.py` — Strategy ABC, StrategyRegistry
- `backtest/top_bottom.py` — TopBottomStrategy (Python port)
- `backtest/signals.py` — SignalFilter, PredictionProvider
- `backtest/providers.py` — EDLPredictionProvider, RFPredictionProvider
- Tests: 25+ tests for strategy logic, signal filtering, providers

**Reuse from existing:**
- `Strategy` ABC from `algo_backtest_runner.py`
- `MultiTimeframeEDL` from `layer3_regime/multi_tf_edl.py`
- `extract_features()` from `layer3_regime/multi_tf_features.py`

### Phase 10D: BacktestRunner + Analytics (Core Engine)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/runner.py` — BacktestRunner (orchestrates everything)
- `backtest/analytics.py` — AnalyticsEngine with all metrics
- `backtest/mae_mfe.py` — MAE/MFE computation
- Tests: 30+ tests for runner integration, metric computation

**Reuse from existing:**
- `get_metrics()` from `replay_engine.py` (extract into AnalyticsEngine)
- `BacktestReport` from `algo_backtest_runner.py` (extend)
- `compute_pbo()` from `layer2_validation/pbo.py`

### Phase 10E: OptimizationEngine (Optimization)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/optimization.py` — GridSearch, RandomSearch, WalkForward
- `backtest/param_space.py` — ParamSpace definitions
- Tests: 20+ tests for optimization, parameter locking, walk-forward

**Reuse from existing:**
- Walk-forward logic from `scripts/phase8_head_to_head.py`
- PBO from `layer2_validation/pbo.py`

### Phase 10F: VisualizationEngine (Reporting)

**Duration:** ~2-3 days
**Deliverables:**
- `backtest/visualization.py` — Chart generation
- `backtest/report.py` — HTML report generation
- Tests: 15+ tests for chart generation, report content

### Phase 10G: Integration Testing + First Experiment

**Duration:** ~2-3 days
**Deliverables:**
- Full integration test suite
- First experiment: TopBottomEA vs TopBottomEA + RF vs TopBottomEA + EDL-K2
- `EXPERIMENT_001_REPORT.md` — Results and analysis
- Tests: 10+ integration tests

**Total estimated duration:** 14-21 days

---

## 22. Architecture Consistency Gate

Before any implementation code is written (Phase 10A+), this gate MUST pass.
Every item must be verified. If any check fails, the architecture must be
revised before proceeding.

### 22.1 Internal Consistency Checklist

| # | Check | Status |
|---|-------|--------|
| 1 | 9 modules defined with clear interfaces | [ ] |
| 2 | Module dependencies are acyclic (no circular imports) | [ ] |
| 3 | DataEngine produces immutable BarSeries | [ ] |
| 4 | ReplayCore exposes peek_next() as internal-only (not on ReplayView) | [ ] |
| 5 | ReplayView has NO future-data access methods | [ ] |
| 6 | ExecutionSimulator receives next_bar as explicit parameter only | [ ] |
| 7 | PredictionProvider receives history (bars ≤ T) only | [ ] |
| 8 | Strategy receives ReplayView (not ReplayCore) | [ ] |
| 9 | AnalyticsEngine runs post-hoc (after replay completes) | [ ] |
| 10 | BarSeries is immutable (frozen dataclass or tuple) | [ ] |

### 22.2 Causality Rules Consistency

| # | Rule | Enforcement |
|---|------|-------------|
| 1 | No module accesses data[T+k] for k>0 during replay | ReplayView blocks, tests verify |
| 2 | peek_next() is internal to ReplayCore only | Not on ReplayView interface |
| 3 | next_bar passed only to fill_market() | BacktestRunner orchestration |
| 4 | PredictionProvider.history ≤ T | Test: max(history.index) ≤ T |
| 5 | Strategy cannot modify BarSeries | Frozen dataclass + read-only view |
| 6 | Strategy cannot modify account state | PortfolioView is read-only |

### 22.3 BAR_CLOSE Timing Consistency

| # | Check | Status |
|---|-------|--------|
| 1 | BAR_CLOSE defined as canonical mode for first experiment | [ ] |
| 2 | Causal sequence documented: Bar T closes → indicators → prediction → order → fill at T+1 | [ ] |
| 3 | Distinction from original MQL5 OnTick() explicitly documented | [ ] |
| 4 | INTRABAR/TICK modes defined but NOT implemented in Phase 10A-10G | [ ] |
| 5 | BAR_CLOSE is fully deterministic (no random tick generation) | [ ] |
| 6 | BacktestConfig.fill_mode defaults to "BAR_CLOSE" (not "intrabar") | [ ] |

### 22.4 Future-Data Access Structural Blocking

| # | Module | Future Data Access | Blocked How |
|---|--------|-------------------|-------------|
| 1 | DataEngine | None (produces immutable data) | BarSeries frozen |
| 2 | ReplayCore | peek_next() (internal) | Not on public interface |
| 3 | ReplayView | None | No peek_next() method |
| 4 | Strategy | None (gets ReplayView) | Structural: ReplayView has no future access |
| 5 | PredictionProvider | None (gets history ≤ T) | Interface contract |
| 6 | ExecutionSimulator | next_bar (explicit param) | Only fill_market() receives it |
| 7 | PortfolioRiskEngine | None (post-fill only) | Receives Fill, not bars |
| 8 | AnalyticsEngine | None (post-hoc) | Runs after replay |
| 9 | OptimizationEngine | None (orchestrates runners) | Calls BacktestRunner |

### 22.5 Reproducibility Consistency

| # | Check | Status |
|---|-------|--------|
| 1 | ExperimentManifest captures all reproducibility metadata | [ ] |
| 2 | Manifest includes: git_commit, config_hash, data_version, model_version | [ ] |
| 3 | Manifest includes: random_seed, python_version, dependency_versions | [ ] |
| 4 | Manifest generated automatically at start of every run | [ ] |
| 5 | Manifest stored with results (JSON) | [ ] |
| 6 | Manifest included in report HTML | [ ] |
| 7 | Reproducibility test: same config → same trades | [ ] |
| 8 | Deterministic without explicit seed (BAR_CLOSE mode) | [ ] |

### 22.6 Visualization Data Contracts

| # | Check | Status |
|---|-------|--------|
| 1 | DashboardData is JSON-serializable | [ ] |
| 2 | Data contracts defined before rendering framework | [ ] |
| 3 | Rendering framework is swappable (matplotlib/Plotly) | [ ] |
| 4 | Interactive HTML is optional (graceful fallback to PNGs) | [ ] |
| 5 | DashboardData always generated regardless of rendering | [ ] |

### 22.7 Test Coverage Requirements

| Category | Required Tests | Status |
|----------|---------------|--------|
| Causality (18.3) | 4+ tests | [ ] |
| BAR_CLOSE timing (18.4) | 3+ tests | [ ] |
| Reproducibility (18.5) | 4+ tests | [ ] |
| Strategy isolation (18.6) | 4+ tests | [ ] |
| Timing resolution (18.7) | 3+ tests | [ ] |
| Module unit tests (18.2) | 50+ tests | [ ] |
| Integration (18.2) | 10+ tests | [ ] |
| **Total** | **78+ tests** | [ ] |

### 22.8 First Experiment Unchanged

The first canonical experiment remains:

| Variant | Description | Purpose |
|---------|-------------|---------|
| A | Original TopBottomEA (no filter) | Baseline |
| B | TopBottomEA + RF VOL_EXPANSION filter | RF incremental info |
| C | TopBottomEA + EDL-K2 VOL_EXPANSION filter | EDL incremental info |

**Primary research question:** Does TrustLedger prediction add incremental
predictive information to an existing EA strategy?

**NOT asking:** Is the strategy profitable? (Profitability is strategy design,
not TrustLedger integration.)

### 22.9 Architecture Approval

Once all checks pass, the architecture is APPROVED for implementation.
Any subsequent change requires re-running this gate.

```
Architecture Consistency Gate: [PASS/FAIL]
Verified by: [name]
Date: [date]
Approved for implementation: [yes/no]
```

---

## Appendix A: File Structure

```
backtest/
  __init__.py
  config.py               # BacktestConfig, RiskConfig, OptimizationConfig
  data_engine.py          # DataEngine, BarSeries, DataValidationReport
  bar_series.py           # BarSeries, GapInfo
  replay_core.py          # ReplayCore, ReplayCursor
  replay_view.py          # ReplayView (read-only facade)
  execution.py            # ExecutionSimulator
  portfolio.py            # PortfolioRiskEngine, AccountState
  sizing.py               # PositionSizer implementations
  strategy.py             # Strategy ABC, StrategyRegistry
  top_bottom.py           # TopBottomStrategy
  signals.py              # SignalFilter, PredictionProvider
  providers.py            # EDLPredictionProvider, RFPredictionProvider
  runner.py               # BacktestRunner
  analytics.py            # AnalyticsEngine, FinancialMetrics
  mae_mfe.py              # MAE/MFE computation
  optimization.py         # OptimizationEngine, GridSearch, RandomSearch, WalkForward
  param_space.py          # ParamSpace
  visualization.py        # VisualizationEngine
  report.py               # ReportBundle, HTML generation
  models.py               # Order, Fill, Position, ClosedTrade, Prediction

tests/
  test_data_engine.py
  test_replay_core.py
  test_execution.py
  test_portfolio.py
  test_sizing.py
  test_strategy.py
  test_top_bottom.py
  test_signals.py
  test_providers.py
  test_runner.py
  test_analytics.py
  test_mae_mfe.py
  test_optimization.py
  test_visualization.py
  test_lookahead.py
  test_integration.py

experiments/
  experiment_001/
    config.json
    results.json
    charts/
    report.html
```

---

## Appendix B: Migration Path from Existing Code

### Step 1: Extract pure functions (no breaking changes)
- Move `fill_simulation.py` functions to `backtest/execution.py`
- Move `account_config.py` to `backtest/config.py`
- Move `tick_generator.py` to `backtest/execution.py`

### Step 2: Refactor ReplayEngine (breaking changes)
- Split `ReplayEngine` into `ReplayCore` + `MechanismChain` wrapper
- `ReplayCore` handles stepping, fills, positions
- `MechanismChain` handles patent pipeline (optional, not required for backtest)

### Step 3: Generalize AlgoBacktestRunner
- Replace `AlgoBacktestRunner` with `BacktestRunner`
- New `Strategy` ABC uses `ReplayView` instead of raw bar
- `Portfolio` renamed to `PortfolioView`

### Step 4: Add new modules
- DataEngine, OptimizationEngine, AnalyticsEngine, VisualizationEngine
- TrustLedger integration layer

### Step 5: Deprecate old runner
- Mark `algo_backtest_runner.py` as deprecated
- Redirect imports to new `backtest/` package
- Keep old code for reference until migration complete
