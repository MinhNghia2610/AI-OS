"""Pydantic models for AIOS configuration validation."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, ClassVar

from pydantic import BaseModel, Field, field_validator
from pydantic import ValidationError as ConfigValidationError


class LogLevel(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class LogRotationConfig(BaseModel):
    """Log rotation and retention configuration."""

    enabled: bool = False
    max_bytes: int = 10 * 1024 * 1024  # 10 MB
    backup_count: int = 5
    file_path: str = "~/.aios/logs/aios.log"


class LoggingConfig(BaseModel):
    """Structured logging configuration."""

    level: LogLevel = LogLevel.INFO
    json_format: bool = True
    service_name: str = "aios"
    rotation: LogRotationConfig = Field(default_factory=LogRotationConfig)


class PluginConfig(BaseModel):
    """Plugin system configuration."""

    directory: str = "~/.aios/plugins"
    sandbox: str = "subprocess"  # "subprocess" | "wasm"
    enable_community: bool = False
    timeout_seconds: int = 30
    allowed_capabilities: list[str] = Field(
        default_factory=lambda: ["read_only"],
    )


class MemorySessionConfig(BaseModel):
    """Session memory configuration."""

    capacity: int = 500
    default_ttl_seconds: int = 3600
    summarize_threshold: int = 200


class MemoryUserConfig(BaseModel):
    """User memory configuration."""

    db_path: str = "~/.aios/memory/user.db"


class MemoryProjectConfig(BaseModel):
    """Project memory configuration."""

    enabled: bool = True
    db_path: str = "~/.aios/memory/project.db"


class EmbeddingConfig(BaseModel):
    """Embedding provider configuration.

    Attributes:
        provider: The embedding provider type.
            - ``"ngram"``: Fast character n-gram hashing (default, zero dependencies).
            - ``"sentence_transformers"``: ML-based via sentence-transformers
              (requires ``pip install aios[embeddings]``).
        model_name: The model name for sentence_transformers provider.
            Ignored for ngram provider. Examples:
            - ``"all-MiniLM-L6-v2"`` (384 dims, fast, good quality — default)
            - ``"all-mpnet-base-v2"`` (768 dims, slower, best quality)
    """

    model_config: ClassVar[dict[str, Any]] = {"protected_namespaces": ()}  # type: ignore[assignment]

    provider: str = "ngram"
    model_name: str = "all-MiniLM-L6-v2"


class MemoryKnowledgeBaseConfig(BaseModel):
    """Knowledge base configuration."""

    db_path: str = "~/.aios/memory/knowledge.db"
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)


class MemoryKnowledgeGraphConfig(BaseModel):
    """Knowledge graph configuration."""

    db_path: str = "~/.aios/memory/graph.db"


class MemoryConfig(BaseModel):
    """Memory system configuration."""

    enabled: bool = True
    session: MemorySessionConfig = Field(default_factory=MemorySessionConfig)
    user: MemoryUserConfig = Field(default_factory=MemoryUserConfig)
    project: MemoryProjectConfig = Field(default_factory=MemoryProjectConfig)
    knowledge_base: MemoryKnowledgeBaseConfig = Field(default_factory=MemoryKnowledgeBaseConfig)
    knowledge_graph: MemoryKnowledgeGraphConfig = Field(default_factory=MemoryKnowledgeGraphConfig)


class EventBusConfig(BaseModel):
    """Event bus configuration."""

    enabled: bool = True
    db_path: str | None = "~/.aios/events.db"
    max_history: int = 10000


class WorkflowConfig(BaseModel):
    """Workflow engine configuration."""

    enabled: bool = True
    max_concurrent_tasks: int = 5
    default_task_timeout_seconds: int = 300
    default_max_retries: int = 3
    priority_escalation_seconds: int = 60


class LLMProviderConfig(BaseModel):
    """Configuration for a single LLM provider instance.

    Attributes:
        provider_type: Provider type ("openai" | "ollama" | ...).
        model: Fallback default model ID used when no capability
            mapping matches (ADR-008 compliant selection is preferred).
        capability_models: Maps capability tags (``capability-light``,
            ``capability-balanced``, ``capability-heavy``) to concrete
            model IDs for this provider (ADR-008).
    """

    provider_type: str = "openai"  # "openai" | "ollama" | ...
    model: str = "gpt-4o"
    capability_models: dict[str, str] = Field(default_factory=dict)
    api_key: str | None = None
    api_base: str | None = None
    timeout_seconds: int = 60
    max_retries: int = 3
    temperature: float = 0.7
    max_tokens: int = 4096
    extra: dict[str, object] = Field(default_factory=dict)


class LLMConfig(BaseModel):
    """LLM provider configuration."""

    enabled: bool = True
    default_provider: str = "openai"
    providers: dict[str, LLMProviderConfig] = Field(
        default_factory=lambda: {
            "openai": LLMProviderConfig(
                provider_type="openai",
                model="gpt-4o",
                capability_models={
                    "capability-light": "gpt-4o-mini",
                    "capability-balanced": "gpt-4o",
                    "capability-heavy": "gpt-4o",
                },
            ),
            "ollama": LLMProviderConfig(
                provider_type="ollama",
                model="llama3.2:3b",
                api_base="http://localhost:11434",
                timeout_seconds=120,
                capability_models={
                    "capability-light": "llama3.2:3b",
                    "capability-balanced": "llama3.2:3b",
                    "capability-heavy": "llama3.2:70b",
                },
            ),
        }
    )


class TLSConfig(BaseModel):
    """TLS/HTTPS configuration for JARVIS servers.

    Attributes:
        enabled: Whether TLS/HTTPS is enabled.
        auto_generate: Whether to auto-generate a self-signed
            certificate if one doesn't exist (requires openssl CLI).
        cert_path: Path to the PEM certificate file.
        key_path: Path to the PEM private key file.
    """

    enabled: bool = False
    auto_generate: bool = True
    cert_path: str = "~/.aios/certs/jarvis-cert.pem"
    key_path: str = "~/.aios/certs/jarvis-key.pem"


class DesktopCompositorConfig(BaseModel):
    """Desktop compositor (Smithay/Wayland) configuration."""

    target_frame_rate: int = 120
    vsync: bool = True
    adaptive_sync: bool = True
    gpu_acceleration: bool = True
    partial_damage: bool = True
    hardware_cursors: bool = True
    buffer_count: int = 3


class DesktopThemeConfig(BaseModel):
    """Desktop theme configuration."""

    mode: str = "dark"
    primary_color: str = "#00f0ff"
    background: str = "#0a0a16"
    surface: str = "#14142a"
    font_family: str = "Inter, system-ui, sans-serif"
    corner_radius: int = 10
    blur_enabled: bool = True
    animations_enabled: bool = True


class DesktopConfig(BaseModel):
    """Desktop environment configuration."""

    enabled: bool = True
    compositor: DesktopCompositorConfig = Field(default_factory=DesktopCompositorConfig)
    theme: DesktopThemeConfig = Field(default_factory=DesktopThemeConfig)
    ipc_socket: str = "/tmp/aios-desktop.sock"
    auto_start: bool = True
    ai_overlay_enabled: bool = True
    ai_overlay_keybind: str = "CapsLock"
    voice_enabled: bool = True
    voice_hotword: str = "aios"
    app_launcher_keybind: str = "Alt+Space"


class ServerAuthConfig(BaseModel):
    """Authentication configuration for JARVIS/Cloud servers.

    Attributes:
        enabled: Whether authentication is required.
        token: Shared secret token for API/WebSocket authentication.
            If empty, a random token is generated on first start.
        rate_limit_per_minute: Max requests per minute per IP.
        allowed_origins: CORS allowed origins (empty = same-origin only).
        tls: TLS/HTTPS configuration.
    """

    enabled: bool = False
    token: str = ""
    rate_limit_per_minute: int = 60
    allowed_origins: list[str] = Field(default_factory=list)
    tls: TLSConfig = Field(default_factory=TLSConfig)


class DaemonConfig(BaseModel):
    """Daemon (aiosd) configuration."""

    socket_path: str = "/tmp/aiosd.sock"
    log_level: LogLevel = LogLevel.INFO
    max_plugins: int = 50
    heartbeat_interval_seconds: int = 15


class AIOSConfig(BaseModel):
    """Top-level AIOS configuration."""

    project_name: str = "default"
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    plugins: PluginConfig = Field(default_factory=PluginConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    events: EventBusConfig = Field(default_factory=EventBusConfig)
    workflow: WorkflowConfig = Field(default_factory=WorkflowConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    server: ServerAuthConfig = Field(default_factory=ServerAuthConfig)
    desktop: DesktopConfig = Field(default_factory=DesktopConfig)

    @field_validator("project_name")
    @classmethod
    def project_name_must_be_valid(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("project_name must not be empty")
        return v.strip()


# Re-export ValidationError under a friendlier name
__all__ = [
    "AIOSConfig",
    "ConfigValidationError",
    "DaemonConfig",
    "DesktopCompositorConfig",
    "DesktopConfig",
    "DesktopThemeConfig",
    "EmbeddingConfig",
    "EventBusConfig",
    "LLMConfig",
    "LLMProviderConfig",
    "LogLevel",
    "LoggingConfig",
    "LogRotationConfig",
    "MemoryConfig",
    "MemoryKnowledgeBaseConfig",
    "MemoryKnowledgeGraphConfig",
    "MemoryProjectConfig",
    "MemorySessionConfig",
    "MemoryUserConfig",
    "PluginConfig",
    "ServerAuthConfig",
    "TLSConfig",
    "WorkflowConfig",
]
