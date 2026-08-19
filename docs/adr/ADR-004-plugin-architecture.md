# ADR-004: Plugin Architecture

- **Status:** ✅ Accepted
- **Area:** Extensibility
- **Date:** Phase 0

---

## Context

AIOS needs to connect to a wide and evolving set of external tools and services: GitHub, Docker, databases, browsers, editors, AI providers, communication platforms, and more. Hard-coding these integrations would:
- Make the system brittle and difficult to extend
- Require core changes for every new tool
- Prevent third-party developers from contributing integrations
- Create vendor lock-in with specific service providers

## Decision

**Every tool and service integration in AIOS is a plugin.** The Plugin System defines interfaces, not implementations.

Key decisions:
- **Plugin Interface** — A standard `AIOSPlugin` interface with `init`, `destroy`, `health`, and capability discovery
- **Plugin Registry** — Single source of truth for available capabilities
- **Dynamic loading** — Plugins can be added, removed, enabled, or disabled at runtime
- **Sandboxed execution** — Plugins run in isolated environments with least-privilege permissions
- **Community plugins** — Must be sandboxed and security-reviewed before approval

## Consequences

### Positive
- Anyone can write an AIOS plugin using the SDK
- No vendor lock-in — every provider is swappable
- Core system stays lean — capabilities come from plugins
- Runtime flexibility — plugins can be loaded/unloaded without restart
- Security isolation — a compromised plugin doesn't compromise the system

### Negative
- Plugin API becomes a public interface that must remain stable (or versioned carefully)
- Sandboxing adds performance overhead
- Plugin discovery and compatibility management add complexity
- Security review process for community plugins requires resources

### Neutral
- Plugins are discoverable through the Tool Registry
- Plugin versioning follows the same SemVer scheme as AIOS core

## Compliance

- All external service integrations must be implemented as plugins
- No hard-coded dependencies on any external service
- Plugins must expose capabilities through the standard discovery mechanism
- Plugin sandboxing must prevent escape to the host system

---

## See Also

- [Principle: Everything Is a Plugin](../core/PRINCIPLES.md#2-everything-is-a-plugin)
- [Architecture: Resource Layer](../architecture/ARCHITECTURE.md#layer-5-resource-layer)
- [Phase 1: Plugin System](../phases/PHASE_1_CORE_CLI.md#2-plugin-system)
