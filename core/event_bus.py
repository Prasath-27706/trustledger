from dataclasses import dataclass, field
from enum import IntEnum
import queue
import threading
from typing import Callable, Dict, List, Any, Type

class EventPriority(IntEnum):
    HIGH = 1
    NORMAL = 2
    LOW = 3

@dataclass
class Event:
    """Base class for all typed events in the platform."""
    priority: EventPriority = EventPriority.NORMAL
    payload: Any = None

class EventBus:
    """
    Thread-safe, priority-supporting, async-compatible Event Bus.
    Supports immediate synchronous dispatch and queued prioritised dispatch.
    """
    def __init__(self) -> None:
        self._subscribers: Dict[Type[Event], List[Callable[[Any], None]]] = {}
        self._queue = queue.PriorityQueue()
        self._lock = threading.Lock()
        self._sequence = 0

    def subscribe(self, event_type: Type[Event], callback: Callable[[Any], None]) -> None:
        with self._lock:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            if callback not in self._subscribers[event_type]:
                self._subscribers[event_type].append(callback)

    def unsubscribe(self, event_type: Type[Event], callback: Callable[[Any], None]) -> None:
        with self._lock:
            if event_type in self._subscribers and callback in self._subscribers[event_type]:
                self._subscribers[event_type].remove(callback)

    def publish(self, event: Event) -> None:
        """Immediate synchronous dispatch to all subscribers of this event's type."""
        event_type = type(event)
        callbacks = []
        with self._lock:
            if event_type in self._subscribers:
                callbacks = list(self._subscribers[event_type])
        
        for callback in callbacks:
            try:
                callback(event)
            except Exception as e:
                # Subscriber exception isolation: do not let one failing callback crash the bus
                import logging
                logging.getLogger("CORE.EVENT_BUS").error(f"Error in event subscriber callback {callback}: {e}")

    def enqueue(self, event: Event) -> None:
        """Pushes an event to the priority queue for asynchronous/deferred dispatch."""
        with self._lock:
            self._sequence += 1
            # PriorityQueue sorts ascending, so EventPriority.HIGH (1) comes before LOW (3)
            self._queue.put((event.priority.value, self._sequence, event))

    def dispatch_queue(self) -> int:
        """Dispatches all currently queued events. Returns count of events dispatched."""
        dispatched_count = 0
        while not self._queue.empty():
            try:
                _, _, event = self._queue.get_nowait()
                self.publish(event)
                dispatched_count += 1
                self._queue.task_done()
            except queue.Empty:
                break
        return dispatched_count
