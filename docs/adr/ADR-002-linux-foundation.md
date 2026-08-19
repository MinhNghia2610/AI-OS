# ADR-002: Linux as Foundation

- **Status:** ✅ Accepted
- **Area:** Platform
- **Date:** Phase 0

---

## Context

AIOS could be built as:
- A standalone operating system (writing its own kernel)
- A layer on top of an existing OS (Windows, macOS, Linux)
- A fully managed cloud service

Building a custom kernel is a decades-long undertaking with no clear benefit — the kernel is a solved problem. Existing consumer OSes (Windows, macOS) are closed ecosystems. The project needed an open, mature, hardware-supported foundation.

## Decision

**AIOS will be built as a software layer on top of Linux**, with Arch Linux as the long-term target distribution.

Linux provides:
- **Proven stability and security** — 30+ years of production use
- **Vast ecosystem** — Tools, package managers, filesystems
- **Hardware support** — From ARM to x86, embedded to server
- **Containerization** — systemd-nspawn, Docker, Podman
- **Open ecosystem** — No vendor lock-in, full control

AIOS does not replace the kernel. It orchestrates and augments it.

## Consequences

### Positive
- Immediate access to Linux's hardware support, drivers, and filesystems
- Can leverage existing Linux tools and packages
- Containerization provides sandboxing for plugin execution
- No need to reinvent process management, scheduling, or memory management
- Portability across any Linux distribution

### Negative
- Dependency on Linux's evolution (but this is a stable dependency)
- Cannot use platform-specific features of Windows or macOS
- End users need Linux familiarity (mitigated by AI guidance)

### Neutral
- Final goal is an Arch Linux-based distribution, but early phases run on any distro
- The AI layer abstracts away most Linux complexity from the user

## Compliance

- All core AIOS components must run on any mainstream Linux distribution (Ubuntu, Fedora, Arch)
- No dependency on Windows or macOS-specific APIs
- Containerization for plugins must support Linux-native mechanisms

---

## See Also

- [Vision: Linux as the Foundation](../core/VISION.md#linux-as-the-foundation)
- [ADR-013: Arch Linux Distribution Target](ADR-013-arch-linux-distribution.md)
- [Phase 7: Distribution](../phases/PHASE_7_DISTRIBUTION.md)
