"""Team Workspace Manager — Multi-user collaboration for AIOS Cloud.

Provides:
- Workspace creation with shared context and session aggregation
- Member management with role-based access control (RBAC)
- Resource sharing across team members
- Activity tracking and real-time collaboration events
- Integration with SyncEngine for state synchronization
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────


class WorkspaceRole(StrEnum):
    """Roles within a team workspace."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"
    GUEST = "guest"


class WorkspaceVisibility(StrEnum):
    """Visibility level of a workspace."""

    PRIVATE = "private"
    TEAM = "team"
    ORGANIZATION = "organization"
    PUBLIC = "public"


@dataclass
class WorkspaceMember:
    """A member of a workspace.

    Attributes:
        user_id: User identifier.
        email: User email.
        display_name: User display name.
        role: Member role in the workspace.
        joined_at: When the member joined.
        last_active: Last activity timestamp.
        permissions: Explicit permissions (merged with role-based).
    """

    user_id: str
    email: str
    display_name: str = ""
    role: WorkspaceRole = WorkspaceRole.MEMBER
    joined_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    permissions: list[str] = field(default_factory=list)


@dataclass
class WorkspaceConfig:
    """Configuration for a workspace.

    Attributes:
        max_members: Maximum number of members.
        allow_guest: Whether guests can be invited.
        auto_sync: Whether to auto-sync workspace state.
        retention_days: Activity log retention in days.
        require_approval: Whether membership requires admin approval.
    """

    max_members: int = 50
    allow_guest: bool = True
    auto_sync: bool = True
    retention_days: int = 90
    require_approval: bool = False


@dataclass
class Workspace:
    """A team workspace for collaborative AIOS usage.

    Attributes:
        workspace_id: Unique workspace identifier.
        name: Workspace display name.
        description: Workspace description.
        visibility: Visibility level.
        owner_id: User ID of the workspace owner.
        members: List of workspace members.
        config: Workspace configuration.
        created_at: Creation timestamp.
        updated_at: Last update timestamp.
        tags: List of categorization tags.
        metadata: Additional metadata.
    """

    workspace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    name: str = "My Workspace"
    description: str = ""
    visibility: WorkspaceVisibility = WorkspaceVisibility.TEAM
    owner_id: str = ""
    members: list[WorkspaceMember] = field(default_factory=list)
    config: WorkspaceConfig = field(default_factory=WorkspaceConfig)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def owner(self) -> WorkspaceMember | None:
        return next((m for m in self.members if m.role == WorkspaceRole.OWNER), None)

    def get_member(self, user_id: str) -> WorkspaceMember | None:
        return next((m for m in self.members if m.user_id == user_id), None)

    def has_member(self, user_id: str) -> bool:
        return any(m.user_id == user_id for m in self.members)

    def get_role(self, user_id: str) -> WorkspaceRole | None:
        member = self.get_member(user_id)
        return member.role if member else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "name": self.name,
            "description": self.description,
            "visibility": self.visibility.value,
            "owner_id": self.owner_id,
            "member_count": self.member_count,
            "members": [
                {
                    "user_id": m.user_id,
                    "email": m.email,
                    "display_name": m.display_name,
                    "role": m.role.value,
                    "joined_at": m.joined_at,
                    "last_active": m.last_active,
                }
                for m in self.members
            ],
            "config": {
                "max_members": self.config.max_members,
                "allow_guest": self.config.allow_guest,
                "auto_sync": self.config.auto_sync,
                "retention_days": self.config.retention_days,
                "require_approval": self.config.require_approval,
            },
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "tags": self.tags,
            "metadata": self.metadata,
        }


@dataclass
class ActivityEntry:
    """A recorded activity in a workspace.

    Attributes:
        activity_id: Unique activity identifier.
        workspace_id: Workspace this belongs to.
        user_id: User who performed the action.
        action: Action type (e.g., 'member.added', 'task.completed').
        description: Human-readable description.
        metadata: Additional action-specific data.
        timestamp: When the activity occurred.
    """

    activity_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    workspace_id: str = ""
    user_id: str = ""
    action: str = ""
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


# ── Permission Definitions ────────────────────────────────────────────

# Permission: action that can be performed
# Format: "namespace:action" (e.g., "workspace:delete", "member:invite")

