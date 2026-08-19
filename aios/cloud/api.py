"""AIOS Cloud API — FastAPI router for multi-device sync and orchestration.

Provides REST endpoints for:
- Device registration and management
- Sync manifest exchange (push/pull)
- Session orchestration across devices
- Health and status monitoring

Integrates with the SyncEngine and AIOSServer for full
multi-device cloud functionality.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Response

from aios.cloud.crypto import generate_sync_key, key_to_passphrase
from aios.cloud.device import DeviceInfo, DeviceRegistry
from aios.cloud.server import AIOSServer
from aios.cloud.sync import SyncEngine, SyncEntry, SyncManifest
from aios.observability.metrics import metrics_response

logger = logging.getLogger(__name__)


def create_cloud_router(
    sync_engine: SyncEngine | None = None,
    server: AIOSServer | None = None,
    device_registry: DeviceRegistry | None = None,
) -> APIRouter:
    """Create a FastAPI router with cloud sync endpoints.

    Args:
        sync_engine: Optional SyncEngine instance.
        server: Optional AIOSServer instance.
        device_registry: Optional DeviceRegistry instance.

    Returns:
        Configured APIRouter.
    """
    router = APIRouter(prefix="/api/cloud", tags=["cloud"])

    # Store references in router state
    cast(Any, router)._sync_engine = sync_engine or SyncEngine()
    cast(Any, router)._server = server
    cast(Any, router)._device_registry = device_registry or DeviceRegistry()

    # ── Device Management ──────────────────────────────────────────

    @router.get("/devices")
    async def list_devices() -> dict[str, Any]:
        """List all registered devices."""
        registry: DeviceRegistry = cast(Any, router)._device_registry
        devices = registry.get_all_devices()

        return {
            "devices": [
                {
                    "device_id": d.device_id,
                    "device_name": d.device_name,
                    "device_type": d.device_type,
                    "hostname": d.hostname,
                    "os_info": d.os_info,
                    "is_trusted": d.is_trusted,
                    "is_self": d.is_self,
                    "last_seen": d.last_seen,
                    "capabilities": d.capabilities,
                    "version": d.version,
                }
                for d in devices
            ],
            "count": len(devices),
            "local_device_id": registry.local_device_id,
        }

    @router.post("/devices/register")
    async def register_device(device: dict[str, Any]) -> dict[str, Any]:
        """Register a peer device."""
        registry: DeviceRegistry = cast(Any, router)._device_registry

        info = DeviceInfo(
            device_id=device.get("device_id", ""),
            device_name=device.get("device_name", ""),
            device_type=device.get("device_type", "desktop"),
            os_info=device.get("os_info", ""),
            hostname=device.get("hostname", ""),
            public_key=device.get("public_key", ""),
            is_trusted=device.get("is_trusted", False),
            version=device.get("version", "1.0.0"),
            capabilities=device.get("capabilities", ["sync"]),
        )

        if not info.device_id:
            raise HTTPException(status_code=400, detail="device_id is required")

        registered = registry.register_device(info)

        return {
            "success": True,
            "device_id": registered.device_id,
            "is_trusted": registered.is_trusted,
        }

    @router.post("/devices/{device_id}/trust")
    async def trust_device(device_id: str) -> dict[str, Any]:
        """Trust a peer device."""
        registry: DeviceRegistry = cast(Any, router)._device_registry
        if registry.trust_device(device_id, trusted=True):
            return {"success": True, "device_id": device_id, "trusted": True}
        raise HTTPException(status_code=404, detail="Device not found")

    @router.delete("/devices/{device_id}")
    async def remove_device(device_id: str) -> dict[str, Any]:
        """Remove a peer device."""
        registry: DeviceRegistry = cast(Any, router)._device_registry
        if registry.remove_device(device_id):
            return {"success": True, "device_id": device_id}
        raise HTTPException(status_code=404, detail="Device not found")

    # ── Sync Operations ───────────────────────────────────────────

    @router.post("/sync/push")
    async def sync_push(manifest: dict[str, Any]) -> dict[str, Any]:
        """Push local changes to the server.

        Receives a remote device's manifest and applies it,
        returning the local device's manifest so the remote
        can pull changes.

        Args:
            manifest: Remote device's SyncManifest as a dict.

        Returns:
            Local device's manifest for the remote to apply.
        """
        engine: SyncEngine = cast(Any, router)._sync_engine

        # Parse remote manifest
        remote_manifest = _parse_manifest(manifest)

        # Apply remote changes locally
        result = engine.apply_remote_manifest(remote_manifest)

        # Return our manifest so the remote can pull
        local_manifest = engine.create_selective_manifest(
            namespaces=list(remote_manifest.namespaces),
        )

        return {
            "success": result.success,
            "manifest": _manifest_to_dict(local_manifest),
            "sync_result": {
                "entries_synced": result.entries_synced,
                "conflicts": result.conflicts,
                "conflicts_resolved": result.conflicts_resolved,
                "duration_ms": result.duration_ms,
            },
            "server_time": time.time(),
        }

    @router.post("/sync/pull")
    async def sync_pull(request: dict[str, Any]) -> dict[str, Any]:
        """Pull changes from the server.

        Provides either a full or selective manifest based on
        the requesting device's known state and requested namespaces.

        Args:
            request: Dict with optional ``device_id``, ``namespaces``,
                and ``since_timestamp`` fields.

        Returns:
            Dict with manifest and sync metadata.
        """
        engine: SyncEngine = cast(Any, router)._sync_engine
        namespaces = request.get("namespaces")
        since_timestamp = request.get("since_timestamp")

        manifest = engine.create_selective_manifest(
            namespaces=namespaces,
            since_timestamp=since_timestamp,
        )

        return {
            "success": True,
            "manifest": _manifest_to_dict(manifest),
            "server_time": time.time(),
        }

    @router.post("/sync/diff")
    async def sync_diff(manifest: dict[str, Any]) -> dict[str, Any]:
        """Compute diff between local state and a remote manifest.

        Useful for previewing what would change before syncing.

        Args:
            manifest: Remote device's SyncManifest as a dict.

        Returns:
            Diff results showing what would be synced/conflicted.
        """
        engine: SyncEngine = cast(Any, router)._sync_engine
        remote_manifest = _parse_manifest(manifest)
        diff = engine.diff(remote_manifest)

        return {
            "success": True,
            "diff": {
                "local_only": [
                    {"key": e.key, "namespace": e.namespace, "version": e.version}
                    for e in diff["local_only"]
                ],
                "remote_only": [
                    {"key": e.key, "namespace": e.namespace, "version": e.version}
                    for e in diff["remote_only"]
                ],
                "conflicting": [
                    {"key": e.key, "namespace": e.namespace, "version": e.version}
                    for e in diff["conflicting"]
                ],
                "identical_count": len(diff["identical"]),
            },
        }

    @router.get("/sync/status")
    async def sync_status() -> dict[str, Any]:
        """Get sync engine status and statistics."""
        engine: SyncEngine = cast(Any, router)._sync_engine
        registry: DeviceRegistry = cast(Any, router)._device_registry
        return {
            "sync": engine.get_stats(),
            "devices": {
                "total": registry.device_count(),
                "trusted": len(registry.get_trusted_devices()),
                "online": len(registry.get_online_devices()),
            },
        }

    # ── Session Orchestration ──────────────────────────────────────

    @router.post("/sessions/create")
    async def create_session(request: dict[str, Any]) -> dict[str, Any]:
        """Create a new client session.

        Args:
            request: Dict with ``client_id``, optional ``user_id``, ``metadata``.

        Returns:
            Created session info.
        """
        svr: AIOSServer | None = cast(Any, router)._server
        if svr is None:
            raise HTTPException(status_code=503, detail="Server not available")

        session = svr.create_session(
            client_id=request.get("client_id", ""),
            user_id=request.get("user_id", ""),
            metadata=request.get("metadata"),
        )

        return {
            "session_id": session.session_id,
            "client_id": session.client_id,
            "created_at": session.created_at.isoformat(),
        }

    @router.post("/sessions/{session_id}/transfer")
    async def transfer_session(session_id: str) -> dict[str, Any]:
        """Transfer a session to another device.

        Serializes the session state for transfer and marks
        it for pickup by the target device.

        Args:
            session_id: Session ID to transfer.

        Returns:
            Session transfer token and state.
        """
        svr: AIOSServer | None = cast(Any, router)._server
        if svr is None:
            raise HTTPException(status_code=503, detail="Server not available")

        session = svr.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")

        # Generate transfer state
        transfer_state = {
            "session_id": session.session_id,
            "user_id": session.user_id,
            "metadata": session.metadata,
            "transferred_at": time.time(),
        }

        return {
            "success": True,
            "session_id": session_id,
            "transfer_state": transfer_state,
        }

    @router.get("/sessions")
    async def list_sessions() -> dict[str, Any]:
        """List all active sessions."""
        svr: AIOSServer | None = cast(Any, router)._server
        if svr is None:
            raise HTTPException(status_code=503, detail="Server not available")

        sessions = svr.get_active_sessions()
        return {
            "sessions": [
                {
                    "session_id": s.session_id,
                    "client_id": s.client_id,
                    "user_id": s.user_id,
                    "created_at": s.created_at.isoformat(),
                    "last_active": s.last_active.isoformat(),
                }
                for s in sessions
            ],
            "count": len(sessions),
        }

    # ── Key Management ─────────────────────────────────────────────

    @router.post("/keys/generate")
    async def generate_encryption_key() -> dict[str, Any]:
        """Generate a new encryption key for end-to-end sync.

        Returns:
            The newly generated key as a base64 passphrase.
        """
        key = generate_sync_key()
        passphrase = key_to_passphrase(key)

        return {
            "key": passphrase,
            "key_bytes": len(key),
            "algorithm": "AES-256-GCM",
            "warning": "Save this key securely. It cannot be recovered if lost.",
        }

    @router.post("/keys/validate")
    async def validate_encryption_key(request: dict[str, Any]) -> dict[str, Any]:
        """Validate that an encryption key is correctly formatted.

        Args:
            request: Dict with ``key`` field.

        Returns:
            Whether the key is valid.
        """
        key = request.get("key", "")
        if not key:
            raise HTTPException(status_code=400, detail="Key is required")
        try:
            from aios.cloud.crypto import passphrase_to_key  # noqa: PLC0415

            decoded = passphrase_to_key(key)
            valid = len(decoded) == 32
        except Exception:
            valid = False

        return {"valid": valid}

    # ── Observability (ADR-011) ─────────────────────────────────────

    @router.get("/metrics")
    async def metrics() -> Response:
        """Expose Prometheus metrics for the cloud service (ADR-011)."""
        return metrics_response()

    # ── Health ─────────────────────────────────────────────────────

    @router.get("/health")
    async def cloud_health() -> dict[str, Any]:
        """Get cloud infrastructure health status."""
        engine: SyncEngine = cast(Any, router)._sync_engine
        registry: DeviceRegistry = cast(Any, router)._device_registry
        svr: AIOSServer | None = cast(Any, router)._server

        return {
            "status": "healthy",
            "engine": {
                "entries": engine.count_entries(),
                "encrypted": engine.is_encrypted,
                "last_sync": engine.last_sync_time,
            },
            "devices": {
                "count": registry.device_count(),
                "local_id": registry.local_device_id,
            },
            "server": svr.is_running if svr else False,
            "timestamp": time.time(),
        }

    return router


def _parse_manifest(data: dict[str, Any]) -> SyncManifest:
    """Parse a dict into a SyncManifest."""
    entries_data = data.get("entries", [])
    entries = []

    for entry_data in entries_data:
        timestamp_str = entry_data.get("timestamp", "")
        try:
            timestamp = datetime.fromisoformat(timestamp_str)
        except (ValueError, TypeError):
            timestamp = datetime.now()

        entries.append(
            SyncEntry(
                key=entry_data.get("key", ""),
                value=entry_data.get("value"),
                namespace=entry_data.get("namespace", "default"),
                version=entry_data.get("version", 1),
                checksum=entry_data.get("checksum", ""),
                timestamp=timestamp,
                device_id=entry_data.get("device_id", ""),
                encrypted=entry_data.get("encrypted", False),
            )
        )

    timestamp_str = data.get("created_at", "")
    try:
        created_at = datetime.fromisoformat(timestamp_str)
    except (ValueError, TypeError):
        created_at = datetime.now()

    return SyncManifest(
        device_id=data.get("device_id", ""),
        entries=entries,
        created_at=created_at,
        device_name=data.get("device_name", ""),
        device_type=data.get("device_type", "desktop"),
    )


def _manifest_to_dict(manifest: SyncManifest) -> dict[str, Any]:
    """Convert a SyncManifest to a JSON-serializable dict."""
    return {
        "device_id": manifest.device_id,
        "device_name": manifest.device_name,
        "device_type": manifest.device_type,
        "created_at": manifest.created_at.isoformat(),
        "entries": [
            {
                "key": e.key,
                "value": e.value,
                "namespace": e.namespace,
                "version": e.version,
                "checksum": e.checksum,
                "timestamp": e.timestamp.isoformat(),
                "device_id": e.device_id,
                "encrypted": e.encrypted,
            }
            for e in manifest.entries
        ],
    }
