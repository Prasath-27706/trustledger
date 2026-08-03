"""
Layer 5 — MT5 Account Ingestion Agent
Concrete implementation of AccountAgent communicating with MT5 terminal via REST bridge.
"""
import os
import requests
import logging
from typing import Optional
from .account_agent import AccountAgent, AccountState, ComplianceConstraints

logger = logging.getLogger(__name__)


class MT5AccountAgent(AccountAgent):
    """
    MT5 Account Agent.
    Polls live account balances and open positions from MT5 terminals via an HTTP REST bridge.
    """
    def __init__(self, account_id: str, constraints: ComplianceConstraints, bridge_url: Optional[str] = None) -> None:
        super().__init__(account_id, constraints)
        self.bridge_url = bridge_url or os.getenv("MT5_BRIDGE_URL", "http://localhost:8001")

    def refresh_state(self) -> AccountState:
        """
        Polls the MT5 REST bridge to query live equity, balance, open positions, and daily PnL.
        Bumps the state version upon any change to trigger Layer 6 stale-state recovery if needed.
        """
        url = f"{self.bridge_url}/account"
        params = {"account_id": self.account_id}

        try:
            response = requests.get(url, params=params, timeout=5)
            if response.status_code == 200:
                data = response.json()
                
                # Extract values from payload
                equity = float(data.get("equity", self._state.equity))
                balance = float(data.get("balance", 0.0))
                open_positions = data.get("open_positions", {})  # dict[instrument, size]
                daily_pnl = float(data.get("daily_pnl", 0.0))

                # Detect state change to bump version
                changed = (
                    self._state.equity != equity or
                    self._state.open_positions != open_positions or
                    self._state.daily_pnl != daily_pnl
                )

                if changed:
                    self._state.equity = equity
                    self._state.open_positions = open_positions
                    self._state.daily_pnl = daily_pnl
                    self._state.version += 1
                    logger.info(f"MT5 AccountState changed. Account: {self.account_id}, Version: {self._state.version}")
            else:
                logger.warning(f"MT5 bridge returned non-200 status: {response.status_code}")
        except Exception as e:
            logger.error(f"Failed to refresh state from MT5 bridge: {e}")

        return self._state