WORKSPACE_PERMISSIONS: dict[WorkspaceRole, list[str]] = {
    WorkspaceRole.OWNER: [
        "workspace:delete",
        "workspace:update",
        "workspace:transfer",
        "member:invite",
        "member:remove",
        "member:role",
        "settings:all",
        "resource:delete",
        "resource:share",
        "activity:view",
        "activity:export",
    ],
    WorkspaceRole.ADMIN: [
        "workspace:update",
        "member:invite",
        "member:remove",
        "settings:read",
        "settings:write",
        "resource:delete",
        "resource:share",
        "activity:view",
    ],
    WorkspaceRole.MEMBER: [
        "resource:create",
        "resource:read",
        "resource:update",
        "resource:share",
        "activity:view",
        "member:view",
    ],
    WorkspaceRole.VIEWER: [
        "resource:read",
        "member:view",
        "activity:view",
    ],
    WorkspaceRole.GUEST: [
        "resource:read",
    ],
}


class WorkspaceManager:
    """Manages team workspaces for collaborative AIOS usage.

    Features:
    - Workspace CRUD with configurable visibility
    - Role-based access control (OWNER, ADMIN, MEMBER, VIEWER, GUEST)
    - Member invitations and approval flows
    - Activity tracking with search and filtering
    - Integration with SyncEngine for shared state
    - Persistence to disk for durability
    - Event-driven notifications for real-time updates
    """

    def __init__(self, state_dir: str = "~/.aios/cloud/workspaces") -> None:
        self._workspaces: dict[str, Workspace] = {}
        self._activities: dict[str, list[ActivityEntry]] = {}  # workspace_id -> activities
        self._state_dir = Path(state_dir).expanduser().resolve()
        self._state_dir.mkdir(parents=True, exist_ok=True)
        self._on_change: list[Callable[[str, str], None]] = []  # (workspace_id, action)
        self._load_workspaces()

    # ── Change Listeners ────────────────────────────────────────────

    def on_change(self, callback: Callable[[str, str], None]) -> None:
        """Register a callback for workspace changes.

        Args:
            callback: Callable receiving (workspace_id, action).
        """
        self._on_change.append(callback)

    def _notify(self, workspace_id: str, action: str) -> None:
        for callback in self._on_change:
            try:
                callback(workspace_id, action)
            except Exception as e:
                logger.warning("Workspace change callback error: %s", e)

    # ── Workspace CRUD ──────────────────────────────────────────────

    def create_workspace(
        self,
        name: str,
        owner_id: str,
        owner_email: str,
        description: str = "",
        visibility: WorkspaceVisibility = WorkspaceVisibility.TEAM,
        tags: list[str] | None = None,
    ) -> Workspace:
        """Create a new workspace.

        Args:
            name: Workspace name.
            owner_id: User ID of the creator/owner.
            owner_email: Email of the creator.
            description: Optional description.
            visibility: Visibility level.
            tags: Optional categorization tags.

        Returns:
            The created Workspace.
        """
        workspace = Workspace(
            name=name,
            description=description,
            visibility=visibility,
            owner_id=owner_id,
            tags=tags or [],
        )
        # Add owner as the first member
        owner = WorkspaceMember(
            user_id=owner_id,
            email=owner_email,
            display_name=owner_email.split("@")[0],
            role=WorkspaceRole.OWNER,
        )
        workspace.members.append(owner)
        self._workspaces[workspace.workspace_id] = workspace
        self._log_activity(
            workspace.workspace_id,
            owner_id,
            "workspace.created",
            f"Created workspace '{name}'",
        )
        self._save_workspaces()
        self._notify(workspace.workspace_id, "created")
        logger.info("Created workspace: %s (owner: %s)", name, owner_id[:8])
        return workspace

    def get_workspace(self, workspace_id: str) -> Workspace | None:
        """Get a workspace by ID."""
        return self._workspaces.get(workspace_id)

    def update_workspace(
        self,
        workspace_id: str,
        user_id: str,
        name: str | None = None,
        description: str | None = None,
        visibility: WorkspaceVisibility | None = None,
        tags: list[str] | None = None,
    ) -> Workspace | None:
        """Update workspace properties.

        Args:
            workspace_id: Workspace to update.
            user_id: User requesting the update.
            name: New name (or None to keep).
            description: New description (or None to keep).
            visibility: New visibility (or None to keep).
            tags: New tags (or None to keep).

        Returns:
            Updated Workspace, or None if not found.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return None

        role = workspace.get_role(user_id)
        if not role or "workspace:update" not in WORKSPACE_PERMISSIONS.get(role, []):
            logger.warning(
                "Permission denied: user %s cannot update workspace %s",
                user_id[:8],
                workspace_id[:8],
            )
            return None

        if name is not None:
            workspace.name = name
        if description is not None:
            workspace.description = description
        if visibility is not None:
            workspace.visibility = visibility
        if tags is not None:
            workspace.tags = tags

        workspace.updated_at = time.time()
        self._log_activity(workspace_id, user_id, "workspace.updated", "Updated workspace settings")
        self._save_workspaces()
        self._notify(workspace_id, "updated")
        return workspace

    def delete_workspace(self, workspace_id: str, user_id: str) -> bool:
        """Delete a workspace.

        Args:
            workspace_id: Workspace to delete.
            user_id: User requesting deletion.

        Returns:
            True if deleted, False if not found or unauthorized.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return False

        role = workspace.get_role(user_id)
        if not role or "workspace:delete" not in WORKSPACE_PERMISSIONS.get(role, []):
            logger.warning(
                "Permission denied: user %s cannot delete workspace %s",
                user_id[:8],
                workspace_id[:8],
            )
            return False

        del self._workspaces[workspace_id]
        self._activities.pop(workspace_id, None)
        self._save_workspaces()
        self._notify(workspace_id, "deleted")
        logger.info("Deleted workspace: %s (%s)", workspace.name, workspace_id[:8])
        return True

    def list_workspaces_for_user(self, user_id: str) -> list[Workspace]:
        """List all workspaces accessible to a user.

        Args:
            user_id: User to query workspaces for.

        Returns:
            List of workspaces the user is a member of.
        """
        return [w for w in self._workspaces.values() if w.has_member(user_id)]

    def find_workspaces(
        self,
        query: str = "",
        visibility: WorkspaceVisibility | None = None,
        tags: list[str] | None = None,
    ) -> list[Workspace]:
        """Search workspaces by name, description, or tags.

        Args:
            query: Search string.
            visibility: Filter by visibility.
            tags: Filter by tags.

        Returns:
            Matching workspaces.
        """
        results = list(self._workspaces.values())

        if query:
            q = query.lower()
            results = [w for w in results if q in w.name.lower() or q in w.description.lower()]

        if visibility:
            results = [w for w in results if w.visibility == visibility]

        if tags:
            results = [w for w in results if any(t in w.tags for t in tags)]

        return results

    # ── Member Management ───────────────────────────────────────────

    def add_member(
        self,
        workspace_id: str,
        user_id: str,
        email: str,
        role: WorkspaceRole = WorkspaceRole.MEMBER,
        added_by: str = "",
    ) -> WorkspaceMember | None:
        """Add a member to a workspace.

        Args:
            workspace_id: Target workspace.
            user_id: User to add.
            email: User email.
            role: Role to assign.
            added_by: User ID of the person adding.

        Returns:
            The added WorkspaceMember, or None if failed.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return None

        if workspace.has_member(user_id):
            logger.warning(
                "User %s is already a member of workspace %s", user_id[:8], workspace_id[:8]
            )
            return None

        if len(workspace.members) >= workspace.config.max_members:
            logger.warning(
                "Workspace %s is at maximum capacity (%d)",
                workspace_id[:8],
                workspace.config.max_members,
            )
            return None

        member = WorkspaceMember(
            user_id=user_id,
            email=email,
            display_name=email.split("@")[0],
            role=role,
        )
        workspace.members.append(member)
        workspace.updated_at = time.time()

        action = f"Member '{email}' added as {role.value}"
        self._log_activity(workspace_id, added_by or user_id, "member.added", action)
        self._save_workspaces()
        self._notify(workspace_id, "member_added")
        logger.info("Added member %s to workspace %s as %s", email, workspace.name, role.value)
        return member

    def remove_member(self, workspace_id: str, user_id: str, removed_by: str = "") -> bool:
        """Remove a member from a workspace.

        Args:
            workspace_id: Target workspace.
            user_id: User to remove.
            removed_by: User ID performing the removal.

        Returns:
            True if removed, False if not found.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return False

        member = workspace.get_member(user_id)
        if not member:
            return False

        if member.role == WorkspaceRole.OWNER:
            logger.warning("Cannot remove owner from workspace %s", workspace_id[:8])
            return False

        workspace.members = [m for m in workspace.members if m.user_id != user_id]
        workspace.updated_at = time.time()

        self._log_activity(
            workspace_id,
            removed_by or user_id,
            "member.removed",
            f"Removed member '{member.email}'",
        )
        self._save_workspaces()
        self._notify(workspace_id, "member_removed")
        logger.info("Removed member %s from workspace %s", member.email, workspace.name)
        return True

    def update_member_role(
        self,
        workspace_id: str,
        user_id: str,
        new_role: WorkspaceRole,
        updated_by: str = "",
    ) -> bool:
        """Change a member's role.

        Args:
            workspace_id: Target workspace.
            user_id: Member to update.
            new_role: New role to assign.
            updated_by: User performing the change.

        Returns:
            True if updated, False if not found.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return False

        member = workspace.get_member(user_id)
        if not member:
            return False

        if member.role == WorkspaceRole.OWNER and new_role != WorkspaceRole.OWNER:
            logger.warning("Cannot change owner role for workspace %s", workspace_id[:8])
            return False

        old_role = member.role
        member.role = new_role
        workspace.updated_at = time.time()

        self._log_activity(
            workspace_id,
            updated_by or user_id,
            "member.role_changed",
            f"Changed '{member.email}' role from {old_role} to {new_role}",
        )
        self._save_workspaces()
        self._notify(workspace_id, "member_role_changed")
        logger.info(
            "Changed role for %s in %s: %s -> %s",
            member.email,
            workspace.name,
            old_role,
            new_role,
        )
        return True

    def transfer_ownership(
        self, workspace_id: str, new_owner_id: str, current_owner_id: str
    ) -> bool:
        """Transfer workspace ownership to another member.

        Args:
            workspace_id: Target workspace.
            new_owner_id: User ID of the new owner.
            current_owner_id: Current owner (must be the actual owner).

        Returns:
            True if transferred, False if failed.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return False

        current_owner = workspace.get_member(current_owner_id)
        if not current_owner or current_owner.role != WorkspaceRole.OWNER:
            return False

        new_owner = workspace.get_member(new_owner_id)
        if not new_owner:
            return False

        current_owner.role = WorkspaceRole.ADMIN
        new_owner.role = WorkspaceRole.OWNER
        workspace.owner_id = new_owner_id
        workspace.updated_at = time.time()

        self._log_activity(
            workspace_id,
            current_owner_id,
            "workspace.transferred",
            f"Ownership transferred to '{new_owner.email}'",
        )
        self._save_workspaces()
        self._notify(workspace_id, "ownership_transferred")
        logger.info("Ownership of %s transferred to %s", workspace.name, new_owner.email)
        return True

    # ── Permission Checking ─────────────────────────────────────────

    def check_permission(self, workspace_id: str, user_id: str, permission: str) -> bool:
        """Check if a user has a specific permission in a workspace.

        Args:
            workspace_id: Target workspace.
            user_id: User to check.
            permission: Permission string (e.g., 'resource:delete').

        Returns:
            True if the user has the permission.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return False

        role = workspace.get_role(user_id)
        if not role:
            return False

        # Check explicit permissions first
        member = workspace.get_member(user_id)
        if member and permission in member.permissions:
            return True

        # Check role-based permissions
        return permission in WORKSPACE_PERMISSIONS.get(role, [])

    def get_user_permissions(self, workspace_id: str, user_id: str) -> list[str]:
        """Get all permissions for a user in a workspace.

        Args:
            workspace_id: Target workspace.
            user_id: User to query.

        Returns:
            List of permission strings.
        """
        workspace = self._workspaces.get(workspace_id)
        if not workspace:
            return []

        role = workspace.get_role(user_id)
        if not role:
            return []

        permissions = list(WORKSPACE_PERMISSIONS.get(role, []))
        member = workspace.get_member(user_id)
        if member:
            for p in member.permissions:
                if p not in permissions:
                    permissions.append(p)
        return permissions

    # ── Activity Tracking ───────────────────────────────────────────

    def _log_activity(
        self,
        workspace_id: str,
        user_id: str,
        action: str,
        description: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ActivityEntry:
        """Record an activity in a workspace."""
        entry = ActivityEntry(
            workspace_id=workspace_id,
            user_id=user_id,
            action=action,
            description=description,
            metadata=metadata or {},
        )
        if workspace_id not in self._activities:
            self._activities[workspace_id] = []
        self._activities[workspace_id].append(entry)
        return entry

    def get_activities(
        self,
        workspace_id: str,
        limit: int = 50,
        action: str | None = None,
        user_id: str | None = None,
        since: float | None = None,
    ) -> list[ActivityEntry]:
        """Get activity log for a workspace.

        Args:
            workspace_id: Target workspace.
            limit: Maximum entries to return.
            action: Filter by action type.
            user_id: Filter by user.
            since: Only include activities after this timestamp.

        Returns:
            List of activity entries (newest first).
        """
        activities = self._activities.get(workspace_id, [])

        if action:
            activities = [a for a in activities if a.action == action]
        if user_id:
            activities = [a for a in activities if a.user_id == user_id]
        if since:
            activities = [a for a in activities if a.timestamp > since]

        activities.sort(key=lambda x: x.timestamp, reverse=True)
        return activities[:limit]

    def get_activity_summary(self, workspace_id: str) -> dict[str, Any]:
        """Get a summary of workspace activity.

        Returns:
            Dict with activity counts by action type.
        """
        activities = self._activities.get(workspace_id, [])
        summary: dict[str, int] = {}
        for a in activities:
            summary[a.action] = summary.get(a.action, 0) + 1
        return {
            "total_activities": len(activities),
            "by_action": summary,
            "unique_users": len({a.user_id for a in activities}),
        }

    # ─── Stats ──────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        """Get workspace manager statistics."""
        total_members = sum(w.member_count for w in self._workspaces.values())
        total_activities = sum(len(a) for a in self._activities.values())
        return {
            "total_workspaces": len(self._workspaces),
            "total_members": total_members,
            "total_activities": total_activities,
            "avg_members_per_workspace": round(total_members / max(1, len(self._workspaces)), 1),
            "workspaces_by_visibility": {
                v.value: len([w for w in self._workspaces.values() if w.visibility == v])
                for v in WorkspaceVisibility
            },
        }

    # ── Persistence ─────────────────────────────────────────────────

    def _save_workspaces(self) -> None:
        """Persist workspaces to disk."""
        try:
            workspace_file = self._state_dir / "workspaces.json"
            data = {
                "version": "1.0",
                "workspaces": [w.to_dict() for w in self._workspaces.values()],
                "saved_at": time.time(),
            }
            workspace_file.write_text(json.dumps(data, indent=2))
        except Exception as e:
            logger.warning("Failed to save workspaces: %s", e)

    def _load_workspaces(self) -> None:
        """Load workspaces from disk."""
        try:
            workspace_file = self._state_dir / "workspaces.json"
            if not workspace_file.exists():
                return
            data = json.loads(workspace_file.read_text())
            for ws_data in data.get("workspaces", []):
                members = [
                    WorkspaceMember(
                        user_id=m["user_id"],
                        email=m["email"],
                        display_name=m.get("display_name", ""),
                        role=WorkspaceRole(m.get("role", "member")),
                        joined_at=m.get("joined_at", 0),
                        last_active=m.get("last_active", 0),
                    )
                    for m in ws_data.get("members", [])
                ]
                config_data = ws_data.get("config", {})
                config = WorkspaceConfig(
                    max_members=config_data.get("max_members", 50),
                    allow_guest=config_data.get("allow_guest", True),
                    auto_sync=config_data.get("auto_sync", True),
                    retention_days=config_data.get("retention_days", 90),
                    require_approval=config_data.get("require_approval", False),
                )
                workspace = Workspace(
                    workspace_id=ws_data["workspace_id"],
                    name=ws_data["name"],
                    description=ws_data.get("description", ""),
                    visibility=WorkspaceVisibility(ws_data.get("visibility", "team")),
                    owner_id=ws_data["owner_id"],
                    members=members,
                    config=config,
                    created_at=ws_data.get("created_at", 0),
                    updated_at=ws_data.get("updated_at", 0),
                    tags=ws_data.get("tags", []),
                    metadata=ws_data.get("metadata", {}),
                )
                self._workspaces[workspace.workspace_id] = workspace
            logger.info("Loaded %d workspaces", len(self._workspaces))
        except Exception as e:
            logger.warning("Failed to load workspaces: %s", e)
