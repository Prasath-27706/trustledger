import threading
import time
from typing import List, Any, Optional
from .engine import BaseEngine, EngineState
from .event_bus import EventBus
from .market_models import Tick, Quote, OrderBookSnapshot, TickUpdateEvent, QuoteUpdateEvent, BookUpdateEvent

class ReplayEngine(BaseEngine):
    """
    Engine responsible for playing back canonical tick streams or quotes
    step-by-step or continuously at variable speed, dispatching events to the EventBus.
    """
    def __init__(self, event_bus: EventBus) -> None:
        super().__init__("replay")
        self.event_bus = event_bus
        self._dataset: List[Any] = []
        self._current_index = 0
        self._speed_multiplier = 1.0
        self._replay_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    def load_dataset(self, dataset: List[Any]) -> None:
        """Loads a list of canonical tick or quote events, sorted chronologically."""
        with self._lock:
            self._dataset = sorted(dataset, key=lambda x: x.timestamp)
            self._current_index = 0

    def set_speed(self, multiplier: float) -> None:
        """Configures playback speed. Higher values accelerate dispatches."""
        with self._lock:
            self._speed_multiplier = max(0.01, multiplier)

    def step_forward(self) -> Optional[Any]:
        """Advances playback by exactly one item and publishes it."""
        with self._lock:
            if self._current_index >= len(self._dataset):
                return None
            item = self._dataset[self._current_index]
            self._current_index += 1

        self._dispatch_item(item)
        return item

    def step_backward(self) -> Optional[Any]:
        """Decrements index by one, returning the item without re-publishing it."""
        with self._lock:
            if self._current_index <= 0:
                return None
            self._current_index -= 1
            return self._dataset[self._current_index]

    def _dispatch_item(self, item: Any) -> None:
        """Publishes the canonical item to the event bus with standardized payloads."""
        if isinstance(item, Tick):
            self.event_bus.publish(TickUpdateEvent(payload=item))
        elif isinstance(item, Quote):
            self.event_bus.publish(QuoteUpdateEvent(payload=item))
        elif isinstance(item, OrderBookSnapshot):
            self.event_bus.publish(BookUpdateEvent(payload=item))

    # Lifecycle state transition overrides
    def start(self) -> None:
        super().start()
        self._stop_event.clear()
        self._replay_thread = threading.Thread(target=self._run_replay_loop, daemon=True)
        self._replay_thread.start()

    def pause(self) -> None:
        super().pause()
        self._stop_event.set()

    def resume(self) -> None:
        if self._state != EngineState.PAUSED:
            raise RuntimeError(f"Engine {self.name} cannot be resumed from state {self._state}")
        self._state = EngineState.RUNNING
        self._stop_event.clear()
        self._replay_thread = threading.Thread(target=self._run_replay_loop, daemon=True)
        self._replay_thread.start()
        self.logger.info(f"Engine {self.name} resumed.")

    def stop(self) -> None:
        super().stop()
        self._stop_event.set()
        if self._replay_thread:
            self._replay_thread.join(timeout=1.0)

    def _run_replay_loop(self) -> None:
        """Worker thread loop dispatching items at speed-governed intervals."""
        while not self._stop_event.is_set():
            with self._lock:
                if self._current_index >= len(self._dataset):
                    self.logger.info("Replay stream completed.")
                    break
                speed = self._speed_multiplier

            # Dispatch one tick
            self.step_forward()

            # Base duration delay: 0.1 / speed
            time.sleep(0.1 / speed)
