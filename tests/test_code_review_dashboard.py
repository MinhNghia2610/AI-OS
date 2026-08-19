"""Tests for the CodeReviewDashboard TUI widget.

Covers:
- Widget creation with/without event bus
- Event handling: multirepo status, review results, commit detected, errors
- Rendering (basic output check)
- Cleanup on unmount
- Edge cases: empty state, unknown event types, missing payload fields
"""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from aios.tui.widgets import CodeReviewDashboard

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_event_bus() -> MagicMock:
    """A mock event bus for testing event subscriptions."""
    bus = MagicMock()
    bus.subscribe = MagicMock()
    bus.unsubscribe = MagicMock()
    return bus


@pytest.fixture
def dashboard(mock_event_bus: MagicMock) -> CodeReviewDashboard:
    """A CodeReviewDashboard with a mock event bus."""
    return CodeReviewDashboard(event_bus=mock_event_bus)


# ---------------------------------------------------------------------------
# Widget Creation
# ---------------------------------------------------------------------------


class TestCodeReviewDashboardCreation:
    """Tests for dashboard widget creation."""

    def test_create_without_event_bus(self) -> None:
        """Dashboard can be created without an event bus."""
        d = CodeReviewDashboard()
        assert d is not None
        assert d.repos == {}
        assert d.reviews == []
        assert d.commits == []
        assert d.errors == []

    def test_create_with_event_bus(self, mock_event_bus: MagicMock) -> None:
        """Dashboard created with an event bus."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        assert d._event_bus is mock_event_bus

    def test_default_max_lengths(self) -> None:
        """Default max lengths for event history."""
        d = CodeReviewDashboard()
        assert d.MAX_EVENT_HISTORY == 50
        assert d.MAX_COMMITS_SHOWN == 10
        assert d.MAX_REVIEWS_SHOWN == 8
        assert d.MAX_ERRORS_SHOWN == 5


# ---------------------------------------------------------------------------
# Event Handling: Multirepo Status
# ---------------------------------------------------------------------------


class TestHandleMultirepoStatus:
    """Tests for handling git.multirepo.status events."""

    def test_populates_repo_states(self, dashboard: CodeReviewDashboard) -> None:
        """Multirepo status populates repo state dict."""
        dashboard._handle_multirepo_status(
            {
                "total_repos": 2,
                "running": 1,
                "completed": 0,
                "failed": 1,
                "repos": {
                    "frontend": {
                        "name": "frontend",
                        "path": "/repo/frontend",
                        "status": "running",
                        "review_count": 5,
                        "last_error": None,
                    },
                    "backend": {
                        "name": "backend",
                        "path": "/repo/backend",
                        "status": "failed",
                        "review_count": 0,
                        "last_error": "Not a git repo",
                    },
                },
            }
        )

        assert dashboard._total_repos == 2
        assert dashboard._running_count == 1
        assert dashboard._failed_count == 1
        assert "frontend" in dashboard.repos
        assert "backend" in dashboard.repos
        assert dashboard.repos["frontend"]["status"] == "running"
        assert dashboard.repos["backend"]["status"] == "failed"
        assert dashboard.repos["frontend"]["review_count"] == 5

    def test_updates_existing_repo(self, dashboard: CodeReviewDashboard) -> None:
        """Subsequent status events update existing repos."""
        payload = {
            "total_repos": 1,
            "running": 1,
            "failed": 0,
            "repos": {
                "my-repo": {
                    "name": "my-repo",
                    "status": "running",
                    "review_count": 3,
                },
            },
        }
        dashboard._handle_multirepo_status(payload)

        # Update
        payload["repos"]["my-repo"]["review_count"] = 7
        dashboard._handle_multirepo_status(payload)

        assert dashboard.repos["my-repo"]["review_count"] == 7

    def test_empty_repos(self, dashboard: CodeReviewDashboard) -> None:
        """Empty repos dict doesn't crash."""
        dashboard._handle_multirepo_status(
            {
                "total_repos": 0,
                "running": 0,
                "failed": 0,
                "repos": {},
            }
        )
        assert dashboard.repos == {}


