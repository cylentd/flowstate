# TDD library and reference shelf

Verified: 2026-12-03. The TDD loop, receipts, and rules live in `claude/rules/tests.md` and `shared/skills/testing/`. Use standard test runners and pure functions first; add fakes or property generators only at real boundaries or invariant-heavy logic.

## Python TDD libraries

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [pytest-dev/pytest](https://github.com/pytest-dev/pytest) | Test runner, fixtures, parametrization | Default Python test runner |
| [HypothesisWorks/hypothesis](https://github.com/HypothesisWorks/hypothesis) | Property-based testing with automatic shrinking | Parsers, serializers, math/pricing invariants, state machines, round-trips |
| [adamchainz/time-machine](https://github.com/adamchainz/time-machine) | Fast C-level clock freezing for `datetime` and `time` | Testing schedules, expirations, windows, or time zones without real wall time |
| [lundberg/respx](https://github.com/lundberg/respx) | Deterministic HTTP mock transport for `httpx` | Adapter contract tests against recorded HTTP fixtures |

## JavaScript / TypeScript TDD libraries

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [vitest-dev/vitest](https://github.com/vitest-dev/vitest) | Fast TS/ESM test runner with fake timers and watch mode | TS/Vite projects (use built-in `node --test` when zero-dependency Node suffices) |
| [dubzzz/fast-check](https://github.com/dubzzz/fast-check) | Property-based testing with shrinking for JS/TS | Invariants, reducers, parsers, and model-based state-machine testing |
| [mswjs/msw](https://github.com/mswjs/msw) | Network-level HTTP interception for Node and browser | Testing API adapters and UI flows against deterministic fixtures without mocking `fetch` internals |

## Reference repos

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [obra/superpowers](https://github.com/obra/superpowers) | Strict red-green-refactor agent TDD skill | Checking anti-rationalization patterns for test-first discipline |
| [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | Spec-to-test agent workflow skills | Comparing test-first scaffolding workflows |

## Rules

- Prefer passing a clock or fake adapter into `core/` over monkeypatching globals; reach for `time-machine` or `msw` only when third-party code owns the call.
- Use property-based tests (`hypothesis`, `fast-check`) for pure `core/` invariants and round-trips; pin a seed or keep regression examples deterministic in CI.
- Every new behavior starts with a failing test that fails for the right reason, never an import or syntax error (`testing` SKILL.md section 2).
