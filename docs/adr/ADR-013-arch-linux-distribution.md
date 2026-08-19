# ADR-013: Arch Linux Distribution Target

- **Status:** ✅ Accepted
- **Area:** Deployment
- **Date:** Phase 0

---

## Context

If AIOS is an AI-native operating layer, the ultimate expression of this vision is a **Linux distribution** where AIOS is pre-installed and configured as the default operating layer. The question: *Which Linux distribution should serve as the base?*

| Distribution | Pros | Cons |
|---|---|---|
| **Ubuntu/Debian** | Widely used, stable, large community | Older packages, release-based updates |
| **Fedora/RHEL** | Enterprise-grade, SELinux | Complex packaging, less AUR-like ecosystem |
| **Arch Linux** | Rolling releases, AUR, minimalism, full control | Steeper learning curve, DIY philosophy |

## Decision

**AIOS will target Arch Linux as its distribution base** in Phase 7, while supporting all mainstream Linux distributions during earlier phases.

Rationale:
- **Rolling releases** — AI advancements don't follow release cycles; continuous updates align better
- **AUR (Arch User Repository)** — Community package ecosystem that matches AIOS's plugin philosophy
- **Minimalism** — Arch's clean base allows AIOS to own the user experience without fighting pre-installed defaults
- **DIY philosophy** — Aligns with AIOS's "Everything Is a Plugin" principle
- **Cutting-edge kernels** — Better support for modern hardware (GPUs, AI accelerators)

## Consequences

### Positive
- **Rolling updates** — Users always have the latest AI capabilities without OS upgrades
- **AUR integration** — AIOS plugins can be distributed through AUR alongside Arch packages
- **Clean foundation** — No legacy desktop environment conflicts
- **Community alignment** — Arch's power-user community matches AIOS's target audience

### Negative
- **Niche audience** — Arch represents a small fraction of Linux users (mitigated: other distros supported in earlier phases)
- **Stability concerns** — Rolling releases can break (mitigated: snapshots, AI-guided recovery)
- **Support burden** — Arch's DIY nature means less standardized troubleshooting

### Neutral
- Pre-Phase 7, AIOS runs on any distro (Ubuntu, Fedora, Arch), ensuring broad accessibility
- The Arch-based distribution is the *final* form, not a requirement for using AIOS

## Compliance

- Pre-Phase 7 builds must support Ubuntu LTS, Fedora, and Arch Linux
- Phase 7 deliverables must include an Arch Linux ISO builder
- The distribution must preserve Arch's AUR compatibility
- Users must be able to "opt out" of AIOS and get a standard Arch experience
- All AIOS-specific packages must be available through a custom repository

---

## See Also

- [Vision: Linux as the Foundation](../core/VISION.md#linux-as-the-foundation)
- [ADR-002: Linux as Foundation](ADR-002-linux-foundation.md)
- [Phase 7: Distribution](../phases/PHASE_7_DISTRIBUTION.md)
