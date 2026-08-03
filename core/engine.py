from enum import Enum
import logging

class EngineState(str, Enum):
    UNINITIALIZED = "UNINITIALIZED"
    INITIALIZED = "INITIALIZED"
    LOADED = "LOADED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    DISPOSED = "DISPOSED"

class BaseEngine:
    """
    Standardized base class for all platform engines.
    Enforces clean lifecycle state transitions.
    """
    def __init__(self, name: str) -> None:
        self.name = name
        self._state = EngineState.UNINITIALIZED
        self.logger = logging.getLogger(f"CORE.ENGINE.{name.upper()}")

    @property
    def state(self) -> EngineState:
        return self._state

    def initialize(self) -> None:
        if self._state != EngineState.UNINITIALIZED:
            raise RuntimeError(f"Engine {self.name} cannot be initialized from state {self._state}")
        self._state = EngineState.INITIALIZED
        self.logger.info(f"Engine {self.name} initialized.")

    def load(self) -> None:
        if self._state != EngineState.INITIALIZED:
            raise RuntimeError(f"Engine {self.name} cannot be loaded from state {self._state}")
        self._state = EngineState.LOADED
        self.logger.info(f"Engine {self.name} loaded.")

    def start(self) -> None:
        if self._state not in [EngineState.LOADED, EngineState.STOPPED]:
            raise RuntimeError(f"Engine {self.name} cannot be started from state {self._state}")
        self._state = EngineState.RUNNING
        self.logger.info(f"Engine {self.name} started.")

    def pause(self) -> None:
        if self._state != EngineState.RUNNING:
            raise RuntimeError(f"Engine {self.name} cannot be paused from state {self._state}")
        self._state = EngineState.PAUSED
        self.logger.info(f"Engine {self.name} paused.")

    def resume(self) -> None:
        if self._state != EngineState.PAUSED:
            raise RuntimeError(f"Engine {self.name} cannot be resumed from state {self._state}")
        self._state = EngineState.RUNNING
        self.logger.info(f"Engine {self.name} resumed.")

    def stop(self) -> None:
        if self._state not in [EngineState.RUNNING, EngineState.PAUSED]:
            raise RuntimeError(f"Engine {self.name} cannot be stopped from state {self._state}")
        self._state = EngineState.STOPPED
        self.logger.info(f"Engine {self.name} stopped.")

    def dispose(self) -> None:
        if self._state == EngineState.DISPOSED:
            return
        self._state = EngineState.DISPOSED
        self.logger.info(f"Engine {self.name} disposed.")
