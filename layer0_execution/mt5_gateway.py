"""
Layer 0 — MT5 Order Execution Gateway
Interfaces with the MT5 Wine terminal via local HTTP JSON REST requests.
"""
import os
import requests
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class MT5ExecutionGateway:
    """
    Handles order submissions, modifications, and closures by routing
    JSON payloads to a MetaTrader 5 Wine container bridge API.
    """
    def __init__(self, bridge_url: Optional[str] = None) -> None:
        self.bridge_url = bridge_url or os.getenv("MT5_BRIDGE_URL", "http://localhost:8001")

    def submit_order(
        self,
        account_id: str,
        instrument: str,
        side: str,
        size: float,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None
    ) -> Optional[int]:
        """
        Sends an order routing request to the MT5 REST bridge.
        Returns the MT5 ticket as an int if the order executed successfully, None otherwise.
        """
        url = f"{self.bridge_url}/order"
        payload = {
            "account_id": account_id,
            "symbol": instrument.replace("_", ""),
            "side": side.upper(),  # BUY | SELL
            "volume": float(size),
            "stop_loss": stop_loss,
            "take_profit": take_profit
        }

        try:
            response = requests.post(url, json=payload, timeout=8)
            if response.status_code == 200:
                data = response.json()
                if data.get("status") == "success":
                    ticket = data.get("ticket")
                    logger.info(f"MT5 order placed. Ticket: {ticket}")
                    return int(ticket) if ticket is not None else None
                else:
                    logger.error(f"MT5 order rejected: {data.get('reason')}")
            else:
                logger.error(f"MT5 bridge returned non-200 on order: {response.status_code}")
        except Exception as e:
            logger.error(f"Failed to submit order to MT5 bridge: {e}")

        return None

    def close_position(self, account_id: str, instrument: str) -> bool:
        """
        Sends a request to close all active positions for the instrument.
        """
        url = f"{self.bridge_url}/close"
        payload = {
            "account_id": account_id,
            "symbol": instrument.replace("_", "")
        }

        try:
            response = requests.post(url, json=payload, timeout=8)
            if response.status_code == 200:
                data = response.json()
                return data.get("status") == "success"
        except Exception as e:
            logger.error(f"Failed to close position on MT5 bridge: {e}")

        return False

    def modify_position(self, account_id: str, instrument: str, stop_loss: float, take_profit: float) -> bool:
        """
        Modifies active position stop loss and take profit metrics.
        """
        url = f"{self.bridge_url}/modify"
        payload = {
            "account_id": account_id,
            "symbol": instrument.replace("_", ""),
            "stop_loss": float(stop_loss),
            "take_profit": float(take_profit)
        }

        try:
            response = requests.post(url, json=payload, timeout=8)
            if response.status_code == 200:
                data = response.json()
                return data.get("status") == "success"
        except Exception as e:
            logger.error(f"Failed to modify position on MT5 bridge: {e}")

        return False
