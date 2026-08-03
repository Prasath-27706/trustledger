"""
Layer 5 — Account Aggregation: AccountAgent
SRS refs: FR-2, capstone report Section 6 (CCDRR mechanism, step 1)

Each connected account (personal broker, each prop firm) gets exactly one
AccountAgent instance. Critically: an AccountAgent only ever sees its OWN
account's state and constraints — it must never be given a reference to
another account's data. This is what makes the "non-cooperating accounts"
framing true in the software, not just on paper (see DECISIONS.md
2026-07-08 entry on the modular-monolith decision).
"""
from dataclasses import dataclass, field
from abc import ABC, abstractmethod


@dataclass
class ComplianceConstraints:
    max_daily_loss: float | None = None
    max_trailing_drawdown: float | None = None
    max_position_count: int | None = None


@dataclass
class AccountState:
    account_id: str
    equity: float
    open_positions: dict[str, float] = field(default_factory=dict)  # instrument -> net size
    daily_pnl: float = 0.0
    version: int = 0   # bumped on every state change; used for stale-state detection (Layer 6)
    used_risk_budget: float = 0.0  # consumed risk allocation; used by CCDRR netting & PARTIAL sizing


class AccountAgent(ABC):
    """
    Base class — one concrete subclass per broker/prop-firm integration
    (e.g. PersonalBrokerAgent, PropFirmAAgent). Each subclass implements its
    own polling/API logic but exposes the same validate() contract to
    Layer 6.
    """

    def __init__(self, account_id: str, constraints: ComplianceConstraints, max_risk_cap: float = 1.0):
        self.account_id = account_id
        self.constraints = constraints
        self.max_risk_cap = max_risk_cap
        self._state: AccountState = AccountState(account_id=account_id, equity=0.0)

    @abstractmethod
    def refresh_state(self) -> AccountState:
        """Poll the actual broker/prop-firm API and update self._state.
        Must bump self._state.version on any change (stale-state recovery
        depends on this, per capstone report Section 6.1 step 6)."""
        raise NotImplementedError

    def current_state(self) -> AccountState:
        return self._state

    def validate_claim(self, proposed_risk_fraction: float) -> tuple[bool, str]:
        """
        Local-only validation against THIS account's constraints — never
        references any other account. Returns (accepted, reason).
        """
        if self.constraints.max_daily_loss is not None:
            if self._state.daily_pnl <= -abs(self.constraints.max_daily_loss):
                return False, "daily loss limit already breached"

        if self.constraints.max_position_count is not None:
            if len(self._state.open_positions) >= self.constraints.max_position_count:
                return False, "max position count reached"

        return True, "ok"
