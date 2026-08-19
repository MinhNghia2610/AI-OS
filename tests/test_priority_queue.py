"""Tests for PriorityQueue — multi-level priority queue."""

from __future__ import annotations

import pytest

from aios.workflow.base import Task, TaskPriority
from aios.workflow.priority_queue import PriorityQueue


class TestPriorityQueueBasic:
    """Basic enqueue/dequeue operations."""

    def test_enqueue_dequeue(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type", priority=TaskPriority.HIGH)
        pq.enqueue(task)
        assert pq.size == 1
        task_id = pq.dequeue()
        assert task_id == task.id
        assert pq.is_empty

    def test_enqueue_duplicate_raises(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type")
        pq.enqueue(task)
        with pytest.raises(ValueError, match="already queued"):
            pq.enqueue(task)

    def test_dequeue_empty(self) -> None:
        pq = PriorityQueue()
        assert pq.dequeue() is None
        assert pq.peek() is None

    def test_peek(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type")
        pq.enqueue(task)
        assert pq.peek() == task.id
        assert pq.size == 1  # Peek doesn't remove


class TestPriorityQueueOrder:
    """Priority ordering."""

    def test_critical_first(self) -> None:
        pq = PriorityQueue()
        low = Task.create("Low", "type", priority=TaskPriority.LOW)
        critical = Task.create("Critical", "type", priority=TaskPriority.CRITICAL)
        pq.enqueue(low)
        pq.enqueue(critical)
        assert pq.dequeue() == critical.id
        assert pq.dequeue() == low.id

    def test_high_before_medium(self) -> None:
        pq = PriorityQueue()
        med = Task.create("Med", "type", priority=TaskPriority.MEDIUM)
        high = Task.create("High", "type", priority=TaskPriority.HIGH)
        pq.enqueue(med)
        pq.enqueue(high)
        assert pq.dequeue() == high.id
        assert pq.dequeue() == med.id

    def test_fifo_within_same_priority(self) -> None:
        pq = PriorityQueue()
        a = Task.create("A", "type", priority=TaskPriority.MEDIUM)
        b = Task.create("B", "type", priority=TaskPriority.MEDIUM)
        pq.enqueue(a)
        pq.enqueue(b)
        assert pq.dequeue() == a.id
        assert pq.dequeue() == b.id


class TestPriorityQueueManagement:
    """Queue management."""

    def test_remove(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type")
        pq.enqueue(task)
        assert pq.remove(task.id) is True
        assert pq.is_empty

    def test_remove_nonexistent(self) -> None:
        pq = PriorityQueue()
        assert pq.remove("ghost") is False

    def test_promote(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type", priority=TaskPriority.LOW)
        pq.enqueue(task)
        assert pq.promote(task.id) is True

    def test_promote_critical(self) -> None:
        pq = PriorityQueue()
        task = Task.create("Test", "type", priority=TaskPriority.CRITICAL)
        pq.enqueue(task)
        assert pq.promote(task.id) is False  # Already highest

    def test_size_by_priority(self) -> None:
        pq = PriorityQueue()
        pq.enqueue(Task.create("C", "type", priority=TaskPriority.CRITICAL))
        pq.enqueue(Task.create("H", "type", priority=TaskPriority.HIGH))
        sizes = pq.size_by_priority()
        assert sizes["critical"] == 1
        assert sizes["high"] == 1

    def test_clear(self) -> None:
        pq = PriorityQueue()
        pq.enqueue(Task.create("A", "type"))
        pq.enqueue(Task.create("B", "type"))
        pq.clear()
        assert pq.is_empty