# ---------------------------------------------------------------------------
# Event Handling: Review Results
# ---------------------------------------------------------------------------


class TestHandleReviewResult:
    """Tests for handling git.review.result events."""

    def test_stores_review_result(self, dashboard: CodeReviewDashboard) -> None:
        """Review result is stored with relevant fields."""
        dashboard._handle_review_result(
            {
                "commit_sha": "a1b2c3d4e5f6",
                "commit_message": "Fix security vulnerability in auth",
                "branch": "main",
                "success": True,
                "quality": "HIGH - No issues found",
                "issues_found": 0,
            }
        )

        assert len(dashboard.reviews) == 1
        review = dashboard.reviews[0]
        assert review["commit_sha"] == "a1b2c3d4"
        assert "Fix security" in review["commit_message"]
        assert review["success"] is True

    def test_max_reviews(self, mock_event_bus: MagicMock) -> None:
        """Only MAX_REVIEWS_SHOWN reviews are kept."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        max_reviews = d.MAX_REVIEWS_SHOWN

        for i in range(max_reviews + 5):
            d._handle_review_result(
                {
                    "commit_sha": f"sha{i:08d}",
                    "commit_message": f"Commit {i}",
                    "branch": "main",
                    "success": True,
                    "issues_found": 0,
                }
            )

        assert len(d.reviews) <= max_reviews

    def test_missing_fields(self, dashboard: CodeReviewDashboard) -> None:
        """Missing fields don't cause errors."""
        dashboard._handle_review_result({})
        assert len(dashboard.reviews) == 1
        review = dashboard.reviews[0]
        assert review["commit_sha"] == ""
        assert review["commit_message"] == ""
        assert review["success"] is False


# ---------------------------------------------------------------------------
# Event Handling: Commit Detected
# ---------------------------------------------------------------------------


class TestHandleCommitDetected:
    """Tests for handling git.commit.detected events."""

    def test_stores_commit(self, dashboard: CodeReviewDashboard) -> None:
        """Non-initial commit is stored."""
        dashboard._handle_commit_detected(
            {
                "sha": "abc1234def5678",
                "message": "Add new feature flag",
                "branch": "develop",
                "new_commits": 1,
                "initial": False,
            }
        )

        assert len(dashboard.commits) == 1
        assert dashboard.commits[0]["sha"] == "abc1234d"
        assert "feature flag" in dashboard.commits[0]["message"]

    def test_ignores_initial_commit(self, dashboard: CodeReviewDashboard) -> None:
        """Initial discovery events are not stored."""
        dashboard._handle_commit_detected(
            {
                "sha": "abc1234",
                "message": "Initial commit",
                "branch": "main",
                "initial": True,
            }
        )

        assert len(dashboard.commits) == 0

    def test_max_commits(self, mock_event_bus: MagicMock) -> None:
        """Only MAX_COMMITS_SHOWN commits are kept."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        max_commits = d.MAX_COMMITS_SHOWN

        for i in range(max_commits + 5):
            d._handle_commit_detected(
                {
                    "sha": f"sha{i:08d}",
                    "message": f"Commit {i}",
                    "branch": "main",
                    "new_commits": 1,
                }
            )

        assert len(d.commits) <= max_commits


# ---------------------------------------------------------------------------
# Event Handling: Errors
# ---------------------------------------------------------------------------


class TestHandleError:
    """Tests for handling git.error events."""

    def test_stores_error_with_repo_name(self, dashboard: CodeReviewDashboard) -> None:
        """Error with repo_name field is stored."""
        dashboard._handle_error(
            "git.multirepo.repo_error",
            {
                "repo_name": "backend",
                "error": "Not a git repository",
            },
        )

        assert len(dashboard.errors) == 1
        assert dashboard.errors[0]["repo"] == "backend"
        assert "Not a git repository" in dashboard.errors[0]["error"]

    def test_stores_error_with_repo_field(self, dashboard: CodeReviewDashboard) -> None:
        """Error with repo field is stored."""
        dashboard._handle_error(
            "git.error",
            {
                "repo": "frontend",
                "error": "Git command timed out",
            },
        )

        assert len(dashboard.errors) == 1
        assert dashboard.errors[0]["repo"] == "frontend"

    def test_max_errors(self, mock_event_bus: MagicMock) -> None:
        """Only MAX_ERRORS_SHOWN errors are kept."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        max_errors = d.MAX_ERRORS_SHOWN

        for i in range(max_errors + 3):
            d._handle_error(
                "git.error",
                {
                    "repo": "test",
                    "error": f"Error {i}",
                },
            )

        assert len(d.errors) <= max_errors


