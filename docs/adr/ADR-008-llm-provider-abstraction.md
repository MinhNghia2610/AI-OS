# ADR-008: Provider-Agnostic LLM Layer

- **Status:** ✅ Accepted
- **Area:** AI
- **Date:** Phase 0

---

## Context

AIOS depends on large language models for its agents. The LLM landscape is rapidly evolving with new providers and models appearing regularly. Building dependency on a single provider (OpenAI, Anthropic, Google, etc.) would:
- Create vendor lock-in
- Make the system brittle to pricing or API changes
- Prevent using local/open-source models
- Limit user choice and sovereignty

## Decision

**All LLM interactions go through a unified, provider-agnostic interface.** No agent should know or care which provider is serving its requests.

```typescript
interface LLMProvider {
  id: string;
  name: string;
  models: string[];
  complete(request: CompletionRequest): Promise<CompletionResponse>;
  stream(request: CompletionRequest): AsyncIterable<CompletionChunk>;
  embed(text: string): Promise<number[]>;
  health(): Promise<HealthStatus>;
}
```

Key decisions:
- Model selection is **capability-based** (e.g., `capability-heavy`, `capability-light`), not hard-coded to specific model names
- Providers map capability tags to concrete models at runtime
- Multiple providers can be configured simultaneously with automatic failover
- Local models (Ollama) are first-class citizens alongside cloud APIs
- Provider selection can be per-agent, per-task, or automatic based on cost/latency requirements

## Consequences

### Positive
- **No vendor lock-in** — Users can switch providers freely
- **Cost optimization** — Different agents can use different providers based on cost/latency needs
- **Resilience** — Automatic failover if a provider goes down
- **Local-first option** — Users with privacy requirements can run fully locally
- **Future-proof** — New providers can be added via the plugin interface without core changes

### Negative
- **Abstraction overhead** — Capability mapping adds complexity vs. direct model selection
- **Inconsistent capabilities** — Different providers have different strengths; capability mapping may be imperfect
- **Latency variance** — Provider performance varies, making latency guarantees harder

### Neutral
- The LLM Provider is implemented as a plugin (following ADR-004)
- Capability-based selection requires ongoing calibration as models evolve

## Compliance

- All model interactions must go through the `LLMProvider` interface
- No agent code may reference a specific model or provider by name
- Every model reference in configuration must use capability tags, not model IDs
- At least one local provider (Ollama) and one cloud provider must be supported at launch

---

## See Also

- [Principle: LLM Is Replaceable](../core/PRINCIPLES.md#5-llm-is-replaceable)
- [Architecture: AI Model Plugins](../architecture/ARCHITECTURE.md#layer-5-resource-layer)
- [ADR-004: Plugin Architecture](ADR-004-plugin-architecture.md)
