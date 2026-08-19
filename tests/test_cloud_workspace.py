"""Tests for Team Workspace Manager."""

from __future__ import annotations

import pytest

from aios.cloud.workspace import (
    Workspace,
    WorkspaceManager,
    WorkspaceMember,
    WorkspaceRole,
    WorkspaceVisibility,
)


class TestWorkspaceMember:
    """Tests for WorkspaceMember."""

    def test_create_member(self) -> None:
        member = WorkspaceMember(user_id="user1", email="user@example.com")
        assert member.user_id == "user1"
        assert member.email == "user@example.com"
        assert member.role == WorkspaceRole.MEMBER


class TestWorkspace:
    """Tests for Workspace data class."""

    def test_create_workspace(self) -> None:
        ws = Workspace(name="Test WS")
        assert ws.name == "Test WS"
        assert ws.member_count == 0
        assert ws.visibility == WorkspaceVisibility.TEAM

    def test_add_and_get_member(self) -> None:
        ws = Workspace(name="Test")
        member = WorkspaceMember(user_id="u1", email="u1@example.com")
        ws.members.append(member)
        assert ws.member_count == 1
        assert ws.get_member("u1") is member
        assert ws.get_member("nonexistent") is None
        assert ws.has_member("u1") is True
        assert ws.has_member("u2") is False

    def test_to_dict(self) -> None:
        ws = Workspace(name="Test")
        member = WorkspaceMember(user_id="u1", email="u1@example.com", role=WorkspaceRole.OWNER)
        ws.members.append(member)
        data = ws.to_dict()
        assert data["name"] == "Test"
        assert data["member_count"] == 1
        assert data["members"][0]["email"] == "u1@example.com"


class TestWorkspaceManager:
    """Tests for WorkspaceManager."""

    @pytest.fixture
    def manager(self) -> WorkspaceManager:
        import uuid

        state_dir = f"/tmp/_test_aios_ws_{uuid.uuid4().hex[:8]}"
        return WorkspaceManager(state_dir=state_dir)

    def test_create_workspace(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace(
            name="My Workspace",
            owner_id="owner1",
            owner_email="owner@example.com",
            description="Test workspace",
        )
        assert ws.name == "My Workspace"
        assert ws.owner_id == "owner1"
        assert ws.member_count == 1  # Owner added automatically
        assert ws.get_member("owner1").role == WorkspaceRole.OWNER

    def test_get_workspace(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        assert manager.get_workspace(ws.workspace_id) is ws
        assert manager.get_workspace("nonexistent") is None

    def test_delete_workspace(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        assert manager.delete_workspace(ws.workspace_id, "owner1") is True
        assert manager.get_workspace(ws.workspace_id) is None

    def test_delete_workspace_no_permission(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        assert manager.delete_workspace(ws.workspace_id, "nonexistent") is False

    def test_list_workspaces_for_user(self, manager: WorkspaceManager) -> None:
        manager.create_workspace("WS1", "user1", "user1@example.com")
        manager.create_workspace("WS2", "user2", "user2@example.com")
        user1_workspaces = manager.list_workspaces_for_user("user1")
        assert len(user1_workspaces) == 1
        assert user1_workspaces[0].name == "WS1"

    def test_add_member(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        member = manager.add_member(
            ws.workspace_id, "user2", "user2@example.com", WorkspaceRole.MEMBER
        )
        assert member is not None
        assert ws.member_count == 2
        assert ws.has_member("user2") is True

    def test_add_duplicate_member(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        assert manager.add_member(ws.workspace_id, "owner1", "nope@example.com") is None

    def test_remove_member(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        manager.add_member(ws.workspace_id, "user2", "user2@example.com")
        assert manager.remove_member(ws.workspace_id, "user2") is True
        assert ws.member_count == 1

    def test_cannot_remove_owner(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        assert manager.remove_member(ws.workspace_id, "owner1") is False

    def test_update_member_role(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        manager.add_member(ws.workspace_id, "user2", "user2@example.com")
        assert manager.update_member_role(ws.workspace_id, "user2", WorkspaceRole.ADMIN) is True
        assert ws.get_member("user2").role == WorkspaceRole.ADMIN

    def test_transfer_ownership(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        manager.add_member(ws.workspace_id, "user2", "user2@example.com")
        assert manager.transfer_ownership(ws.workspace_id, "user2", "owner1") is True
        assert ws.get_member("user2").role == WorkspaceRole.OWNER
        assert ws.owner_id == "user2"

    def test_check_permission(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        manager.add_member(ws.workspace_id, "member1", "member@example.com", WorkspaceRole.MEMBER)
        # Owner can delete workspace
        assert manager.check_permission(ws.workspace_id, "owner1", "workspace:delete") is True
        # Member cannot delete workspace
        assert manager.check_permission(ws.workspace_id, "member1", "workspace:delete") is False
        # Member can create resources
        assert manager.check_permission(ws.workspace_id, "member1", "resource:create") is True

    def test_get_user_permissions(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "owner1", "owner@example.com")
        perms = manager.get_user_permissions(ws.workspace_id, "owner1")
        assert "workspace:delete" in perms
        assert "member:invite" in perms

    def test_find_workspaces(self, manager: WorkspaceManager) -> None:
        manager.create_workspace(
            "Alpha Project", "u1", "u1@example.com", visibility=WorkspaceVisibility.PUBLIC
        )
        manager.create_workspace(
            "Beta Project", "u2", "u2@example.com", visibility=WorkspaceVisibility.PRIVATE
        )
        results = manager.find_workspaces(query="Alpha")
        assert len(results) == 1
        results = manager.find_workspaces(query="Missing")
        assert len(results) == 0

    def test_activity_tracking(self, manager: WorkspaceManager) -> None:
        ws = manager.create_workspace("Test", "u1", "u1@example.com")
        manager.add_member(ws.workspace_id, "u2", "u2@example.com")
        activities = manager.get_activities(ws.workspace_id)
        assert len(activities) >= 2  # create + add member activities

    def test_get_stats(self, manager: WorkspaceManager) -> None:
        manager.create_workspace("Test", "u1", "u1@example.com")
        stats = manager.get_stats()
        assert stats["total_workspaces"] == 1
        assert stats["total_members"] == 1