# ---------------------------------------------------------------------------
# Event Routing: _on_git_event
# ---------------------------------------------------------------------------


class TestOnGitEvent:
    """Tests for the main event router."""

    def test_routes_multirepo_status(self, dashboard: CodeReviewDashboard) -> None:
        """git.multirepo.status events are routed to _handle_multirepo_status."""
        mock_event = MagicMock()
        mock_event.type = "git.multirepo.status"
        mock_event.payload = {
            "total_repos": 1,
            "running": 1,
            "failed": 0,
            "repos": {"app": {"name": "app", "status": "running"}},
        }

        dashboard._on_git_event(mock_event)
        assert "app" in dashboard.repos
        assert dashboard.repos["app"]["status"] == "running"

    def test_routes_review_result(self, dashboard: CodeReviewDashboard) -> None:
        """git.review.result events are routed to _handle_review_result."""
        mock_event = MagicMock()
        mock_event.type = "git.review.result"
        mock_event.payload = {
            "commit_sha": "abc1234",
            "commit_message": "Fix bug",
            "success": True,
        }

        dashboard._on_git_event(mock_event)
        assert len(dashboard.reviews) == 1

    def test_routes_commit_detected(self, dashboard: CodeReviewDashboard) -> None:
        """git.commit.detected events are routed to _handle_commit_detected."""
        mock_event = MagicMock()
        mock_event.type = "git.commit.detected"
        mock_event.payload = {
            "sha": "abc1234",
            "message": "New feature",
        }

        dashboard._on_git_event(mock_event)
        assert len(dashboard.commits) == 1

    def test_routes_errors(self, dashboard: CodeReviewDashboard) -> None:
        """git.error events are routed to _handle_error."""
        mock_event = MagicMock()
        mock_event.type = "git.error"
        mock_event.payload = {"repo": "test", "error": "Something failed"}

        dashboard._on_git_event(mock_event)
        assert len(dashboard.errors) == 1

    def test_routes_multirepo_errors(self, dashboard: CodeReviewDashboard) -> None:
        """git.multirepo.repo_error events are routed to _handle_error."""
        mock_event = MagicMock()
        mock_event.type = "git.multirepo.repo_error"
        mock_event.payload = {"repo_name": "backend", "error": "Failed"}

        dashboard._on_git_event(mock_event)
        assert len(dashboard.errors) == 1

    def test_ignores_unknown_events(self, dashboard: CodeReviewDashboard) -> None:
        """Unknown event types do not cause errors."""
        mock_event = MagicMock()
        mock_event.type = "git.some_unknown_event"
        mock_event.payload = {}

        dashboard._on_git_event(mock_event)
        assert len(dashboard.reviews) == 0
        assert len(dashboard.commits) == 0
        assert len(dashboard.errors) == 0

    def test_handles_none_payload(self, dashboard: CodeReviewDashboard) -> None:
        """Events with None payload don't crash."""
        mock_event = MagicMock()
        mock_event.type = "git.error"
        mock_event.payload = None

        # Should not raise
        dashboard._on_git_event(mock_event)

    def test_handles_missing_attributes(self, dashboard: CodeReviewDashboard) -> None:
        """Events missing type/payload don't crash."""
        mock_event = MagicMock(spec=[])  # No attributes at all
        mock_event.type = ""  # won't match
        mock_event.payload = {}

        # Should not raise
        dashboard._on_git_event(mock_event)


# ---------------------------------------------------------------------------
# Mount / Unmount
# ---------------------------------------------------------------------------


