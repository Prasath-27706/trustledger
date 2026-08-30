"""
StrategyLayer: generic strategy interface for backtesting.

Strategies receive only ReplayView (no future data) and AccountState
(read-only). They return List[Order] which BacktestRunner passes to
ExecutionSimulator.

Architecture: Section 6 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md (Rev 2).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backtest.execution_simulator import Order
from backtest.replay_view import ReplayView
from backtest.portfolio_risk_engine import AccountState


class Strategy(ABC):
    """Base class for all strategies. Users implement on_data().

    Strategies receive only ReplayView (no future data) and AccountState
    (read-only). They return List[Order] which BacktestRunner passes to
    ExecutionSimulator.
    """

    name: str = "unnamed"

    @abstractmethod
    def on_data(self, view: ReplayView, account: AccountState) -> List[Order]:
        """Called once per bar. Returns orders to execute.

        Args:
            view: Read-only replay state (current bar, history, positions)
            account: Read-only account state (balance, equity, margin)

        Returns:
            List of Order objects (market orders only for BAR_CLOSE mode)
        """
        ...

    def on_start(self, view: ReplayView, bars: "BarSeries") -> None:
        """Called once before replay begins. Initialize indicators, buffers."""
        pass

    def on_stop(self) -> None:
        """Called once after replay ends. Cleanup resources."""
        pass

    def on_trade_closed(self, ticket: int, pnl: float, reason: str) -> None:
        """Called when a position is closed. Optional hook for adaptation."""
        pass


@dataclass(frozen=True)
class StrategyConfig:
    """Immutable strategy configuration for reproducibility."""
    strategy_class: str              # fully qualified class name
    params: Dict[str, Any] = field(default_factory=dict)
    prediction_provider: Optional[str] = None
    prediction_threshold: Optional[float] = None
