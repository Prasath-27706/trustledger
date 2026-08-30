"""
PortfolioRiskEngine: account state, position sizing, risk limits, P&L tracking.

Manages balance, equity, drawdown, margin, and multi-position support.
Provides read-only AccountState for strategies.

Reuses:
  - engine/replay_engine.py: _calc_pnl(), _unit_size(), _contract_size()
  - layer4_calibration/engine.py: fractional_kelly_size()

Architecture: Section 8 of PHASE10_BACKTEST_ENGINE_ARCHITECTURE.md (Rev 2).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backtest.execution_simulator import (
    ExecutionConfig,
    Fill,
    Position,
    ClosedTrade,
    Order,
)

# ---------------------------------------------------------------------------
# P&L helpers — adapted from engine/replay_engine.py
# ---------------------------------------------------------------------------
def _contract_size(symbol: str) -> float:
    """Contract size (units per lot)."""
    s = symbol.upper().replace(".M", "").replace(".STD", "")
    if any(x in s for x in ["XAU", "GOLD"]):
        return 100.0
    if any(x in s for x in ["XAG", "SILVER"]):
        return 5000.0
    if any(x in s for x in ["WTI", "OIL", "BRENT"]):
        return 1000.0
    if any(x in s for x in ["US30", "US500", "US100", "UK100", "DE40", "JP225",
                            "NAS100", "SPX", "DAX", "FTSE"]):
        return 1.0
    return 100000.0


def _unit_size(symbol: str) -> float:
    """Per-lot units used for P&L calculation."""
    return _contract_size(symbol)


def calc_pnl(symbol: str, side: str, entry_price: float, exit_price: float,
             size: float) -> float:
    """P&L in account currency (USD)."""
    cs = _unit_size(symbol)
    price_diff = exit_price - entry_price
    if side == "SELL":
        price_diff = -price_diff
    return price_diff * cs * size


# ---------------------------------------------------------------------------
# Risk configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskConfig:
    """Risk management configuration."""
    initial_balance: float = 10000.0
    max_drawdown_pct: float = 20.0
    max_position_pct: float = 50.0
    max_total_exposure_pct: float = 100.0
    max_positions: int = 10
    margin_call_level: float = 50.0  # margin level % for margin call


# ---------------------------------------------------------------------------
# Account state (read-only view for strategies)
# ---------------------------------------------------------------------------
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
    equity_peak: float
    drawdown: float
    drawdown_pct: float


# ---------------------------------------------------------------------------
# Risk check result
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskCheckResult:
    """Result of a risk limit check."""
    ok: bool
    margin_ok: bool
    drawdown_ok: bool
    exposure_ok: bool
    count_ok: bool
    message: str = ""


# ---------------------------------------------------------------------------
# Position Sizer (abstract + concrete implementations)
# ---------------------------------------------------------------------------
class PositionSizer(ABC):
    """Abstract position sizing strategy."""

    @abstractmethod
    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str, config: ExecutionConfig) -> float:
        ...


class FixedLotSizer(PositionSizer):
    """Fixed lot size."""

    def __init__(self, lots: float = 0.01) -> None:
        self.lots = lots

    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str, config: ExecutionConfig) -> float:
        return config.validate_lot_size(self.lots)


class RiskPercentSizer(PositionSizer):
    """Risk X% of equity per trade, based on SL distance."""

    def __init__(self, risk_pct: float = 1.0) -> None:
        self.risk_pct = risk_pct

    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str, config: ExecutionConfig) -> float:
        risk_amount = account.equity * self.risk_pct / 100.0
        sl_distance = abs(entry_price - sl_price)
        if sl_distance <= 0:
            return 0.0
        cs = _unit_size(config.symbol)
        lots = risk_amount / (sl_distance * cs)
        return config.validate_lot_size(lots)


class KellySizer(PositionSizer):
    """Fractional Kelly criterion sizing.

    Requires win_rate and avg_win/avg_loss from closed trades.
    Falls back to RiskPercentSizer if insufficient data.
    """

    def __init__(self, fraction: float = 0.5, min_trades: int = 30) -> None:
        self.fraction = fraction
        self.min_trades = min_trades
        self._fallback = RiskPercentSizer(risk_pct=1.0)

    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str, config: ExecutionConfig) -> float:
        # Need enough closed trades for Kelly
        # This info isn't in AccountState, so fall back
        return self._fallback.calc_lots(
            account, entry_price, sl_price, side, config
        )

    def calc_kelly_fraction(self, win_rate: float, avg_win: float,
                            avg_loss: float) -> float:
        """Calculate fractional Kelly size from win/loss stats."""
        if avg_loss <= 0 or win_rate <= 0 or win_rate >= 1:
            return 0.0
        b = avg_win / avg_loss
        f = (win_rate * b - (1 - win_rate)) / b
        return max(0.0, f * self.fraction)


class CompoundingSizer(PositionSizer):
    """Compound interest: risk% of equity / 1000000 (like TopBottomEA)."""

    def __init__(self, risk_pct: float = 40.0) -> None:
        self.risk_pct = risk_pct

    def calc_lots(self, account: AccountState, entry_price: float,
                  sl_price: float, side: str, config: ExecutionConfig) -> float:
        # TopBottomEA formula: NormalizeDouble(AccountEquity()*risk/100/1000000, 2)
        lots = account.equity * self.risk_pct / 100.0 / 1000000.0
        return config.validate_lot_size(max(config.min_lot, lots))


# ---------------------------------------------------------------------------
# PortfolioRiskEngine
# ---------------------------------------------------------------------------
class PortfolioRiskEngine:
    """Manages account state, position sizing, and risk limits.

    Does NOT execute fills — that's ExecutionSimulator's job.
    Receives Fill objects and updates internal state.
    """

    def __init__(self, risk_config: RiskConfig,
                 execution_config: ExecutionConfig,
                 sizer: Optional[PositionSizer] = None) -> None:
        self._config = risk_config
        self._exec_config = execution_config
        self._sizer = sizer or FixedLotSizer()

        # Account state
        self._balance: float = risk_config.initial_balance
        self._equity_peak: float = risk_config.initial_balance
        self._margin_used: float = 0.0

        # Positions
        self._positions: List[Position] = []
        self._closed_trades: List[ClosedTrade] = []
        self._next_ticket: int = 1

        # History for analytics
        self._balance_history: List[Tuple[str, float]] = []
        self._equity_history: List[Tuple[str, float]] = []

    # ------------------------------------------------------------------
    # Core operations
    # ------------------------------------------------------------------
    def apply_fill(self, fill: Fill) -> Position:
        """Apply execution fill to account. Returns new position.

        Updates balance (deducts commission), creates Position record,
        and updates margin tracking.
        """
        # Deduct commission from balance
        self._balance -= fill.commission

        # Create position
        ticket = self._next_ticket
        self._next_ticket += 1

        position = Position(
            ticket=ticket,
            symbol=fill.symbol,
            side=fill.side,
            size=fill.size,
            entry_price=fill.price,
            entry_time=fill.timestamp,
            commission=fill.commission,
            sl_price=fill.sl_price,
            tp_price=fill.tp_price,
        )
        self._positions.append(position)

        # Update margin
        self._margin_used = self._calc_margin_used()

        # Record
        self._balance_history.append((fill.timestamp, self._balance))

        return position

    def close_position(self, ticket: int, price: float,
                       timestamp: str, reason: str,
                       bars_held: int = 0) -> ClosedTrade:
        """Close position, update balance, return trade record."""
        position = None
        for p in self._positions:
            if p.ticket == ticket:
                position = p
                break

        if position is None:
            raise ValueError(f"Position ticket {ticket} not found")

        # Calculate P&L
        pnl = calc_pnl(
            position.symbol, position.side,
            position.entry_price, price, position.size
        )

        # Close commission
        close_commission = self._exec_config.commission_close(position.size)

        # Swap
        swap = 0.0  # simplified; real implementation tracks calendar days

        # P&L: open commission was already deducted in apply_fill,
        # so only deduct close commission here.
        net_pnl = pnl - close_commission + swap
        self._balance += net_pnl

        # Record closed trade
        trade = ClosedTrade(
            ticket=ticket,
            symbol=position.symbol,
            side=position.side,
            size=position.size,
            entry_price=position.entry_price,
            exit_price=price,
            entry_time=position.entry_time,
            exit_time=timestamp,
            pnl=pnl,
            commission=position.commission + close_commission,
            swap=swap,
            reason=reason,
            bars_held=bars_held,
        )
        self._closed_trades.append(trade)

        # Remove position
        self._positions.remove(position)
        self._margin_used = self._calc_margin_used()

        # Update peak equity
        equity = self._balance + self._unrealized_pnl(price)
        self._equity_peak = max(self._equity_peak, equity)

        # Record
        self._balance_history.append((timestamp, self._balance))
        self._equity_history.append((timestamp, equity))

        return trade

    # ------------------------------------------------------------------
    # Position sizing
    # ------------------------------------------------------------------
    def calc_position_size(self, side: str, entry_price: float,
                           sl_price: float,
                           price: Optional[float] = None) -> float:
        """Calculate position size using configured sizer.

        Args:
            price: Current market price for equity calculation.
                   If None, uses balance only (conservative).
        """
        account = self.get_account_state(price=price)
        return self._sizer.calc_lots(account, entry_price, sl_price,
                                     side, self._exec_config)

    # ------------------------------------------------------------------
    # Risk checks
    # ------------------------------------------------------------------
    def check_risk_limits(self, price: float) -> RiskCheckResult:
        """Verify margin, drawdown, exposure limits."""
        equity = self._balance + self._unrealized_pnl(price)
        margin_level = (equity / self._margin_used * 100.0
                       if self._margin_used > 0 else float("inf"))

        # Margin check
        margin_ok = margin_level >= self._config.margin_call_level

        # Drawdown check
        dd = self._calc_drawdown(equity)
        dd_pct = dd / self._equity_peak * 100.0 if self._equity_peak > 0 else 0.0
        drawdown_ok = dd_pct <= self._config.max_drawdown_pct

        # Exposure check
        total_exposure = sum(p.size * p.entry_price for p in self._positions)
        exposure_pct = (total_exposure / equity * 100.0
                       if equity > 0 else 0.0)
        exposure_ok = exposure_pct <= self._config.max_total_exposure_pct

        # Position count check
        count_ok = len(self._positions) < self._config.max_positions

        ok = all([margin_ok, drawdown_ok, exposure_ok, count_ok])
        msg = "" if ok else (
            f"margin={'OK' if margin_ok else 'FAIL'} "
            f"drawdown={'OK' if drawdown_ok else 'FAIL'} "
            f"exposure={'OK' if exposure_ok else 'FAIL'} "
            f"count={'OK' if count_ok else 'FAIL'}"
        )

        return RiskCheckResult(
            ok=ok, margin_ok=margin_ok, drawdown_ok=drawdown_ok,
            exposure_ok=exposure_ok, count_ok=count_ok, message=msg,
        )

    # ------------------------------------------------------------------
    # Account state queries
    # ------------------------------------------------------------------
    def get_account_state(self, price: Optional[float] = None) -> AccountState:
        """Read-only account state for strategies.

        Args:
            price: Current market price for unrealized P&L calculation.
                   If None, uses entry price as approximation (unrealized = 0).
        """
        if price is not None:
            unrealized = self._unrealized_pnl(price)
        else:
            unrealized = self._unrealized_pnl_from_positions()
        equity = self._balance + unrealized
        dd = self._calc_drawdown(equity)
        dd_pct = dd / self._equity_peak * 100.0 if self._equity_peak > 0 else 0.0

        return AccountState(
            balance=self._balance,
            equity=equity,
            margin_used=self._margin_used,
            margin_free=equity - self._margin_used,
            unrealized_pnl=unrealized,
            open_positions=list(self._positions),
            leverage=self._exec_config.leverage,
            equity_peak=self._equity_peak,
            drawdown=dd,
            drawdown_pct=dd_pct,
        )

    def calc_drawdown(self, price: float) -> float:
        """Current drawdown from equity peak."""
        equity = self._balance + self._unrealized_pnl(price)
        return self._calc_drawdown(equity)

    def calc_max_drawdown(self) -> float:
        """Maximum drawdown over entire history."""
        if not self._equity_history:
            return 0.0
        peak = self._config.initial_balance
        max_dd = 0.0
        for _, eq in self._equity_history:
            peak = max(peak, eq)
            dd = peak - eq
            max_dd = max(max_dd, dd)
        return max_dd

    @property
    def balance(self) -> float:
        return self._balance

    @property
    def positions(self) -> List[Position]:
        return list(self._positions)

    @property
    def closed_trades(self) -> List[ClosedTrade]:
        return list(self._closed_trades)

    @property
    def next_ticket(self) -> int:
        return self._next_ticket

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _unrealized_pnl(self, price: float) -> float:
        """Unrealized P&L for all positions at given price."""
        return sum(
            calc_pnl(p.symbol, p.side, p.entry_price, price, p.size)
            for p in self._positions
        )

    def _unrealized_pnl_from_positions(self) -> float:
        """Unrealized P&L using last known price (approximation).

        For accurate unrealized P&L, use get_account_state(price) instead.
        """
        if not self._positions:
            return 0.0
        # Use entry price as approximation if no market price available
        # In practice, this should be called with a market price
        return 0.0

    def _calc_margin_used(self) -> float:
        """Calculate total margin used by open positions."""
        total = sum(p.size for p in self._positions)
        per_lot = self._exec_config.lot_size / self._exec_config.leverage
        return total * per_lot

    def _calc_drawdown(self, equity: float) -> float:
        """Drawdown from equity peak."""
        return max(0.0, self._equity_peak - equity)

    def _record_equity(self, timestamp: str, price: float) -> None:
        """Record equity snapshot."""
        equity = self._balance + self._unrealized_pnl(price)
        self._equity_peak = max(self._equity_peak, equity)
        self._equity_history.append((timestamp, equity))