class TestMountUnmount:
    """Tests for widget lifecycle (mount/unmount)."""

    @pytest.mark.asyncio
    async def test_mount_subscribes_to_git_events(self, mock_event_bus: MagicMock) -> None:
        """on_mount subscribes to git.* events."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        d.on_mount()

        mock_event_bus.subscribe.assert_called_once_with("git.*", d._on_git_event)

        # Clean up
        if d._refresh_task and not d._refresh_task.done():
            d._refresh_task.cancel()
            await asyncio.sleep(0.01)

    @pytest.mark.asyncio
    async def test_mount_without_event_bus(self) -> None:
        """on_mount doesn't crash without an event bus."""
        d = CodeReviewDashboard()
        d.on_mount()

        # Clean up
        if d._refresh_task and not d._refresh_task.done():
            d._refresh_task.cancel()
            await asyncio.sleep(0.01)

    @pytest.mark.asyncio
    async def test_unmount_unsubscribes(self, mock_event_bus: MagicMock) -> None:
        """on_unmount unsubscribes from git events."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        d.on_mount()
        d.on_unmount()

        mock_event_bus.unsubscribe.assert_called_once_with("git.*", d._on_git_event)

    @pytest.mark.asyncio
    async def test_unmount_cancels_refresh_task(self, mock_event_bus: MagicMock) -> None:
        """on_unmount cancels the refresh task."""
        d = CodeReviewDashboard(event_bus=mock_event_bus)
        d.on_mount()

        refresh_task = d._refresh_task
        assert refresh_task is not None
        assert not refresh_task.done()

        d.on_unmount()
        # Need to yield control so the task can be cancelled
        await asyncio.sleep(0.05)
        assert refresh_task.done()


# ---------------------------------------------------------------------------
# Status Icon / Text Helpers
# ---------------------------------------------------------------------------


class TestStatusHelpers:
    """Tests for status icon and text helpers."""

    def test_status_icons(self) -> None:
        """Each status has a unique icon."""
        icons = {
            "running": "●",
            "completed": "✓",
            "failed": "✗",
            "cancelled": "◌",
            "pending": "○",
        }
        for status, expected_icon in icons.items():
            assert CodeReviewDashboard._status_icon(status) == expected_icon

    def test_unknown_status_icon(self) -> None:
        """Unknown status returns '?'."""
        assert CodeReviewDashboard._status_icon("nonexistent") == "?"

    def test_status_text_contains_status(self) -> None:
        """Status text contains the status name."""
        text = CodeReviewDashboard._status_text("running")
        assert "RUNNING" in text

        text = CodeReviewDashboard._status_text("failed")
        assert "FAILED" in text


# ---------------------------------------------------------------------------
# Rendering (smoke test)
# ---------------------------------------------------------------------------


class TestRender:
    """Smoke tests for rendering (no visual assertions)."""

    def test_render_empty_state(self, dashboard: CodeReviewDashboard) -> None:
        """Render with no events doesn't crash."""
        with patch.object(dashboard, "update") as mock_update:
            dashboard._render()
            # update should be called with a Rich Panel
            assert mock_update.called
            call_arg = mock_update.call_args[0][0]
            assert "Group" in type(call_arg).__name__ or "Panel" in type(call_arg).__name__

    def test_render_with_data(self, dashboard: CodeReviewDashboard) -> None:
        """Render with events doesn't crash."""
        # Add some data
        dashboard._handle_multirepo_status(
            {
                "total_repos": 2,
                "running": 1,
                "failed": 0,
                "repos": {
                    "frontend": {"name": "frontend", "status": "running", "review_count": 5},
                    "backend": {"name": "backend", "status": "running", "review_count": 3},
                },
            }
        )
        dashboard._handle_review_result(
            {
                "commit_sha": "abc1234",
                "commit_message": "Fix bug",
                "success": True,
            }
        )
        dashboard._handle_commit_detected(
            {
                "sha": "def5678",
                "message": "Add feature",
                "branch": "main",
            }
        )
        dashboard._handle_error(
            "git.error",
            {
                "repo": "test",
                "error": "Something failed",
            },
        )

        with patch.object(dashboard, "update") as mock_update:
            dashboard._render()
            assert mock_update.called
