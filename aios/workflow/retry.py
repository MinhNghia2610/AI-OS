"""Retry Engine — configurable retry strategies with backoff and circuit breaker.

Provides:
- Exponential backoff with configurable base and max delay
- Jitter for thundering herd prevention
- Circuit breaker pattern (open/closed/half-open states)
- Dead letter queue for permanently failed tasks
- Configurable retry strategies per task type
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from aios.workflow.base import Task, TaskResult

logger = logging.getLogger("aios.workflow.retry")


class CircuitState(StrEnum):
    """Circuit breaker states."""

    CLOSED = "closed"  # Normal operation
    OPEN = "open"  # Failing — reject requests
    HALF_OPEN = "half_open"  # Testing if service recovered


@dataclass
class CircuitBreaker:
    """Circuit breaker for preventing repeated failures.

    Attributes:
        failure_threshold: Number of failures before opening.
        recovery_timeout: Seconds before transitioning to half-open.
        half_open_max_requests: Max test requests in half-open state.
        name: Circuit breaker name for logging.
    """

    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    half_open_max_requests: int = 3
    name: str = "default"

    def __post_init__(self) -> None:
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.half_open_count = 0

    def record_success(self) -> None:
        """Record a successful execution."""
        if self.state == CircuitState.HALF_OPEN:
            self.half_open_count += 1
            if self.half_open_count >= self.half_open_max_requests:
                self.state = CircuitState.CLOSED
                self.failure_count = 0
                self.half_open_count = 0
                logger.info("Circuit '%s' closed after recovery", self.name)
        else:
            self.failure_count = 0
            self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        """Record a failed execution."""
        self.failure_count += 1
        self.last_failure_time = time.time()

        if self.failure_count >= self.failure_threshold:
            if self.state == CircuitState.CLOSED:
                self.state = CircuitState.OPEN
                logger.warning(
                    "Circuit '%s' opened after %d failures",
                    self.name,
                    self.failure_count,
                )

    def allow_request(self) -> bool:
        """Check if a request should be allowed through.

        Returns:
            True if the request is allowed.
        """
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time >= self.recovery_timeout:
                self.state = CircuitState.HALF_OPEN
                self.half_open_count = 0
                return True
            return False

        return self.half_open_count < self.half_open_max_requests

    def reset(self) -> None:
        """Reset the circuit breaker to closed state."""
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.half_open_count = 0


@dataclass
class RetryStrategy:
    """Configuration for retry behavior.

    Attributes:
        max_retries: Maximum number of retry attempts.
        base_delay_seconds: Initial delay before first retry.
        max_delay_seconds: Maximum delay between retries.
        backoff_multiplier: Exponential backoff factor.
        jitter_factor: Random jitter as fraction of delay (0 = no jitter).
        retryable_exceptions: List of exception types that should trigger retry.
            Empty list means all exceptions are retryable.
    """

    max_retries: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 60.0
    backoff_multiplier: float = 2.0
    jitter_factor: float = 0.1
    retryable_exceptions: list[str] = field(default_factory=list)

    @classmethod
    def fast(cls) -> RetryStrategy:
        """Fast retry strategy for quick operations."""
        return cls(
            max_retries=2,
            base_delay_seconds=0.1,
            max_delay_seconds=2.0,
            backoff_multiplier=2.0,
            jitter_factor=0.05,
        )

    @classmethod
    def default(cls) -> RetryStrategy:
        """Default retry strategy."""
        return cls()

    @classmethod
    def aggressive(cls) -> RetryStrategy:
        """Aggressive retry for critical operations."""
        return cls(
            max_retries=5,
            base_delay_seconds=0.5,
            max_delay_seconds=30.0,
            backoff_multiplier=2.0,
            jitter_factor=0.2,
        )

    @classmethod
    def none(cls) -> RetryStrategy:
        """No retry (fire and forget)."""
        return cls(max_retries=0)

    def get_delay(self, attempt: int) -> float:
        """Calculate delay for a given retry attempt.

        Applies exponential backoff with jitter.

        Args:
            attempt: The retry attempt number (0-based).

        Returns:
            Delay in seconds.
        """
        delay = self.base_delay_seconds * (self.backoff_multiplier**attempt)
        delay = min(delay, self.max_delay_seconds)

        if self.jitter_factor > 0:
            jitter = delay * self.jitter_factor * random.random()
            delay += jitter

        return delay


@dataclass
class DeadLetterEntry:
    """An entry in the dead letter queue.

    Records a task that permanently failed after exhausting
    all retry attempts.
    """

    task: Task
    last_error: str
    failed_at: float
    retry_count: int


class RetryEngine:
    """Manages retry logic with backoff, circuit breaker, and DLQ.

    Provides configurable retry strategies and tracks failures
    to prevent repeated retries of permanently failing tasks.
    """

    def __init__(self) -> None:
        self._dead_letter_queue: list[DeadLetterEntry] = []
        self._circuit_breakers: dict[str, CircuitBreaker] = {}

    async def execute_with_retry_async(
        self,
        task: Task,
        execute_fn: Callable[[Task], TaskResult],
        strategy: RetryStrategy | None = None,
        circuit_name: str | None = None,
    ) -> TaskResult:
        """Execute a task with retry logic using async sleep (non-blocking).

        This is the primary method for async contexts. Uses await asyncio.sleep()
        for non-blocking retry delays.

        Args:
            task: The task to execute.
            execute_fn: Function that executes the task.
            strategy: Retry strategy (defaults to RetryStrategy.default()).
            circuit_name: Optional circuit breaker name.

        Returns:
            The task result.
        """
        strategy = strategy or RetryStrategy.default()
        circuit: CircuitBreaker | None = None

        if circuit_name:
            if circuit_name not in self._circuit_breakers:
                self._circuit_breakers[circuit_name] = CircuitBreaker(name=circuit_name)
            circuit = self._circuit_breakers[circuit_name]

            if not circuit.allow_request():
                return TaskResult(
                    success=False,
                    error=f"Circuit breaker '{circuit_name}' is open",
                )

        for attempt in range(strategy.max_retries + 1):
            try:
                result = execute_fn(task)
                if result.success:
                    if circuit:
                        circuit.record_success()
                    return result

                if attempt < strategy.max_retries:
                    delay = strategy.get_delay(attempt)
                    logger.warning(
                        "Task '%s' failed (attempt %d/%d), retrying in %.1fs",
                        task.name,
                        attempt + 1,
                        strategy.max_retries,
                        delay,
                    )
                    await asyncio.sleep(delay)
                else:
                    if circuit:
                        circuit.record_failure()
                    self._send_to_dlq(task, result.error or "Unknown error", attempt + 1)
                    return result

            except Exception as e:
                error_msg = f"{type(e).__name__}: {e}"
                if attempt < strategy.max_retries:
                    delay = strategy.get_delay(attempt)
                    await asyncio.sleep(delay)
                else:
                    if circuit:
                        circuit.record_failure()
                    self._send_to_dlq(task, error_msg, attempt + 1)
                    return TaskResult(success=False, error=error_msg)

        return TaskResult(success=False, error="Max retries exceeded")

    async def execute_with_retry(
        self,
        task: Task,
        execute_fn: Callable[[Task], TaskResult],
        strategy: RetryStrategy | None = None,
        circuit_name: str | None = None,
    ) -> TaskResult:
        """Execute a task with retry logic using async sleep (non-blocking).

        NOTE: This method is now async. In the previous version, this was a
        synchronous method using time.sleep(). The async version uses
        asyncio.sleep() and must be awaited. For synchronous contexts, use
        execute_with_retry_sync() instead.

        This method requires a running async event loop. If no event loop
        is available, RuntimeError will be raised.

        Args:
            task: The task to execute.
            execute_fn: Function that executes the task.
            strategy: Retry strategy (defaults to RetryStrategy.default()).
            circuit_name: Optional circuit breaker name.

        Returns:
            The task result.

        Raises:
            RuntimeError: If no async event loop is running.
        """
        return await self.execute_with_retry_async(task, execute_fn, strategy, circuit_name)

    def execute_with_retry_sync(
        self,
        task: Task,
        execute_fn: Callable[[Task], TaskResult],
        strategy: RetryStrategy | None = None,
        circuit_name: str | None = None,
    ) -> TaskResult:
        """Execute a task with retry logic using blocking sleep (sync context only).

        Use execute_with_retry_async() in async contexts instead.

        Args:
            task: The task to execute.
            execute_fn: Function that executes the task.
            strategy: Retry strategy (defaults to RetryStrategy.default()).
            circuit_name: Optional circuit breaker name.

        Returns:
            The task result.
        """
        import time as _time

        strategy = strategy or RetryStrategy.default()
        circuit: CircuitBreaker | None = None

        if circuit_name:
            if circuit_name not in self._circuit_breakers:
                self._circuit_breakers[circuit_name] = CircuitBreaker(name=circuit_name)
            circuit = self._circuit_breakers[circuit_name]

            if not circuit.allow_request():
                return TaskResult(
                    success=False,
                    error=f"Circuit breaker '{circuit_name}' is open",
                )

        for attempt in range(strategy.max_retries + 1):
            try:
                result = execute_fn(task)
                if result.success:
                    if circuit:
                        circuit.record_success()
                    return result

                if attempt < strategy.max_retries:
                    delay = strategy.get_delay(attempt)
                    logger.warning(
                        "Task '%s' failed (attempt %d/%d), retrying in %.1fs",
                        task.name,
                        attempt + 1,
                        strategy.max_retries,
                        delay,
                    )
                    _time.sleep(delay)
                else:
                    if circuit:
                        circuit.record_failure()
                    self._send_to_dlq(task, result.error or "Unknown error", attempt + 1)
                    return result

            except Exception as e:
                error_msg = f"{type(e).__name__}: {e}"
                if attempt < strategy.max_retries:
                    delay = strategy.get_delay(attempt)
                    _time.sleep(delay)
                else:
                    if circuit:
                        circuit.record_failure()
                    self._send_to_dlq(task, error_msg, attempt + 1)
                    return TaskResult(success=False, error=error_msg)

        return TaskResult(success=False, error="Max retries exceeded")

    def _send_to_dlq(self, task: Task, error: str, retry_count: int) -> None:
        """Send a permanently failed task to the dead letter queue."""
        entry = DeadLetterEntry(
            task=task,
            last_error=error,
            failed_at=time.time(),
            retry_count=retry_count,
        )
        self._dead_letter_queue.append(entry)
        logger.error(
            "Task '%s' sent to DLQ after %d retries: %s",
            task.name,
            retry_count,
            error,
        )

    def get_dlq(self) -> list[DeadLetterEntry]:
        """Get all dead letter queue entries."""
        return list(self._dead_letter_queue)

    def replay_dlq(self) -> list[DeadLetterEntry]:
        """Retrieve and clear the dead letter queue for replay.

        Returns:
            List of all DLQ entries (clears the DLQ).
        """
        entries = list(self._dead_letter_queue)
        self._dead_letter_queue.clear()
        return entries

    def get_circuit_state(self, name: str) -> CircuitState | None:
        """Get the current state of a circuit breaker."""
        circuit = self._circuit_breakers.get(name)
        return circuit.state if circuit else None

    def reset_circuit(self, name: str) -> bool:
        """Reset a circuit breaker to closed state.

        Args:
            name: Circuit breaker name.

        Returns:
            True if reset, False if not found.
        """
        circuit = self._circuit_breakers.get(name)
        if circuit:
            circuit.reset()
            return True
        return False

    def clear(self) -> None:
        """Clear all DLQ entries and circuit breakers."""
        self._dead_letter_queue.clear()
        self._circuit_breakers.clear()
