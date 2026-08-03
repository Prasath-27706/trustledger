"""
BCL Core Infrastructure — BclEventBus
Universal Lock-Free Publisher-Subscriber Event Bus.
Single distribution engine for all connectors and platform subscribers.
"""

import logging
import asyncio
from enum import Enum, auto
from typing import Callable, Dict, List, Any

logger = logging.getLogger("bcl.event_bus")


class EventChannel(Enum):
    """Event channel routing categories."""
    CONNECTION = auto()
    MARKET_DATA = auto()
    ACCOUNT = auto()


class BclEventBus:
    """
    Central Event Bus for the Broker Connectivity Layer.
    Connectors publish events directly into channels on this bus.
    """

    def __init__(self):
        self._subscribers: Dict[EventChannel, List[Callable[[str, Any], None]]] = {
            EventChannel.CONNECTION: [],
            EventChannel.MARKET_DATA: [],
            EventChannel.ACCOUNT: []
        }

    def subscribe(self, channel: EventChannel, callback: Callable[[str, Any], None]) -> None:
        """Subscribe a callback handler to an event channel."""
        if channel in self._subscribers:
            if callback not in self._subscribers[channel]:
                self._subscribers[channel].append(callback)
                logger.debug(f"Subscribed callback to channel {channel.name}")

    def unsubscribe(self, channel: EventChannel, callback: Callable[[str, Any], None]) -> None:
        """Unsubscribe a callback handler from an event channel."""
        if channel in self._subscribers and callback in self._subscribers[channel]:
            self._subscribers[channel].remove(callback)
            logger.debug(f"Unsubscribed callback from channel {channel.name}")

    def publish(self, channel: EventChannel, event_type: str, data: Any) -> None:
        """
        Publish an event to all subscribers registered on the target channel.
        Exceptions in subscribers are caught to preserve delivery isolation.
        """
        subscribers = self._subscribers.get(channel, [])
        for cb in list(subscribers):
            try:
                if asyncio.iscoroutinefunction(cb):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(cb(event_type, data))
                    except RuntimeError:
                        asyncio.run(cb(event_type, data))
                else:
                    cb(event_type, data)
            except Exception as err:
                logger.error(f"Error executing subscriber for event {event_type} on channel {channel.name}: {err}")
