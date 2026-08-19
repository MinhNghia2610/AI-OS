"""Tests for DAG — dependency graph with topological sort and cycle detection."""

from __future__ import annotations

import pytest

from aios.workflow.base import Task, TaskStatus
from aios.workflow.dag import DAG, DAGError


class TestDAGBasic:
    """Basic DAG operations."""

    def test_add_task(self) -> None:
        dag = DAG()
        task = Task.create("A", "type")
        dag.add_task(task)
        assert dag.task_count == 1

    def test_add_duplicate_task(self) -> None:
        dag = DAG()
        task = Task.create("A", "type")
        dag.add_task(task)
        dag.add_task(task)  # No error
        assert dag.task_count == 1


class TestDAGReadyTasks:
    """Ready task detection."""

    def test_no_deps_ready(self) -> None:
        dag = DAG()
        dag.add_task(Task.create("A", "type"))
        dag.add_task(Task.create("B", "type"))
        ready = dag.get_ready_tasks()
        assert len(ready) == 2

    def test_with_deps_blocked(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)

        ready = dag.get_ready_tasks()
        assert len(ready) == 1
        assert ready[0].id == a.id

    def test_after_completion(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)

        dag.update_status(a.id, TaskStatus.COMPLETED)
        ready = dag.get_ready_tasks()
        assert len(ready) == 1
        assert ready[0].id == b.id


class TestDAGBlockedTasks:
    """Blocked task detection."""

    def test_no_deps_not_blocked(self) -> None:
        dag = DAG()
        dag.add_task(Task.create("A", "type"))
        blocked = dag.get_blocked_tasks()
        assert len(blocked) == 0

    def test_unmet_deps_blocked(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)

        blocked = dag.get_blocked_tasks()
        assert len(blocked) == 1
        assert blocked[0].id == b.id


class TestDAGTopologicalSort:
    """Topological ordering."""

    def test_simple_order(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)

        ordered = dag.topological_sort()
        assert ordered[0].id == a.id
        assert ordered[1].id == b.id

    def test_multiple_levels(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        c = Task.create("C", "type", dependencies=[b.id])
        dag.add_task(a)
        dag.add_task(b)
        dag.add_task(c)

        ordered = dag.topological_sort()
        ids = [t.id for t in ordered]
        assert ids.index(a.id) < ids.index(b.id)
        assert ids.index(b.id) < ids.index(c.id)

    def test_independent_tasks(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type")
        dag.add_task(a)
        dag.add_task(b)

        ordered = dag.topological_sort()
        assert len(ordered) == 2


class TestDAGCycleDetection:
    """Cycle detection."""

    def test_self_referencing_detected(self) -> None:
        """A task that depends on itself (direct self-loop) should be detected."""
        dag = DAG()
        # Create a task whose dependencies include itself
        self_cycle = Task.create("Self", "type")
        self_cycle.dependencies = [self_cycle.id]  # Self-reference
        with pytest.raises(DAGError, match="cycle"):
            dag.add_task(self_cycle)

    def test_no_false_positive(self) -> None:
        """A valid chain should not raise DAGError."""
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)
        # Should not raise
        c = Task.create("C", "type", dependencies=[b.id])
        dag.add_task(c)
        assert dag.task_count == 3

    def test_valid_diamond_dependency(self) -> None:
        """A diamond dependency pattern (A -> [B, C] -> D) should work."""
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        c = Task.create("C", "type", dependencies=[a.id])
        dag.add_task(a)
        dag.add_task(b)
        dag.add_task(c)

        # Add D that depends on both B and C — valid diamond, no cycle
        d = Task.create("D", "type", dependencies=[b.id, c.id])
        dag.add_task(d)
        assert dag.task_count == 4

    def test_self_dependency_is_cycle(self) -> None:
        """A task that depends on its own ID is always a cycle."""
        dag = DAG()
        task = Task.create("SelfDep", "type")
        task.dependencies = [task.id]
        with pytest.raises(DAGError, match="cycle"):
            dag.add_task(task)


class TestDAGExecutionLevels:
    """Parallel execution level grouping."""

    def test_single_level(self) -> None:
        dag = DAG()
        dag.add_task(Task.create("A", "type"))
        dag.add_task(Task.create("B", "type"))
        levels = dag.get_execution_levels()
        assert len(levels) == 1
        assert len(levels[0]) == 2

    def test_multi_level(self) -> None:
        dag = DAG()
        a = Task.create("A", "type")
        b = Task.create("B", "type", dependencies=[a.id])
        c = Task.create("C", "type", dependencies=[a.id])
        d = Task.create("D", "type", dependencies=[b.id, c.id])
        dag.add_task(a)
        dag.add_task(b)
        dag.add_task(c)
        dag.add_task(d)

        levels = dag.get_execution_levels()
        assert len(levels) == 3  # Level 0: A, Level 1: B, C, Level 2: D
        assert len(levels[1]) == 2  # B and C are parallel


class TestDAGStatusUpdate:
    def test_update_status(self) -> None:
        dag = DAG()
        task = Task.create("A", "type")
        dag.add_task(task)
        dag.update_status(task.id, TaskStatus.RUNNING)
        assert dag.get_task(task.id) is not None
        assert dag.get_task(task.id).status == TaskStatus.RUNNING

    def test_get_task_nonexistent(self) -> None:
        dag = DAG()
        assert dag.get_task("nonexistent") is None

    def test_clear(self) -> None:
        dag = DAG()
        dag.add_task(Task.create("A", "type"))
        dag.clear()
        assert dag.task_count == 0
