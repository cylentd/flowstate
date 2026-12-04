# Architecture library and reference shelf

Verified: 2026-12-03. Single-repo structure, budgets, and seams live in `shared/architecture.md` and `shared/skills/build-right/`. Start with `core/`, `adapters/`, `app/`, and `contracts/` before reaching for any pattern or library below.

## Boundary and state building blocks

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [pydantic/pydantic](https://github.com/pydantic/pydantic) | Runtime validation and typed models in Python | Boundary payloads outgrow hand-written `need()` dict checks |
| [colinhacks/zod](https://github.com/colinhacks/zod) | Runtime schema validation with inferred TS types | Validating external JSON, env vars, or API contracts in JS/TS |
| [statelyai/xstate](https://github.com/statelyai/xstate) | Explicit finite state machines and statecharts | Complex multi-step workflows with timeouts, retries, or cancellation |
| [OAI/OpenAPI-Specification](https://github.com/OAI/OpenAPI-Specification) | Versioned HTTP API contract spec | Multiple services or external clients share an HTTP boundary |
| [bufbuild/protobuf](https://github.com/bufbuild/protobuf) | Schema-first binary RPC/message contracts | High-throughput or cross-language internal service boundaries |

## Canonical references

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [donnemartin/system-design-primer](https://github.com/donnemartin/system-design-primer) | Distributed systems building blocks (caching, sharding, queues, CAP) | Designing beyond one process or evaluating scaling trade-offs |
| [MicrosoftDocs/architecture-center](https://github.com/MicrosoftDocs/architecture-center) | Cloud and distributed design patterns (circuit breaker, outbox, bulkhead, saga) | Choosing a resilience, messaging, or data-integration pattern |
| [joelparkerhenderson/architecture-decision-record](https://github.com/joelparkerhenderson/architecture-decision-record) | Lightweight ADR formats and examples | Recording a hard-to-reverse architectural trade-off in a multi-person repo |
| [google/eng-practices](https://github.com/google/eng-practices) | Code review and engineering design standards | Calibrating review depth and CL/PR sizing |

## Rules

- Refuse microservices, event sourcing, CQRS, and message brokers below ~3 teams or independent deploy cadences (`build-right` section 3).
- Keep boundary validation inside `adapters/` and `contracts/`; `core/` takes plain typed data and never imports framework or transport libraries.
- Introduce a schema library (`pydantic`, `zod`) at the boundary when the repo has more than a handful of contracts; avoid sprinkling ad-hoc field checks through callers.
