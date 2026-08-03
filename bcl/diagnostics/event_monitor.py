"""
BCL Diagnostics Infrastructure — EventMonitor & TickLogger
Subscribes to BclEventBus channels and validates event telemetry during testing.
Refinement 3 Enforced: Validates BCL vertical slice in-process without requiring frontend UI.
"""

import logging
from typing import List, Any
from bcl.core.event_bus.event_bus import BclEventBus, EventChannel
from bcl.core.models.market_data import Tick

logger = logging.getLogger("bcl.diagnostics.event_monitor")


class EventMonitor:
    """
    Validation monitor subscribing to BclEventBus.
    Captures connection, market data, and account events for verification.
    """

    def __init__(self, event_bus: BclEventBus):
        self._event_bus = event_bus
        self.received_ticks: List[Tick] = []
        self.connection_events: List[dict] = []
        self.account_events: List[dict] = []

        # Subscribe to all channels
        self._event_bus.subscribe(EventChannel.MARKET_DATA, self._on_market_data_event)
        self._event_bus.subscribe(EventChannel.CONNECTION, self._on_connection_event)
        self._event_bus.subscribe(EventChannel.ACCOUNT, self._on_account_event)

    def _on_market_data_event(self, event_type: str, data: Any) -> None:
        if event_type == "TickReceived" and isinstance(data, Tick):
            self.received_ticks.append(data)
            logger.info(f"[TickLogger] Live Tick Received: {data.symbol_id} | Bid: {data.bid:.5f} | Ask: {data.ask:.5f} | Last: {data.last:.5f} | Seq: {data.sequence_id}")

    def _on_connection_event(self, event_type: str, data: Any) -> None:
        self.connection_events.append({"event_type": event_type, "data": data})
        logger.info(f"[EventMonitor] Connection Event: {event_type} -> {data}")

    def _on_account_event(self, event_type: str, data: Any) -> None:
        self.account_events.append({"event_type": event_type, "data": data})
        logger.info(f"[EventMonitor] Account Event: {event_type} -> {data}")

    def reset(self) -> None:
        self.received_ticks.clear()
        self.connection_events.clear()
        self.account_events.clear()
