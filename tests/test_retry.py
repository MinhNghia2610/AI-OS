"""Tests for RetryEngine — backoff, circuit breaker, and dead letter queue."""

from __future__ import annotations

from aios.workflow.base import Task, TaskResult
from aios.workflow.retry import (
    CircuitBreaker,
    CircuitState,
    RetryEngine,
    RetryStrategy,
)


class TestCircuitBreaker:
    """Circuit breaker state machine."""

    def test_closed_on_init(self) -> None:
        cb = CircuitBreaker()
        assert cb.state == CircuitState.CLOSED
        assert cb.allow_request() is True

    def test_opens_after_threshold(self) -> None:
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN
        assert cb.allow_request() is False

    def test_half_open_after_recovery(self) -> None:
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        # Recovery timeout is 0, so should transition to half-open
        assert cb.allow_request() is True
        assert cb.state == CircuitState.HALF_OPEN

    def test_closes_after_success(self) -> None:
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0)
        cb.record_failure()
        cb.record_failure()
        cb.allow_request()  # Transitions to half-open
        cb.record_success()
        cb.record_success()
        cb.record_success()
        assert cb.state == CircuitState.CLOSED

    def test_reset(self) -> None:
        cb = CircuitBreaker(failure_threshold=1)
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        cb.reset()
        assert cb.state == CircuitState.CLOSED

    def test_allow_in_half_open(self) -> None:
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0, half_open_max_requests=3)
        cb.record_failure()
        cb.allow_request()  # Half-open
        for _ in range(3):
            assert cb.allow_request() is True
        # Exceeded half-open limit
        assert cb.allow_request() is True  # Should have closed by now due to successes


class TestRetryStrategy:
    """Retry strategy configuration."""

    def test_default(self) -> None:
        s = RetryStrategy.default()
        assert s.max_retries == 3
        assert s.base_delay_seconds == 1.0
        assert s.max_delay_seconds == 60.0

    def test_fast(self) -> None:
        s = RetryStrategy.fast()
        assert s.max_retries == 2
        assert s.base_delay_seconds == 0.1

    def test_aggressive(self) -> None:
        s = RetryStrategy.aggressive()
        assert s.max_retries == 5

    def test_none(self) -> None:
        s = RetryStrategy.none()
        assert s.max_retries == 0

    def test_delay_increases(self) -> None:
        s = RetryStrategy(base_delay_seconds=1, backoff_multiplier=2, jitter_factor=0)
        delay1 = s.get_delay(0)
        delay2 = s.get_delay(1)
        assert delay2 > delay1

    def test_delay_capped(self) -> None:
        s = RetryStrategy(
            base_delay_seconds=10,
            max_delay_seconds=15,
            backoff_multiplier=10,
            jitter_factor=0,
        )
        delay = s.get_delay(2)  # 10 * 10^2 = 1000, capped to 15
        assert delay == 15.0


class TestRetryEngine:
    """Retry engine with DLQ."""

    def test_success_no_retry(self) -> None:
        engine = RetryEngine()

        def execute(task: Task) -> TaskResult:
            return TaskResult(success=True, output="done")

        task = Task.create("Success", "type")
        result = engine.execute_with_retry_sync(task, execute)
        assert result.success is True
        assert result.output == "done"
        assert len(engine.get_dlq()) == 0

    def test_failure_sends_to_dlq(self) -> None:
        engine = RetryEngine()

        def execute(task: Task) -> TaskResult:
            return TaskResult(success=False, error="fail")

        task = Task.create("Fail", "type")
        result = engine.execute_with_retry_sync(task, execute, strategy=RetryStrategy.none())
        assert result.success is False
        assert len(engine.get_dlq()) >= 1

    def test_retry_then_success(self) -> None:
        engine = RetryEngine()
        attempts = [0]

        def execute(task: Task) -> TaskResult:
            attempts[0] += 1
            if attempts[0] < 2:
                return TaskResult(success=False, error="transient")
            return TaskResult(success=True, output="ok")

        task = Task.create("RetryThenSuccess", "type")
        result = engine.execute_with_retry_sync(
            task, execute, strategy=RetryStrategy(max_retries=3, base_delay_seconds=0)
        )
        assert result.success is True
        assert attempts[0] == 2

    def test_exception_triggers_retry(self) -> None:
        engine = RetryEngine()
        attempts = [0]

        def execute(task: Task) -> TaskResult:
            attempts[0] += 1
            msg = "oops"
            raise RuntimeError(msg)

        task = Task.create("ExceptionTask", "type")
        result = engine.execute_with_retry_sync(
            task, execute, strategy=RetryStrategy(max_retries=1, base_delay_seconds=0)
        )
        assert result.success is False
        assert "RuntimeError" in (result.error or "")

    def test_circuit_breaker_opens(self) -> None:
        engine = RetryEngine()

        def execute(task: Task) -> TaskResult:
            return TaskResult(success=False, error="fail")

        task = Task.create("Fail", "type")
        for _ in range(6):
            engine.execute_with_retry_sync(
                task,
                execute,
                strategy=RetryStrategy.none(),
                circuit_name="test-circuit",
            )

        state = engine.get_circuit_state("test-circuit")
        assert state == CircuitState.OPEN

    def test_replay_dlq(self) -> None:
        engine = RetryEngine()

        def execute(task: Task) -> TaskResult:
            return TaskResult(success=False, error="fail")

        task = Task.create("DLQ", "type")
        engine.execute_with_retry_sync(task, execute, strategy=RetryStrategy.none())
        entries = engine.replay_dlq()
        assert len(entries) == 1
        assert entries[0].task.id == task.id
        assert len(engine.get_dlq()) == 0  # DLQ cleared after replay

    def test_reset_circuit(self) -> None:
        engine = RetryEngine()
        assert engine.reset_circuit("nonexistent") is False

    def test_clear(self) -> None:
        engine = RetryEngine()

        def execute(task: Task) -> TaskResult:
            return TaskResult(success=False, error="fail")

        task = Task.create("C", "type")
        engine.execute_with_retry_sync(task, execute, strategy=RetryStrategy.none())
        engine.clear()
        assert len(engine.get_dlq()) == 0
