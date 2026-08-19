"""Tests for the Phase 6 Cloud infrastructure.

Covers:
- SyncEngine: CRUD, encryption, manifests, diff/merge, conflict resolution
- AIOSServer: session lifecycle, session transfer, WebSocket tracking
- Crypto: encrypt/decrypt, key derivation, AAD binding
- Device Registry: registration, trust, capability queries
- API router: endpoint creation and response shapes
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from aios.cloud.api import _manifest_to_dict, _parse_manifest, create_cloud_router
from aios.cloud.crypto import (
    EncryptedPayload,
    EncryptionError,
    decrypt,
    decrypt_entry,
    derive_key,
    encrypt,
    encrypt_entry,
    generate_sync_key,
    key_to_passphrase,
    passphrase_to_key,
)
from aios.cloud.device import (
    DeviceInfo,
    DeviceRegistry,
    DeviceRegistryConfig,
)
from aios.cloud.server import (
    AIOSServer,
    ServerConfig,
    Session,
)
from aios.cloud.sync import (
    SyncConfig,
    SyncEngine,
    SyncEntry,
    SyncManifest,
    SyncResult,
)

# ═══════════════════════════════════════════════════════════════
# Crypto Tests
# ═══════════════════════════════════════════════════════════════


class TestCryptoEncryption:
    def test_encrypt_decrypt_roundtrip(self):
        key = generate_sync_key()
        original = {"message": "hello world", "number": 42, "list": [1, 2, 3]}
        encrypted = encrypt(original, key)
        assert isinstance(encrypted, EncryptedPayload)
        assert encrypted.ciphertext
        assert encrypted.nonce
        assert encrypted.tag

        decrypted = decrypt(encrypted, key)
        assert decrypted == original

    def test_encrypt_decrypt_string(self):
        key = generate_sync_key()
        original = "Hello, AIOS!"
        encrypted = encrypt(original, key)
        decrypted = decrypt(encrypted, key)
        assert decrypted == original

    def test_wrong_key_fails(self):
        key1 = generate_sync_key()
        key2 = generate_sync_key()
        encrypted = encrypt("secret data", key1)
        with pytest.raises(EncryptionError):
            decrypt(encrypted, key2)

    def test_tampered_ciphertext_fails(self):
        key = generate_sync_key()
        encrypted = encrypt("important data", key)
        encrypted.ciphertext = encrypted.ciphertext[:-1] + "X"  # Tamper
        with pytest.raises(EncryptionError):
            decrypt(encrypted, key)

    def test_key_derivation(self):
        passphrase = "my-secure-passphrase"
        key1, salt = derive_key(passphrase)
        key2, same_salt = derive_key(passphrase, salt)
        assert key1 == key2
        assert len(key1) == 32

    def test_different_salts_produce_different_keys(self):
        passphrase = "my-passphrase"
        key1, _ = derive_key(passphrase)
        key2, _ = derive_key(passphrase)
        assert key1 != key2  # Different salts

    def test_key_passphrase_roundtrip(self):
        key = generate_sync_key()
        passphrase = key_to_passphrase(key)
        decoded = passphrase_to_key(passphrase)
        assert decoded == key

    def test_encrypt_entry_with_aad(self):
        key = generate_sync_key()
        encrypted = encrypt_entry("my-key", {"user": "data"}, key, namespace="preferences")
        assert encrypted.ciphertext
        decrypted = decrypt_entry(encrypted, key, "my-key", namespace="preferences")
        assert decrypted == {"user": "data"}

    def test_decrypt_entry_wrong_namespace_fails(self):
        key = generate_sync_key()
        encrypted = encrypt_entry("my-key", "secret", key, namespace="config")
        with pytest.raises(EncryptionError):
            decrypt_entry(encrypted, key, "my-key", namespace="memory")

    def test_decrypt_entry_wrong_key_fails(self):
        key1 = generate_sync_key()
        key2 = generate_sync_key()
        encrypted = encrypt_entry("my-key", "secret", key1)
        with pytest.raises(EncryptionError):
            decrypt_entry(encrypted, key2, "my-key")

    def test_generate_sync_key_length(self):
        key = generate_sync_key()
        assert len(key) == 32


# ═══════════════════════════════════════════════════════════════
# SyncEngine Tests
# ═══════════════════════════════════════════════════════════════


class TestSyncEngine:
    def test_put_and_get(self):
        engine = SyncEngine()
        engine.put("key1", "value1")
        assert engine.get("key1") == "value1"

    def test_put_with_namespace(self):
        engine = SyncEngine()
        engine.put("key1", "value1", namespace="config")
        assert engine.get("key1", namespace="config") == "value1"
        assert engine.get("key1") is None

    def test_delete(self):
        engine = SyncEngine()
        engine.put("key1", "value1")
        assert engine.delete("key1")
        assert engine.get("key1") is None

    def test_delete_nonexistent(self):
        engine = SyncEngine()
        assert not engine.delete("nonexistent")

    def test_get_all(self):
        engine = SyncEngine()
        engine.put("key1", "value1")
        engine.put("key2", "value2")
        all_items = engine.get_all()
        assert len(all_items) == 2

    def test_get_all_with_namespace(self):
        engine = SyncEngine()
        engine.put("key1", "value1", namespace="config")
        engine.put("key2", "value2", namespace="memory")
        engine.put("key3", "value3", namespace="config")
        config_items = engine.get_all(namespace="config")
        assert len(config_items) == 2

    def test_version_increment(self):
        engine = SyncEngine()
        e1 = engine.put("key1", "v1")
        assert e1.version == 1
        e2 = engine.put("key1", "v2")
        assert e2.version == 2
        assert engine.get("key1") == "v2"

    def test_get_entry_meta(self):
        engine = SyncEngine()
        engine.put("key1", "value1", namespace="ns1")
        meta = engine.get_entry_meta("key1", namespace="ns1")
        assert meta is not None
        assert meta["key"] == "key1"
        assert meta["namespace"] == "ns1"
        assert meta["version"] == 1
        assert meta["device_id"] == engine._config.device_id

    def test_get_entry_meta_not_found(self):
        engine = SyncEngine()
        assert engine.get_entry_meta("nonexistent") is None

    def test_count_entries(self):
        engine = SyncEngine()
        engine.put("a", 1)
        engine.put("b", 2, namespace="config")
        engine.put("c", 3, namespace="config")
        assert engine.count_entries() == 3
        assert engine.count_entries(namespace="config") == 2
        assert engine.count_entries(namespace="other") == 0

    def test_create_manifest(self):
        engine = SyncEngine()
        engine.put("key1", "value1")
        engine.put("key2", "value2", namespace="config")
        manifest = engine.create_manifest()
        assert manifest.device_id == engine._config.device_id
        assert len(manifest.entries) == 2
        assert manifest.namespaces == {"default", "config"}

    def test_create_selective_manifest(self):
        engine = SyncEngine()
        engine.put("k1", "v1")
        engine.put("k2", "v2", namespace="config")
        engine.put("k3", "v3", namespace="preferences")

        # Filter by namespaces
        manifest = engine.create_selective_manifest(namespaces=["config"])
        assert len(manifest.entries) == 1
        assert manifest.entries[0].namespace == "config"

        # Filter by time
        time.sleep(0.01)
        engine.put("k4", "v4")
        since_manifest = engine.create_selective_manifest(since_timestamp=time.time() - 0.1)
        assert len(since_manifest.entries) == 4  # All entries

    def test_apply_remote_manifest(self):
        engine = SyncEngine()
        remote_engine = SyncEngine()
        remote_engine.put("remote_key", "remote_value")
        manifest = remote_engine.create_manifest()

        result = engine.apply_remote_manifest(manifest)
        assert isinstance(result, SyncResult)
        assert result.entries_synced == 1
        assert result.conflicts == 0
        assert engine.get("remote_key") == "remote_value"

    def test_apply_manifest_newer_wins(self):
        local = SyncEngine()
        remote = SyncEngine()

        local.put("shared", "local_v1")
        remote.put("shared", "remote_v1")  # Same version, same value roughly

        # Local has v1, remote has v1
        # Put again on remote to get v2
        remote.put("shared", "remote_v2")  # v2

        manifest = remote.create_manifest()
        result = local.apply_remote_manifest(manifest)
        # Remote has newer version (v2 vs v1)
        assert result.entries_synced >= 1
        assert local.get("shared") == "remote_v2"

    def test_apply_manifest_conflict_local_newer(self):
        local = SyncEngine()
        remote = SyncEngine()

        local.put("shared", "local_v1")
        local.put("shared", "local_v2")  # v2
        remote.put("shared", "remote_v1")  # v1 (older)

        manifest = remote.create_manifest()
        result = local.apply_remote_manifest(manifest)
        assert result.conflicts >= 1
        assert local.get("shared") == "local_v2"  # Local keeps newer

    def test_diff(self):
        local = SyncEngine()
        remote = SyncEngine()

        local.put("local_only", "local")
        remote.put("remote_only", "remote")
        local.put("shared", "local_v1")  # v1 on local
        remote.put("shared", "remote_v1")  # v1 on remote
        remote.put("shared", "remote_v2")  # v2 on remote (newer)

        manifest = remote.create_manifest()
        diff = local.diff(manifest)

        assert len(diff["local_only"]) == 1
        assert diff["local_only"][0].key == "local_only"
        assert len(diff["remote_only"]) == 1
        assert diff["remote_only"][0].key == "remote_only"
        assert len(diff["conflicting"]) == 1  # Remote has v2, local has v1
        assert diff["conflicting"][0].key == "shared"

    def test_merge(self):
        engine1 = SyncEngine()
        engine2 = SyncEngine()
        engine1.put("key1", "from_engine1")
        engine2.put("key2", "from_engine2")

        merged = engine1.merge(engine2)
        assert merged == 1
        assert engine1.get("key1") == "from_engine1"
        assert engine1.get("key2") == "from_engine2"

    def test_should_sync(self):
        config = SyncConfig(enabled=True, sync_interval_seconds=0)
        engine = SyncEngine(config=config)
        assert engine.should_sync

    def test_should_sync_disabled(self):
        config = SyncConfig(enabled=False)
        engine = SyncEngine(config=config)
        assert not engine.should_sync

    def test_clear(self):
        engine = SyncEngine()
        engine.put("key1", "value1")
        engine.clear()
        assert engine.get("key1") is None
        assert engine.count_entries() == 0

    def test_clear_remote(self):
        engine = SyncEngine()
        engine.put("local_key", "local")
        remote_engine = SyncEngine()
        remote_engine.put("remote_key", "remote")

        engine.apply_remote_manifest(remote_engine.create_manifest())
        engine.clear_remote()
        assert engine.get("local_key") == "local"  # Local data survives
        assert "local_key" in engine.get_all()

    def test_get_stats(self):
        engine = SyncEngine()
        engine.put("a", 1)
        engine.put("b", 2)
        stats = engine.get_stats()
        assert stats["local_entries"] == 2
        assert stats["encrypted"] is False
        assert stats["device_id"] == engine._config.device_id
        assert "namespaces" in stats

    def test_sync_entry_checksum(self):
        entry = SyncEntry(key="test", value="data")
        assert entry.checksum
        assert len(entry.checksum) == 16

    def test_sync_entry_verify_checksum(self):
        entry = SyncEntry(key="test", value="data")
        assert entry.verify_checksum()

    def test_sync_entry_verify_checksum_fail(self):
        entry = SyncEntry(key="test", value="data")
        entry.checksum = "tampered"
        assert not entry.verify_checksum()

    def test_encrypted_sync_roundtrip(self):
        key = generate_sync_key()
        passphrase = key_to_passphrase(key)
        config = SyncConfig(encryption_key=passphrase)
        engine = SyncEngine(config=config)

        assert engine.is_encrypted
        engine.put("secret", "sensitive_data")
        assert engine.get("secret") == "sensitive_data"

        # Value is stored encrypted internally
        store_key = "default:secret"
        stored = engine._local_store.get(store_key)
        assert stored is not None
        assert stored.encrypted is True
        assert isinstance(stored.value, dict)
        assert stored.value.get("_encrypted") is True


# ═══════════════════════════════════════════════════════════════
# AIOS Server Tests
# ═══════════════════════════════════════════════════════════════


class TestAIOSServer:
    def test_create_session(self):
        server = AIOSServer()
        session = server.create_session(client_id="client-1", user_id="user-1")
        assert session.client_id == "client-1"
        assert session.user_id == "user-1"
        assert session.is_active
        assert len(session.session_id) == 16  # uuid hex[:16]

    def test_get_session(self):
        server = AIOSServer()
        session = server.create_session(client_id="client-1")
        retrieved = server.get_session(session.session_id)
        assert retrieved is not None
        assert retrieved.session_id == session.session_id

    def test_get_session_nonexistent(self):
        server = AIOSServer()
        assert server.get_session("nonexistent") is None

    def test_end_session(self):
        server = AIOSServer()
        session = server.create_session(client_id="client-1")
        assert server.end_session(session.session_id)
        assert server.get_session(session.session_id) is None

    def test_end_session_nonexistent(self):
        server = AIOSServer()
        assert not server.end_session("nonexistent")

    def test_get_active_sessions(self):
        server = AIOSServer()
        server.create_session(client_id="client-1")
        server.create_session(client_id="client-2")
        assert len(server.get_active_sessions()) == 2

    def test_get_sessions_for_device(self):
        server = AIOSServer()
        server.create_session(client_id="c1", device_id="device-1")
        server.create_session(client_id="c2", device_id="device-1")
        server.create_session(client_id="c3", device_id="device-2")

        device1_sessions = server.get_sessions_for_device("device-1")
        assert len(device1_sessions) == 2
        device2_sessions = server.get_sessions_for_device("device-2")
        assert len(device2_sessions) == 1

    def test_session_tracks_device(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1", device_id="my-device")
        assert session.device_id == "my-device"

    def test_get_active_device_count(self):
        server = AIOSServer()
        server.create_session(client_id="c1", device_id="d1")
        server.create_session(client_id="c2", device_id="d1")
        server.create_session(client_id="c3", device_id="d2")
        assert server.get_active_device_count() == 2

    def test_session_timeout(self):
        config = ServerConfig(session_timeout_minutes=0)  # Immediate timeout
        server = AIOSServer(config=config)
        server.create_session(client_id="c1")

        # Sessions timeout immediately
        assert len(server.get_active_sessions()) == 0

    def test_authenticate_no_auth(self):
        config = ServerConfig(require_auth=False)
        server = AIOSServer(config=config)
        assert server.authenticate("any-key")

    def test_authenticate_with_auth(self):
        config = ServerConfig(require_auth=True, api_keys=["valid-key"])
        server = AIOSServer(config=config)
        assert server.authenticate("valid-key")
        assert not server.authenticate("invalid-key")

    def test_add_remove_api_key(self):
        config = ServerConfig(require_auth=True)
        server = AIOSServer(config=config)
        server.add_api_key("new-key")
        assert server.authenticate("new-key")
        assert server.remove_api_key("new-key")
        assert not server.authenticate("new-key")

    @pytest.mark.asyncio
    async def test_process_request(self):
        server = AIOSServer()
        result = await server.process_request("Generate a Python function")
        assert "success" in result

    def test_server_stats(self):
        server = AIOSServer()
        stats = server.get_server_stats()
        assert "active_sessions" in stats
        assert "agents" in stats
        assert "uptime_seconds" in stats

    @pytest.mark.asyncio
    async def test_start_stop(self):
        server = AIOSServer()
        assert not server.is_running
        await server.start()
        assert server.is_running
        assert server.uptime_seconds > 0
        await server.stop()
        assert not server.is_running

    # ── Session Transfer Tests ─────────────────────────────────

    def test_prepare_session_transfer(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1", user_id="u1", device_id="d1")
        session.state = {"working_on": "project-x"}

        transfer = server.prepare_session_transfer(session.session_id)
        assert transfer is not None
        assert transfer["session_id"] == session.session_id
        assert transfer["user_id"] == "u1"
        assert transfer["transfer_token"]
        assert transfer["original_device_id"] == "d1"
        assert transfer["state"]["working_on"] == "project-x"

    def test_prepare_session_transfer_not_found(self):
        server = AIOSServer()
        assert server.prepare_session_transfer("nonexistent") is None

    def test_accept_session_transfer(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1", device_id="device-a")

        transfer = server.prepare_session_transfer(session.session_id)
        assert transfer is not None
        token = transfer["transfer_token"]

        transferred = server.accept_session_transfer(token, "device-b")
        assert transferred is not None
        assert transferred.session_id == session.session_id
        assert transferred.device_id == "device-b"
        assert transferred.transfer_token == ""  # Token consumed

        # Session shows up under new device
        device_b_sessions = server.get_sessions_for_device("device-b")
        assert len(device_b_sessions) == 1

    def test_accept_invalid_transfer_token(self):
        server = AIOSServer()
        assert server.accept_session_transfer("invalid-token", "device-b") is None

    def test_max_sessions_with_cleanup(self):
        config = ServerConfig(max_sessions=2)
        server = AIOSServer(config=config)
        server.create_session(client_id="1")
        server.create_session(client_id="2")
        # Third session should still work (cleans up stale)
        session = server.create_session(client_id="3")
        assert session is not None
        assert session.client_id == "3"

    # ── WebSocket Tracking Tests ───────────────────────────────

    def test_websocket_registration(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1")
        ws = MagicMock()
        server.register_websocket(session.session_id, ws)
        assert len(server._websocket_connections[session.session_id]) == 1

    def test_websocket_unregistration(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1")
        ws = MagicMock()
        server.register_websocket(session.session_id, ws)
        server.unregister_websocket(session.session_id, ws)
        assert len(server._websocket_connections.get(session.session_id, [])) == 0

    @pytest.mark.asyncio
    async def test_broadcast_to_session(self):
        server = AIOSServer()
        session = server.create_session(client_id="c1")
        ws = AsyncMock()
        server.register_websocket(session.session_id, ws)

        sent = await server.broadcast_to_session(session.session_id, {"type": "test"})
        assert sent == 1
        ws.send_json.assert_called_once_with({"type": "test"})


# ═══════════════════════════════════════════════════════════════
# Device Registry Tests
# ═══════════════════════════════════════════════════════════════


class TestDeviceRegistry:
    def _make_registry(self):
        """Create a DeviceRegistry with a temp path to avoid shared state."""
        tmpdir = tempfile.mkdtemp()
        config = DeviceRegistryConfig(
            registry_path=str(Path(tmpdir) / "devices.json"),
            auto_register_local=True,
        )
        return DeviceRegistry(config=config)

    def test_local_device_created(self):
        registry = self._make_registry()
        assert registry.local_device is not None
        assert registry.local_device.is_self is True
        assert registry.device_count() == 1

    def test_register_peer_device(self):
        registry = self._make_registry()
        peer = DeviceInfo(
            device_id="peer-123",
            device_name="My Laptop",
            device_type="laptop",
        )
        registered = registry.register_device(peer)
        assert registered.device_id == "peer-123"
        assert registered.is_trusted is False
        assert registry.device_count() == 2

    def test_trust_device(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="peer-123")
        registry.register_device(peer)
        assert registry.trust_device("peer-123", trusted=True)
        device = registry.get_device("peer-123")
        assert device is not None
        assert device.is_trusted

    def test_trust_local_device_fails(self):
        registry = self._make_registry()
        assert not registry.trust_device(registry.local_device.device_id, trusted=True)

    def test_trust_nonexistent_device(self):
        registry = self._make_registry()
        assert not registry.trust_device("nonexistent")

    def test_remove_peer_device(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="peer-123")
        registry.register_device(peer)
        assert registry.remove_device("peer-123")
        assert registry.get_device("peer-123") is None

    def test_remove_local_device_fails(self):
        registry = self._make_registry()
        assert not registry.remove_device(registry.local_device.device_id)

    def test_get_trusted_devices(self):
        registry = self._make_registry()
        registry.register_device(DeviceInfo(device_id="trusted-1"))
        registry.register_device(DeviceInfo(device_id="trusted-2"))
        registry.trust_device("trusted-1", trusted=True)
        registry.trust_device("trusted-2", trusted=True)
        assert len(registry.get_trusted_devices()) == 2

    def test_get_online_devices(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="online-peer", last_seen=time.time())
        registry.register_device(peer)
        online = registry.get_online_devices(timeout_seconds=60)
        assert len(online) == 1

    def test_find_devices_with_capability(self):
        registry = self._make_registry()
        peer = DeviceInfo(
            device_id="compute-node",
            capabilities=["sync", "compute"],
        )
        registry.register_device(peer)
        registry.trust_device("compute-node", trusted=True)

        compute_devices = registry.find_devices_with_capability("compute")
        assert len(compute_devices) == 1

        sync_devices = registry.find_devices_with_capability("sync")
        assert len(sync_devices) == 1

        storage_devices = registry.find_devices_with_capability("storage")
        assert len(storage_devices) == 0

    def test_get_sync_partners(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="sync-partner", capabilities=["sync"])
        registry.register_device(peer)
        registry.trust_device("sync-partner", trusted=True)
        assert len(registry.get_sync_partners()) == 1

    def test_update_device_status(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="peer-1", device_name="Old Name")
        registry.register_device(peer)
        updated = registry.update_device_status("peer-1", device_name="New Name")
        assert updated is not None
        assert updated.device_name == "New Name"

    def test_update_nonexistent_device(self):
        registry = self._make_registry()
        assert registry.update_device_status("nonexistent") is None

    def test_has_device(self):
        registry = self._make_registry()
        peer = DeviceInfo(device_id="peer-1")
        registry.register_device(peer)
        assert registry.has_device("peer-1")
        assert not registry.has_device("nonexistent")


# ═══════════════════════════════════════════════════════════════
# SyncResult Tests
# ═══════════════════════════════════════════════════════════════


class TestSyncResult:
    def test_default_values(self):
        result = SyncResult()
        assert result.success is True
        assert result.entries_synced == 0
        assert result.conflicts == 0
        assert result.errors == []

    def test_with_values(self):
        result = SyncResult(
            success=True,
            entries_synced=10,
            conflicts=2,
            conflicts_resolved=1,
            errors=["timeout on entry 5"],
            duration_ms=150.5,
        )
        assert result.entries_synced == 10
        assert result.duration_ms == 150.5


# ═══════════════════════════════════════════════════════════════
# API Router Tests
# ═══════════════════════════════════════════════════════════════


class TestCloudAPIRouter:
    def test_router_creation(self):
        router = create_cloud_router()
        assert router.prefix == "/api/cloud"
        assert router.tags == ["cloud"]

        # Check that routes are registered
        routes = [r.path for r in router.routes]
        assert "/api/cloud/devices" in routes
        assert "/api/cloud/sync/push" in routes
        assert "/api/cloud/sync/pull" in routes
        assert "/api/cloud/sync/status" in routes
        assert "/api/cloud/health" in routes
        assert "/api/cloud/keys/generate" in routes
        assert "/api/cloud/sessions/create" in routes

    def test_router_stores_references(self):
        engine = SyncEngine()
        server = AIOSServer()
        router = create_cloud_router(sync_engine=engine, server=server)
        assert router._sync_engine is engine
        assert router._server is server

    def test_manifest_to_dict_roundtrip(self):
        manifest = SyncManifest(
            device_id="device-1",
            entries=[
                SyncEntry(
                    key="test-key",
                    value={"hello": "world"},
                    namespace="config",
                    version=1,
                    device_id="device-1",
                )
            ],
            device_name="Test Device",
        )
        manifest_dict = _manifest_to_dict(manifest)
        assert manifest_dict["device_id"] == "device-1"
        assert manifest_dict["device_name"] == "Test Device"
        assert len(manifest_dict["entries"]) == 1
        assert manifest_dict["entries"][0]["key"] == "test-key"
        assert manifest_dict["entries"][0]["value"]["hello"] == "world"

        parsed = _parse_manifest(manifest_dict)
        assert parsed.device_id == "device-1"
        assert len(parsed.entries) == 1
        assert parsed.entries[0].key == "test-key"


# ═══════════════════════════════════════════════════════════════
# Session Tests
# ═══════════════════════════════════════════════════════════════


class TestSession:
    def test_session_creation(self):
        session = Session(client_id="client-1")
        assert session.session_id
        assert session.client_id == "client-1"
        assert session.is_active
        assert len(session.session_id) == 16

    def test_session_with_metadata(self):
        session = Session(
            client_id="c1",
            user_id="u1",
            metadata={"app_version": "1.0"},
            device_id="d1",
        )
        assert session.metadata["app_version"] == "1.0"
        assert session.device_id == "d1"

    def test_parse_manifest_empty(self):
        parsed = _parse_manifest({"device_id": "test", "entries": []})
        assert parsed.device_id == "test"
        assert len(parsed.entries) == 0


# ═══════════════════════════════════════════════════════════════
# ServerConfig Tests
# ═══════════════════════════════════════════════════════════════


class TestServerConfig:
    def test_default_config(self):
        config = ServerConfig()
        assert config.host == "127.0.0.1"
        assert config.port == 8766
        assert config.max_sessions == 100
        assert config.require_auth is True

    def test_custom_config(self):
        config = ServerConfig(
            host="0.0.0.0",
            port=9090,
            max_sessions=50,
            require_auth=False,
            enable_websocket=True,
        )
        assert config.host == "0.0.0.0"
        assert config.port == 9090
        assert config.max_sessions == 50
        assert config.enable_websocket is True


class TestSyncConfig:
    def test_default_config(self):
        config = SyncConfig()
        assert config.enabled is True
        assert config.sync_interval_seconds == 60
        assert config.encryption_key is None
        assert config.device_id is not None
        assert "default" in config.namespaces

    def test_custom_config(self):
        config = SyncConfig(
            enabled=False,
            sync_interval_seconds=120,
            encryption_key="test-key",
            namespaces=("config", "memory"),
        )
        assert config.enabled is False
        assert config.encryption_key == "test-key"
        assert config.namespaces == ("config", "memory")


# ═══════════════════════════════════════════════════════════════
# Integration Tests
# ═══════════════════════════════════════════════════════════════


class TestCloudIntegration:
    def test_sync_between_two_engines(self):
        """Test end-to-end sync between two devices."""
        device_a = SyncEngine(config=SyncConfig(device_id="device-a"))
        device_b = SyncEngine(config=SyncConfig(device_id="device-b"))

        # Device A creates data
        device_a.put("theme", "dark", namespace="preferences")
        device_a.put("language", "en", namespace="preferences")

        # Device B creates data
        device_b.put("editor", "vim", namespace="preferences")
        device_b.put("font_size", 14, namespace="preferences")

        # A sends manifest to B
        manifest_a = device_a.create_selective_manifest(namespaces=["preferences"])
        result_b = device_b.apply_remote_manifest(manifest_a)
        assert result_b.entries_synced == 2

        # B can now see A's data
        assert device_b.get("theme", namespace="preferences") == "dark"
        assert device_b.get("language", namespace="preferences") == "en"
        assert device_b.get("editor", namespace="preferences") == "vim"

        # B sends manifest to A (bidirectional sync)
        manifest_b = device_b.create_selective_manifest(namespaces=["preferences"])
        result_a = device_a.apply_remote_manifest(manifest_b)
        assert result_a.entries_synced >= 2

        # A can now see B's data
        assert device_a.get("editor", namespace="preferences") == "vim"
        assert device_a.get("font_size", namespace="preferences") == 14

    def test_encrypted_sync_between_devices(self):
        """Test encrypted end-to-end sync between two devices."""
        key = generate_sync_key()
        passphrase = key_to_passphrase(key)

        device_a = SyncEngine(
            config=SyncConfig(
                device_id="device-a",
                encryption_key=passphrase,
            )
        )
        device_b = SyncEngine(
            config=SyncConfig(
                device_id="device-b",
                encryption_key=passphrase,
            )
        )

        assert device_a.is_encrypted
        assert device_b.is_encrypted

        # Device A stores encrypted data
        device_a.put("secret_message", "Hello from Device A!", namespace="config")
        device_a.put("api_endpoint", "https://api.example.com", namespace="config")

        # Sync to Device B
        manifest_a = device_a.create_selective_manifest(namespaces=["config"])
        result = device_b.apply_remote_manifest(manifest_a)

        # Device B can read decrypted values
        assert result.entries_synced == 2
        assert device_b.get("secret_message", namespace="config") == "Hello from Device A!"
        assert device_b.get("api_endpoint", namespace="config") == "https://api.example.com"

        # Verify data is encrypted at rest
        store_key = "config:secret_message"
        stored_entry = device_a._local_store.get(store_key)
        assert stored_entry is not None
        assert stored_entry.encrypted is True
        assert stored_entry.value.get("_encrypted") is True

    @pytest.mark.asyncio
    async def test_server_session_transfer_integration(self):
        """Test session transfer between devices via server."""
        server = AIOSServer()

        # Device A creates a session
        session = server.create_session(
            client_id="chrome-extension",
            user_id="user-1",
            device_id="device-a",
        )
        session.state = {"current_task": "code review", "file": "main.py"}

        # Device A transfers session to Device B
        transfer = server.prepare_session_transfer(session.session_id)
        assert transfer is not None

        # Device B accepts the transfer
        transferred = server.accept_session_transfer(
            transfer["transfer_token"],
            target_device_id="device-b",
        )
        assert transferred is not None
        assert transferred.device_id == "device-b"

        # Verify Device A no longer has the session
        device_a_sessions = server.get_sessions_for_device("device-a")
        assert len(device_a_sessions) == 0

        # Verify Device B has the session
        device_b_sessions = server.get_sessions_for_device("device-b")
        assert len(device_b_sessions) == 1
        assert device_b_sessions[0].session_id == session.session_id
