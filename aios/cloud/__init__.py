"""AIOS Cloud — Multi-device sync, end-to-end encryption, session orchestration,
SSO authentication, team workspace management, and deployment automation.

Phase 6 components:
- SyncEngine: Encrypted state synchronization across devices
- AIOSServer: Multi-device session orchestration and remote execution
- Cloud API: FastAPI router with REST endpoints for sync & device management
- Crypto: AES-256-GCM encryption with HKDF key derivation
- Device Registry: Device identity, trust, and capability management
- SSO: OIDC/SAML authentication providers (Google, GitHub, Microsoft, etc.)
- Workspace: Team workspace manager with RBAC
- Deploy: Deployment automation with health checks and rollback
"""

from aios.cloud.api import create_cloud_router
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
from aios.cloud.deploy import (
    DeploymentConfig,
    DeploymentEnvironment,
    DeploymentManager,
    DeploymentStatus,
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
    start_server,
)
from aios.cloud.sso import (
    OIDCConfig,
    SAMLConfig,
    SSOManager,
    SSOProvider,
    SSOProviderConfig,
    SSOSession,
    SSOUser,
    create_auth0_config,
    create_github_config,
    create_google_config,
    create_microsoft_config,
)
from aios.cloud.sync import (
    SyncConfig,
    SyncEngine,
    SyncEntry,
    SyncManifest,
    SyncResult,
)
from aios.cloud.workspace import (
    Workspace,
    WorkspaceConfig,
    WorkspaceManager,
    WorkspaceMember,
    WorkspaceRole,
    WorkspaceVisibility,
)

__all__ = [
    # Server
    "AIOSServer",
    "ServerConfig",
    "Session",
    "start_server",
    # Sync
    "SyncConfig",
    "SyncEngine",
    "SyncEntry",
    "SyncManifest",
    "SyncResult",
    # API
    "create_cloud_router",
    # Crypto
    "EncryptedPayload",
    "EncryptionError",
    "decrypt",
    "decrypt_entry",
    "derive_key",
    "encrypt",
    "encrypt_entry",
    "generate_sync_key",
    "key_to_passphrase",
    "passphrase_to_key",
    # Device
    "DeviceInfo",
    "DeviceRegistry",
    "DeviceRegistryConfig",
    # SSO
    "OIDCConfig",
    "SAMLConfig",
    "SSOManager",
    "SSOProvider",
    "SSOProviderConfig",
    "SSOSession",
    "SSOUser",
    "create_auth0_config",
    "create_github_config",
    "create_google_config",
    "create_microsoft_config",
    # Workspace
    "Workspace",
    "WorkspaceConfig",
    "WorkspaceManager",
    "WorkspaceMember",
    "WorkspaceRole",
    "WorkspaceVisibility",
    # Deploy
    "DeploymentConfig",
    "DeploymentEnvironment",
    "DeploymentManager",
    "DeploymentStatus",
]
