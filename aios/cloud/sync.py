"""Sync Engine — Encrypted state synchronization across multiple AIOS devices.

Supports:
- End-to-end encryption with AES-256-GCM
- Multi-device peer-to-peer sync with manifest exchange
- Conflict resolution via last-write-wins with version tracking
- Namespaced data organization (config, memory, preferences)
- Device-aware sync: each device tracks its own changes
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aios.cloud.device import DeviceInfo, DeviceRegistry

logger = logging.getLogger(__name__)


@dataclass
class SyncConfig:
    """Configuration for the sync engine.

    Attributes:
        enabled: Whether sync is enabled.
        sync_interval_seconds: Interval between automatic syncs.
        encryption_key: Master encryption key (32 bytes, base64-encoded).
            If provided, all sync data is encrypted end-to-end.
        sync_endpoint: Remote sync server endpoint URL.
        device_id: Unique device identifier.
        max_sync_size_bytes: Maximum payload size for a single sync.
        namespaces: List of namespaces to include in sync.
        conflict_resolution: Conflict resolution strategy.
            - "last_write_wins": Higher version wins (default).
            - "manual": Flag conflicts for user resolution.
    """

    enabled: bool = True
    sync_interval_seconds: int = 60
    encryption_key: str | None = None
    sync_endpoint: str = ""
    device_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    max_sync_size_bytes: int = 10 * 1024 * 1024  # 10MB
    namespaces: tuple[str, ...] = ("default", "config", "memory", "preferences")
    conflict_resolution: str = "last_write_wins"


@dataclass
class SyncEntry:
    """A single syncable data entry with encryption support.

    Attributes:
        key: Entry key (unique within namespace).
        value: Entry value (or encrypted payload if encrypted).
        namespace: Entry namespace for organization.
        version: Version number for conflict resolution.
        checksum: SHA-256 checksum for integrity verification.
        timestamp: When this entry was created/modified.
        device_id: Device that created/modified this entry.
        encrypted: Whether the value is encrypted.
    """

    key: str
    value: Any
    namespace: str = "default"
    version: int = 1
    checksum: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    device_id: str = ""
    encrypted: bool = False

    def __post_init__(self) -> None:
        if not self.checksum:
            self.checksum = self._compute_checksum()

    def _compute_checksum(self) -> str:
        data = f"{self.key}:{json.dumps(self.value, sort_keys=True)}:{self.version}"
        return hashlib.sha256(data.encode()).hexdigest()[:16]

    def verify_checksum(self) -> bool:
        """Verify entry integrity using checksum."""
        expected = self._compute_checksum()
        return self.checksum == expected


@dataclass
class SyncManifest:
    """A manifest describing what data needs to be synced.

    Includes device metadata and a list of entries with their
    current versions, allowing the receiving device to determine
    what needs updating.
    """

    device_id: str
    entries: list[SyncEntry] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    device_name: str = ""
    device_type: str = "desktop"

    @property
    def entry_count(self) -> int:
        return len(self.entries)

    @property
    def namespaces(self) -> set[str]:
        return {e.namespace for e in self.entries}

    def get_entries_by_namespace(self, namespace: str) -> list[SyncEntry]:
        """Get all entries belonging to a specific namespace."""
        return [e for e in self.entries if e.namespace == namespace]

    def get_entry(self, key: str, namespace: str = "default") -> SyncEntry | None:
        """Find a specific entry by key and namespace."""
        for entry in self.entries:
            if entry.key == key and entry.namespace == namespace:
                return entry
        return None


@dataclass
class SyncResult:
    """Result of a sync operation.

    Attributes:
        success: Whether the sync completed successfully.
        entries_synced: Number of entries transferred.
        conflicts: Number of conflicts detected.
        conflicts_resolved: Number of conflicts auto-resolved.
        errors: List of error messages.
        duration_ms: Sync duration in milliseconds.
    """

    success: bool = True
    entries_synced: int = 0
    conflicts: int = 0
    conflicts_resolved: int = 0
    errors: list[str] = field(default_factory=list)
    duration_ms: float = 0.0


class SyncEngine:
    """Encrypted state synchronization across devices.

    The sync engine manages local and remote state, handles encryption,
    resolves conflicts, and produces manifests for exchange with peers.

    Usage:
        engine = SyncEngine()
        engine.put("theme", "dark", namespace="preferences")
        engine.put("language", "en", namespace="preferences")

        # Create manifest for remote sync
        manifest = engine.create_manifest()

        # Apply remote changes
        result = engine.apply_remote_manifest(remote_manifest)
    """

    def __init__(
        self,
        config: SyncConfig | None = None,
        device_registry: DeviceRegistry | None = None,
    ) -> None:
        self._config = config or SyncConfig()
        self._device_registry = device_registry or DeviceRegistry()
        self._local_store: dict[str, SyncEntry] = {}
        self._remote_store: dict[str, SyncEntry] = {}
        self._last_sync: float = 0.0
        self._encryption_key: bytes | None = None

        # Initialize encryption if key is configured
        self._init_encryption()

    def _init_encryption(self) -> None:
        """Initialize encryption from configured key."""
        if self._config.encryption_key:
            try:
                from aios.cloud.crypto import passphrase_to_key  # noqa: PLC0415

                self._encryption_key = passphrase_to_key(self._config.encryption_key)
                logger.info("Sync encryption initialized")
            except Exception as e:
                logger.warning("Failed to initialize sync encryption: %s", e)
                self._encryption_key = None

    # ── Encryption Helpers ─────────────────────────────────────────

    def _encrypt_value(self, entry: SyncEntry) -> SyncEntry:
        """Encrypt a sync entry's value in-place.

        Returns the entry with the value replaced by an encrypted payload.
        """
        if self._encryption_key is None:
            return entry

        try:
            from aios.cloud.crypto import encrypt_entry  # noqa: PLC0415

            encrypted = encrypt_entry(
                key=entry.key,
                value=entry.value,
                encryption_key=self._encryption_key,
                namespace=entry.namespace,
            )
            entry.value = {
                "_encrypted": True,
                "_ciphertext": encrypted.ciphertext,
                "_nonce": encrypted.nonce,
                "_salt": encrypted.salt,
                "_tag": encrypted.tag,
            }
            entry.encrypted = True
        except Exception as e:
            logger.warning("Encryption failed for %s: %s", entry.key, e)

        return entry

    def _decrypt_value(self, entry: SyncEntry) -> Any:
        """Decrypt a sync entry's value.

        Returns the decrypted value, or the original value if not encrypted.
        """
        if not entry.encrypted or self._encryption_key is None:
            return entry.value

        try:
            from aios.cloud.crypto import EncryptedPayload, decrypt_entry  # noqa: PLC0415

            payload = EncryptedPayload(
                ciphertext=entry.value.get("_ciphertext", ""),
                nonce=entry.value.get("_nonce", ""),
                salt=entry.value.get("_salt", ""),
                tag=entry.value.get("_tag", ""),
            )
            return decrypt_entry(
                payload=payload,
                encryption_key=self._encryption_key,
                key=entry.key,
                namespace=entry.namespace,
            )
        except Exception as e:
            logger.warning("Decryption failed for %s: %s", entry.key, e)
            return entry.value

    # ── Local Operations ───────────────────────────────────────────

    def put(self, key: str, value: Any, namespace: str = "default") -> SyncEntry:
        """Store a value locally and mark it for sync.

        Args:
            key: Entry key (unique within namespace).
            value: Data to store.
            namespace: Namespace for organization.

        Returns:
            The created SyncEntry.
        """
        store_key = f"{namespace}:{key}"
        existing = self._local_store.get(store_key)
        version = existing.version + 1 if existing else 1

        entry = SyncEntry(
            key=key,
            value=value,
            namespace=namespace,
            version=version,
            device_id=self._config.device_id,
        )

        # Encrypt if encryption is enabled
        if self._encryption_key is not None:
            entry = self._encrypt_value(entry)

        self._local_store[store_key] = entry
        logger.debug("Stored: %s (v%d)", store_key, version)
        return entry

    def get(self, key: str, namespace: str = "default") -> Any | None:
        """Get a value from local or synced remote store.

        Args:
            key: Entry key.
            namespace: Entry namespace.

        Returns:
            The decrypted value, or None if not found.
        """
        store_key = f"{namespace}:{key}"
        entry = self._local_store.get(store_key)
        if entry is None:
            entry = self._remote_store.get(store_key)
        if entry is None:
            return None
        return self._decrypt_value(entry)

    def delete(self, key: str, namespace: str = "default") -> bool:
        """Delete a value from local store.

        Args:
            key: Entry key.
            namespace: Entry namespace.

        Returns:
            True if the entry was found and deleted.
        """
        store_key = f"{namespace}:{key}"
        if store_key in self._local_store:
            del self._local_store[store_key]
            logger.debug("Deleted: %s", store_key)
            return True
        return False

    def get_all(self, namespace: str | None = None) -> dict[str, Any]:
        """Get all values, optionally filtered by namespace.

        Args:
            namespace: If provided, only return entries in this namespace.

        Returns:
            Dict of key -> decrypted value.
        """
        result: dict[str, Any] = {}
        stores = [self._local_store, self._remote_store]
        for store in stores:
            for store_key, entry in store.items():
                if namespace is None or store_key.startswith(f"{namespace}:"):
                    result[entry.key] = self._decrypt_value(entry)
        return result

    def get_entry_meta(self, key: str, namespace: str = "default") -> dict[str, Any] | None:
        """Get metadata about an entry without decrypting its value.

        Args:
            key: Entry key.
            namespace: Entry namespace.

        Returns:
            Dict with version, timestamp, device_id, checksum, or None.
        """
        store_key = f"{namespace}:{key}"
        entry = self._local_store.get(store_key)
        if entry is None:
            entry = self._remote_store.get(store_key)
        if entry is None:
            return None
        return {
            "key": entry.key,
            "namespace": entry.namespace,
            "version": entry.version,
            "timestamp": entry.timestamp.isoformat(),
            "device_id": entry.device_id,
            "checksum": entry.checksum,
            "encrypted": entry.encrypted,
        }

    def count_entries(self, namespace: str | None = None) -> int:
        """Count entries, optionally filtered by namespace.

        Args:
            namespace: If provided, only count entries in this namespace.

        Returns:
            Number of matching entries.
        """
        if namespace is None:
            return len(self._local_store) + len(self._remote_store)
        prefix = f"{namespace}:"
        local = sum(1 for k in self._local_store if k.startswith(prefix))
        remote = sum(1 for k in self._remote_store if k.startswith(prefix))
        return local + remote

    # ── Sync Operations ───────────────────────────────────────────

    def get_changes_since(self, timestamp: float) -> list[SyncEntry]:
        """Get all entries changed since the given timestamp.

        Args:
            timestamp: Unix timestamp to compare against.

        Returns:
            List of SyncEntry objects changed after the timestamp.
        """
        changes: list[SyncEntry] = []
        cutoff = datetime.fromtimestamp(timestamp, tz=UTC)
        for entry in self._local_store.values():
            if entry.timestamp > cutoff:
                changes.append(entry)
        return changes

    def create_manifest(self) -> SyncManifest:
        """Create a manifest of all local entries for sync.

        Returns:
            SyncManifest with all local entries and device metadata.
        """
        local_device = self._device_registry.local_device
        return SyncManifest(
            device_id=self._config.device_id,
            entries=list(self._local_store.values()),
            device_name=local_device.device_name if local_device else "",
            device_type=local_device.device_type if local_device else "desktop",
        )

    def create_selective_manifest(
        self,
        namespaces: list[str] | None = None,
        since_timestamp: float | None = None,
    ) -> SyncManifest:
        """Create a manifest with selective entries.

        Args:
            namespaces: Only include entries in these namespaces.
                If None, includes all namespaces in config.
            since_timestamp: Only include entries changed after this time.

        Returns:
            SyncManifest with filtered entries.
        """
        selected_namespaces = set(namespaces or self._config.namespaces)
        entries: list[SyncEntry] = []
        cutoff = datetime.fromtimestamp(since_timestamp, tz=UTC) if since_timestamp else None

        for entry in self._local_store.values():
            if entry.namespace not in selected_namespaces:
                continue
            if cutoff is not None and entry.timestamp <= cutoff:
                continue
            entries.append(entry)

        local_device = self._device_registry.local_device
        return SyncManifest(
            device_id=self._config.device_id,
            entries=entries,
            device_name=local_device.device_name if local_device else "",
            device_type=local_device.device_type if local_device else "desktop",
        )

    def apply_remote_manifest(self, manifest: SyncManifest) -> SyncResult:
        """Apply remote entries, resolving conflicts.

        Uses the configured conflict resolution strategy:
        - "last_write_wins": Higher version number wins (default).
        - "manual": Flag conflicts in the result without resolving.

        Args:
            manifest: Remote device's sync manifest.

        Returns:
            SyncResult with details of what was applied.
        """
        result = SyncResult()
        start_time = time.time()

        # Register the remote device if not already known
        if not self._device_registry.has_device(manifest.device_id):
            device = DeviceInfo(
                device_id=manifest.device_id,
                device_name=manifest.device_name,
                device_type=manifest.device_type,
                last_seen=time.time(),
            )
            try:
                self._device_registry.register_device(device)
            except ValueError:
                pass
        else:
            self._device_registry.update_device_status(
                manifest.device_id,
                last_seen=time.time(),
            )

        # Apply each entry
        for remote_entry in manifest.entries:
            store_key = f"{remote_entry.namespace}:{remote_entry.key}"
            local_entry = self._local_store.get(store_key)

            if local_entry is None:
                # New entry from remote
                self._remote_store[store_key] = remote_entry
                result.entries_synced += 1

            elif remote_entry.version > local_entry.version:
                # Remote is newer — update local store
                self._local_store[store_key] = remote_entry
                result.entries_synced += 1

            elif remote_entry.version == local_entry.version:
                # Same version — keep local (prefer our own data)
                result.conflicts += 1
                if self._config.conflict_resolution == "last_write_wins":
                    # Both are same version, keep local
                    result.conflicts_resolved += 1

            else:
                # Local is newer — keep local, flag conflict
                result.conflicts += 1
                if self._config.conflict_resolution == "last_write_wins":
                    result.conflicts_resolved += 1

        self._last_sync = time.time()
        result.duration_ms = (time.time() - start_time) * 1000

        logger.info(
            "Sync from %s: %d entries, %d conflicts, %d resolved in %.0fms",
            manifest.device_name or manifest.device_id,
            result.entries_synced,
            result.conflicts,
            result.conflicts_resolved,
            result.duration_ms,
        )
        return result

    def merge(self, other: SyncEngine) -> int:
        """Merge all entries from another sync engine.

        Useful for testing or merging offline changes.

        Args:
            other: Another SyncEngine instance to merge from.

        Returns:
            Number of entries merged.
        """
        total = 0
        for entry in other._local_store.values():
            store_key = f"{entry.namespace}:{entry.key}"
            existing = self._local_store.get(store_key)
            if existing is None or entry.version >= existing.version:
                self._local_store[store_key] = entry
                total += 1
        logger.info("Merged %d entries from another engine", total)
        return total

    def diff(self, manifest: SyncManifest) -> dict[str, list[SyncEntry]]:
        """Compute the diff between local state and a remote manifest.

        Args:
            manifest: Remote manifest to diff against.

        Returns:
            Dict with:
            - "local_only": Entries only in local store.
            - "remote_only": Entries only in the manifest.
            - "conflicting": Entries with version conflicts.
            - "identical": Entries that match exactly.
        """
        local_only: list[SyncEntry] = []
        remote_only: list[SyncEntry] = []
        conflicting: list[SyncEntry] = []
        identical: list[SyncEntry] = []

        manifest_entries = {f"{e.namespace}:{e.key}": e for e in manifest.entries}
        local_keys = set(self._local_store.keys())
        manifest_keys = set(manifest_entries.keys())

        # Entries only in local
        for key in local_keys - manifest_keys:
            local_only.append(self._local_store[key])

        # Entries only in remote
        for key in manifest_keys - local_keys:
            remote_only.append(manifest_entries[key])

        # Entries in both
        for key in local_keys & manifest_keys:
            local_entry = self._local_store[key]
            remote_entry = manifest_entries[key]
            if local_entry.version > remote_entry.version:
                conflicting.append(local_entry)
            elif remote_entry.version > local_entry.version:
                conflicting.append(remote_entry)
            else:
                identical.append(local_entry)

        return {
            "local_only": local_only,
            "remote_only": remote_only,
            "conflicting": conflicting,
            "identical": identical,
        }

    @property
    def should_sync(self) -> bool:
        """Check if it's time to sync based on the configured interval."""
        return (
            self._config.enabled
            and (time.time() - self._last_sync) >= self._config.sync_interval_seconds
        )

    @property
    def last_sync_time(self) -> float:
        """Get the timestamp of the last sync."""
        return self._last_sync

    @property
    def is_encrypted(self) -> bool:
        """Whether encryption is enabled."""
        return self._encryption_key is not None

    def clear(self) -> None:
        """Clear all local and remote stores."""
        self._local_store.clear()
        self._remote_store.clear()
        self._last_sync = 0.0
        logger.info("Sync stores cleared")

    def clear_remote(self) -> None:
        """Clear only the remote store (keep local data)."""
        self._remote_store.clear()
        logger.info("Remote sync store cleared")

    def get_stats(self) -> dict[str, Any]:
        """Get sync engine statistics.

        Returns:
            Dict with store sizes, last sync time, encryption status.
        """
        return {
            "local_entries": len(self._local_store),
            "remote_entries": len(self._remote_store),
            "total_entries": len(self._local_store) + len(self._remote_store),
            "last_sync": self._last_sync,
            "should_sync": self.should_sync,
            "encrypted": self.is_encrypted,
            "device_id": self._config.device_id,
            "sync_interval": self._config.sync_interval_seconds,
            "namespaces": list(self._config.namespaces),
        }
