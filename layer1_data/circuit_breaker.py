"""
Production Circuit Breaker State Machine for Institutional Providers
---------------------------------------------------------------------
Protects Layer 1 providers (cTrader Open API, CME X-Ray, Binance L2) from cascade
failures, network partitions, and socket exhaustion under load.

States:
  - CLOSED: Normal operations, calls pass through. Consecutive failures increment counter.
  - OPEN: Tripped after failure_threshold breached. All calls fail fast with CircuitBreakerOpenError.
  - HALF_OPEN: Entered after recovery_timeout. Allows probe calls to test provider health.
               If probe succeeds success_threshold times, reverts to CLOSED. Otherwise returns to OPEN.
"""

import time
import enum
import logging
import asyncio
from typing import Callable, Any, Optional

logger = logging.getLogger("trustledger.circuit_breaker")


class CircuitState(str, enum.Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreakerOpenError(RuntimeError):
    """Raised when an operation is attempted while circuit breaker is in OPEN state."""
    pass


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        success_threshold: int = 2,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold

        self.state: CircuitState = CircuitState.CLOSED
        self.failure_count: int = 0
        self.success_count: int = 0
        self.last_failure_time: float = 0.0
        self.last_state_change: float = time.time()
        self.total_trips: int = 0

    def can_execute(self) -> bool:
        """Determines whether a request can be dispatched or must fail fast."""
        now = time.time()
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            if now - self.last_failure_time >= self.recovery_timeout:
                logger.info(f"[{self.name}] Recovery timeout ({self.recovery_timeout}s) elapsed. Transitioning OPEN -> HALF_OPEN probe.")
                self.state = CircuitState.HALF_OPEN
                self.success_count = 0
                self.last_state_change = now
                return True
            return False

        if self.state == CircuitState.HALF_OPEN:
            # In half-open state, allow probe calls
            return True

        return False

    def record_success(self):
        """Called when a provider operation succeeds."""
        if self.state == CircuitState.HALF_OPEN:
            self.success_count += 1
            if self.success_count >= self.success_threshold:
                logger.info(f"[{self.name}] Probe successful ({self.success_count}/{self.success_threshold}). Transitioning HALF_OPEN -> CLOSED.")
                self.state = CircuitState.CLOSED
                self.failure_count = 0
                self.success_count = 0
                self.last_state_change = time.time()
        elif self.state == CircuitState.CLOSED:
            self.failure_count = 0

    def record_failure(self, exc: Optional[Exception] = None):
        """Called when a provider operation encounters a transport or protocol error."""
        now = time.time()
        self.last_failure_time = now
        self.failure_count += 1

        if self.state == CircuitState.CLOSED:
            if self.failure_count >= self.failure_threshold:
                logger.warning(
                    f"[{self.name}] Breached failure threshold ({self.failure_count}/{self.failure_threshold}). "
                    f"Tripping CLOSED -> OPEN for {self.recovery_timeout}s. Last error: {exc}"
                )
                self.state = CircuitState.OPEN
                self.total_trips += 1
                self.last_state_change = now
        elif self.state == CircuitState.HALF_OPEN:
            logger.warning(f"[{self.name}] Probe failed in HALF_OPEN state. Returning to OPEN for {self.recovery_timeout}s. Error: {exc}")
            self.state = CircuitState.OPEN
            self.total_trips += 1
            self.success_count = 0
            self.last_state_change = now

    def call(self, func: Callable, *args, **kwargs) -> Any:
        """Synchronous wrapper with fail-fast enforcement."""
        if not self.can_execute():
            raise CircuitBreakerOpenError(
                f"Circuit breaker '{self.name}' is OPEN (cooling down for "
                f"{max(0.0, self.recovery_timeout - (time.time() - self.last_failure_time)):.1f}s)"
            )

        try:
            result = func(*args, **kwargs)
            self.record_success()
            return result
        except Exception as exc:
            self.record_failure(exc)
            raise

    async def call_async(self, coro_func: Callable, *args, **kwargs) -> Any:
        """Asynchronous coroutine wrapper with fail-fast enforcement."""
        if not self.can_execute():
            raise CircuitBreakerOpenError(
                f"Circuit breaker '{self.name}' is OPEN (cooling down for "
                f"{max(0.0, self.recovery_timeout - (time.time() - self.last_failure_time)):.1f}s)"
            )

        try:
            result = await coro_func(*args, **kwargs)
            self.record_success()
            return result
        except Exception as exc:
            self.record_failure(exc)
            raise

    def get_status(self) -> dict:
        """Returns structured health metrics for telemetry HUD and API diagnostics."""
        return {
            "name": self.name,
            "state": self.state.value,
            "failure_count": self.failure_count,
            "failure_threshold": self.failure_threshold,
            "success_count": self.success_count,
            "success_threshold": self.success_threshold,
            "recovery_timeout_s": self.recovery_timeout,
            "total_trips": self.total_trips,
            "last_failure_age_s": round(time.time() - self.last_failure_time, 1) if self.last_failure_time > 0 else None,
        }

