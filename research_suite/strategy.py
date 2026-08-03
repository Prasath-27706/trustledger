"""
Research Suite — Strategy Base & Technical Indicators
Provides standard class structure for strategy design and indicators.
"""
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional
from layer1_data.schema import Tick


class Indicator(ABC):
    """Abstract base for custom technical indicators."""
    @abstractmethod
    def update(self, value: float) -> Optional[float]:
        raise NotImplementedError

    @property
    @abstractmethod
    def value(self) -> Optional[float]:
        raise NotImplementedError


class SMA(Indicator):
    """Simple Moving Average (SMA)."""
    def __init__(self, period: int) -> None:
        self.period = period
        self.values: List[float] = []
        self._current: Optional[float] = None

    def update(self, value: float) -> Optional[float]:
        self.values.append(value)
        if len(self.values) > self.period:
            self.values.pop(0)
        
        if len(self.values) == self.period:
            self._current = sum(self.values) / self.period
        else:
            self._current = None
        return self._current

    @property
    def value(self) -> Optional[float]:
        return self._current


class EMA(Indicator):
    """Exponential Moving Average (EMA)."""
    def __init__(self, period: int) -> None:
        self.period = period
        self.k = 2 / (period + 1)
        self._current: Optional[float] = None

    def update(self, value: float) -> Optional[float]:
        if self._current is None:
            self._current = value
        else:
            self._current = (value * self.k) + (self._current * (1 - self.k))
        return self._current

    @property
    def value(self) -> Optional[float]:
        return self._current


class Strategy(ABC):
    """
    Base Strategy Class.
    Extend this to define entry/exit rules and parameter parameters.
    """
    def __init__(self, strategy_id: str, parameters: Optional[Dict[str, Any]] = None) -> None:
        self.strategy_id = strategy_id
        self.parameters = parameters or {}
        self.indicators: Dict[str, Indicator] = {}
        self.positions: Dict[str, float] = {}  # instrument -> size (positive for long, negative for short)
        self.on_start()

    @abstractmethod
    def on_start(self) -> None:
        """Initialize indicators here."""
        raise NotImplementedError

    @abstractmethod
    def on_tick(self, tick: Tick) -> Optional[Dict[str, Any]]:
        """
        Processes a tick.
        Returns a dict representing a signal: {"action": "BUY"|"SELL"|"CLOSE", "size": float, "sl": float, "tp": float}
        or None if no action is taken.
        """
        raise NotImplementedError

    def register_indicator(self, name: str, indicator: Indicator) -> Indicator:
        self.indicators[name] = indicator
        return indicator

    def update_indicators(self, value: float) -> None:
        for ind in self.indicators.values():
            ind.update(value)
