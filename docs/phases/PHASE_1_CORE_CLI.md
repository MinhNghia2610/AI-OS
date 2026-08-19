# Phase 1: Core CLI

> **📝 Status:** ✅ Complete

---

## Objective

Build the foundational AIOS command-line interface, plugin system, configuration manager, and logging infrastructure.

## Key Deliverables

### 1. `aios` CLI Binary — ✅ Complete
- Entry-point command with subcommands (`aios init`, `aios run`, `aios config`, `aios plugin`, `aios completion`)
  - `aios init` — Scaffold new AIOS projects with `.aios.yaml` config and `.aios/` data directories
  - `aios run` — Start the daemon, run in foreground, execute commands, or enter interactive REPL
  - `aios config` — View/set configuration with tree view, table summary, and dot-notation key access
  - `aios plugin` — Manage plugins (list, install, remove, enable, disable)
  - `aios completion` — Install or show shell completion scripts for bash, zsh, fish, and PowerShell
- REPL mode for interactive sessions (`aios run --repl`)
- Shell autocompletion for bash, zsh, fish, and PowerShell (via `aios completion install/show`)
- Rich terminal output with colour, panels, tables, and progress indicators

### 2. Plugin System — ✅ Complete
- `AIOSPlugin` abstract base class with `init`, `destroy`, `health`, and capability discovery
- Plugin loader with dynamic Python module discovery from a directory
- Full lifecycle management: `REGISTERED → LOADING → ACTIVE | ERROR | DISABLED → UNLOADED`
- Plugin registry with thread-safe singleton, capability-based lookup, and state filtering
- Plugin type taxonomy: TOOL, AI_MODEL, DATABASE, EDITOR, COMMUNICATION, STORAGE, AGENT, CUSTOM
- **Subprocess sandbox execution** — `SubprocessSandbox` class provides process-level isolation with:
  - Timeout enforcement and automatic subprocess termination
  - Resource limits (CPU time, virtual memory via `resource.RLIMIT_*`)
  - JSON-based stdin/stdout communication protocol
  - Automatic cleanup and error propagation

### 3. Configuration Manager — ✅ Complete
- YAML and TOML configuration file support
- Layered config loading (system → user → project → env → session)
- Environment variable overrides via `AIOS_*` prefix with `__` for nested keys
- Config validation with Pydantic `AIOSConfig` schema (project, logging, plugins, daemon)
- `ConfigManager` class with hot-reload (`reload()`) and session-level overrides (`update_session()`)
- Rich CLI output for viewing current configuration

### 4. Structured Logging — ✅ Complete
- JSON-formatted log output via `structlog` with `orjson` serialization
- Coloured console output mode for development
- Configurable log levels (debug → critical)
- Correlation ID support via `structlog.contextvars` and bound logger context
- OpenTelemetry integration for distributed tracing (dependencies listed)
- **Log rotation and retention** — `RotatingFileHandler` integration with:
  - Configurable maximum file size and backup count
  - Automatic parent directory creation
  - Config schema (`LogRotationConfig`) for `max_bytes`, `backup_count`, `file_path`
  - Graceful fallback when log file path is not writable

### 5. Daemon (`aiosd`) — ✅ Complete
- Unix socket IPC server with `asyncio.start_unix_server`
- IPC client with async (`send_command`) and sync (`send_command_sync`) interfaces
- Command handlers: `ping`, `status`, `shutdown`
- Graceful signal handling (SIGINT/SIGTERM)
- Extensible handler dispatch pattern

## Files

| File | Purpose |
|---|---|
| `aios/cli/app.py` | CLI entry point, typer app, subcommand registration |
| `aios/cli/init_cmd.py` | `aios init` — project scaffolding |
| `aios/cli/run_cmd.py` | `aios run` — daemon, REPL, command execution |
| `aios/cli/config_cmd.py` | `aios config` — view/modify config |
| `aios/cli/plugin_cmd.py` | `aios plugin` — plugin lifecycle management |
| `aios/cli/completion_cmd.py` | `aios completion` — shell completion install/show |
| `aios/config/schema.py` | Pydantic config models (AIOSConfig, LoggingConfig, etc.) |
| `aios/config/manager.py` | Layered config loader and ConfigManager |
| `aios/plugins/base.py` | Plugin interface (AIOSPlugin, PluginContext, HealthStatus) |
| `aios/plugins/registry.py` | Thread-safe plugin registry with capability discovery |
| `aios/plugins/loader.py` | Plugin discovery, loading, and lifecycle management |
| `aios/plugins/sandbox.py` | Subprocess sandbox for isolated plugin execution |
| `aios/logging/setup.py` | Structured logging with structlog and rotation |
| `aios/daemon/server.py` | Unix socket daemon server |
| `aios/daemon/client.py` | IPC client for CLI-daemon communication |

## Tests

173+ tests covering all Phase 1 components:
- CLI: version, help, init, config, plugin, run, and completion commands
- Config: schema validation, loading, env overrides, YAML/TOML, ConfigManager
- Plugins: registry, lifecycle, discovery, loader, error handling, and sandbox
- Logging: configuration, JSON output, console format, bound context, and file rotation
- Daemon: server handlers, client communication, error paths, and timeouts

## Dependencies

- **Requires:** Phase 0 (specification complete)
- **Required by:** Phase 2 (Memory), Phase 3 (Workflow)

## Success Criteria

- [x] `aios --help` displays all available commands
- [x] Plugin can be loaded, invoked, and unloaded at runtime
- [x] Configuration changes take effect without restart
- [x] Logs include structured metadata (timestamp, level, source, trace_id)
- [ ] Test coverage > 80% (currently 68% — see [Testing Stats](README.md))

---

[← Back to Phase Overview](README.md)
