# Test strategy and layering shelf

Verified: 2026-12-03. Strategy, cadence, level choice, receipts, and mutation policy live in `~/.agents/skills/testing/` and `~/.agents/skills/testing/framework/`. Pick the cheapest level that can observe the oracle before adding a heavier tool below.

## Tools by test layer

| Layer | Repo | What it is for | Reach for it when |
| --- | --- | --- | --- |
| Browser / E2E / visual | [microsoft/playwright](https://github.com/microsoft/playwright) | Cross-browser automation, traces, network blocking | Journey tests, computed-style goldens, and live-DOM verification |
| Accessibility | [dequelabs/axe-core](https://github.com/dequelabs/axe-core) | Automated WCAG/ARIA rule checks in browser tests | Catching contrast, label, and landmark regressions inside Playwright |
| API contract / fuzz | [schemathesis/schemathesis](https://github.com/schemathesis/schemathesis) | Property-based fuzzing generated from OpenAPI / GraphQL specs | Verifying HTTP endpoints against their published schema and edge payloads |
| Mutation (Python) | [boxed/mutmut](https://github.com/boxed/mutmut) | Full-repo Python mutation testing | Deep milestone audit beyond `testing/scripts/mutate.py`'s bounded diff sample |
| Mutation (JS/TS) | [stryker-mutator/stryker-js](https://github.com/stryker-mutator/stryker-js) | JS/TS mutation testing with HTML reports | Auditing assertion strength on TypeScript/Node modules at milestones |
| Load & soak | [grafana/k6](https://github.com/grafana/k6) | Scriptable JS load, spike, and soak testing | Proving latency percentiles and concurrency limits before production |
| Load (Python) | [locustio/locust](https://github.com/locustio/locust) | Python user-behavior load testing | Modeling multi-step stateful user traffic in Python repos |

## Canonical references

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [goldbergyoni/javascript-testing-best-practices](https://github.com/goldbergyoni/javascript-testing-best-practices) | Comprehensive JS/Node testing patterns across layers | Designing Node/TS integration, API, and component test suites |
| [google/eng-practices](https://github.com/google/eng-practices) | Testing-in-review standards and test maintainability | Reviewing whether a test proves behavior or mirrors implementation |

## Rules

- One test, one selection marker (`testing/framework/strategy.md` section 2). Keep unit/contract checks under 10 s for local feedback; run mutation, load, and full browser sweeps at explicit milestones.
- Block outbound network in every layer except `smoke`; record traces on failure only.
- Never replace a missing contract or unit test with an E2E test; every journey test must name the boundary risk a cheaper layer cannot see.
