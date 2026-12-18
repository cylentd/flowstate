# Repository adoption of the test strategy

Use the same TDD-first strategy and report contract across repos, with stack-specific commands. This inventory records inspected configuration, not timings measured in this change. A plan in this table is not an activated schedule or a claim of completed migration.

## Repos with automatic land adapters

| Repo | Current evidence | Required adapter change |
| --- | --- | --- |
| agent-config | .testsched.json runs testsched/tests plus scripts/run_suites.py; test and test_full are identical | Cheap affected suites once; retain full all-tools regression for milestones. Shared land_gate defaults to cheap guards; opt in to mutation at milestones. Add native per-test receipts without duplicating the scheduler's logs. |
| staff-demo | .testsched.json and scripts/land.ps1 run full pytest then mutation; sales-review has integration and golden markers | Land excludes integration and golden; milestone runs all products, real-data acceptance and one mutation sample since the prior milestone. Missing private data fails required acceptance. Preserve kronos-ctm coverage. |
| sample-api | .testsched.json uses full pytest for both profiles and land_gate; .testing.json configures mutation | Identify pure/contract tests before declaring a cheap selector; move full regression and mutation to milestones. Do not disable the shared worker budget in worker briefs. |
| worker-app | tests/README.md defines impact/layers; .testsched.json has --repeat-new 10 and detached postland; scripts/testlog.py and tests/runlog.py track history | Preserve impact selection and existing reports. Remove routine ten-repeat screening and input-identical full postland runs when its adapter is migrated; use targeted flake diagnosis, a narrow deployment smoke and milestone regression instead. |
| grid-demo | .testsched.json runs Vitest, Blender, Playwright and land_gate on every land | Cheap core/contracts on land; Blender, broad E2E and full regression at milestones. A changed toolchain or critical journey triggers its relevant deeper lane before land. |
| media-app | Local-only scripts/land.ps1; CLAUDE.md describes a small offline pytest suite | Keep the full suite as the cheap lane if measurements still fit; do not invent a remote/push step. Golden changes need scoped semantic evidence. Add receipts. |

## Repos with local test commands

| Repo | Existing source | Strategy application |
| --- | --- | --- |
| demo-site | CLAUDE.md Testing; pure Python, build/contract and Node harness tests | Keep small suite if cheap; distinguish subprocess/build work from pure units. Mutation at milestone, not before every land. Node absence is an explicit missing lane. |
| seat-scout | AGENTS.md Testing; npm test, pure cores, rendered HTML, optional real scan | Own logic in units, report rendering separately, real scan only in explicit acceptance. Missing scan data is not a completed acceptance pass. |
| inventory-demo-watch | AGENTS.md Testing; pytest, pure rules and fake-browser boundary tests; origin/master | Preserve master base and offline browser fakes. Select affected cheap tests; full deterministic regression and bounded mutation at milestones. Live smoke must not compete with the production poller. |
| sample-ui | CLAUDE.md Testing, docs/adoption.md, sim/run/SPEC.md; Python/Node plus optional Godot; mutation caps set to 1000 | Keep small Python/Node lane cheap; Godot when affected and at milestones. Replace effectively uncapped mutation with an approved bounded milestone sample; update adoption crosswalk without resetting frozen tests. |
| model-demo | AGENTS.md Testing; default excludes slow, real-save fixture optional | Retain fast default; slow and real-save validation at milestones. Required real-save acceptance cannot silently skip. No remote is configured, so do not invent origin/main or a push. |
| pokemon-card-store | docs/TESTING_STRATEGY.md, Jest/RTL, Playwright; external-service integrations described | TDD in pure cart/validation/payment decisions, isolated contract/integration for webhooks and inventory, a few sandbox checkout/admin journeys. Never prove payment behavior solely with goldens. |
| alohahawaiianbbq | CLAUDE.md and MOBILE_TESTING.md; package.json has build/domain check, no test command | Record the automated coverage gap. Add TDD-backed pure hydration/state contracts before claiming a fast test lane exists; keep mobile/deployed smoke separate. Build success is not a test report. |
| pathology-test-automation | AGENTS.md, CLAUDE.md, docs/layer-rules and .github test agents/instructions | Crosswalk existing clinical/regulated governance first. Do not waive evidence or validation required by the repo; TDD and cheap local feedback coexist with human-approved qualification lanes. |
| forge-demo | Git repo exists; no root test script or Testing section found in this inventory | Discover the actual stack and owned code before prescribing a command. Adopt the strategy as guidance; automated coverage and reporting remain unverified. |

## Upstream and reference repositories

REA's docs/testing.md already separates local/changed, boundary and acceptance lanes and warns that an empty selection is not proof. Use its native receipts and preserve mandatory maintainer CI; do not impose a Python selector or replace its workflow-first coverage policy with duplicated unit coverage.

agent-browser, anthropic-skills, awesome-claude-skills and claude-code-best-practice are tooling/reference checkouts, not blanket targets for editing upstream rules. Apply TDD and focused local feedback to Owner's changes there, while preserving their own CI and contribution requirements. This folder is the source specification, versioned in agent-config since October 30, 2026 (it was the unversioned agentic-testing-framework folder); its documents are not an implemented runner.

## Tooling status, October 30, 2026

| Item | Documented | Implemented | Measured | Installed |
| --- | --- | --- | --- | --- |
| Lanes, receipts, hard deadline | Yes | Yes, tested | No | Yes |
| TDD check (`tdd.scope`) | Yes | Yes, tested | No | Yes; enforced in no repo yet |
| Milestone and bounded mutation | Yes | Yes, fake adapters only | No real mutation run | Yes |
| Quality report | Yes | Yes, fixtures only | No real history imported | Yes |
| Per-repo adapters | Inventory above | None in this tooling work | No | No |

## Rollout evidence

Before marking a repo migrated, record its exact cheap/full/milestone commands, measured quiet-machine times, receipt location, impact-selection fallback, mandatory deeper checks, and frozen-expectation review process. Check the scheduler, its bypass/fallback, worker briefs and post-push jobs; changing a document alone changes none of those paths.

No existing test is deleted, loosened or reapproved by this strategy. The revamp in [strategy.md](strategy.md) is separate: until November 30, 2026, its branches may do so under a `Test-Revamp:` trailer. The exception expired on 2026-11-30. Changes to default enforcement remain reviewable separately from doc adoption. This inventory was inspected October 30, 2026; the source framework snapshot identifies itself as draft 0.4 of October 8, 2026.

## Layer selection evidence, 2026-12-03

agent-config selects suite files by path (`scripts/impact.py`, map in `scripts/impact.json`). It does not select by level or behavior, and a selected suite is not an executed one. No selector or runner changed.

| demo-app observation at 397afba8b (supplied by the Orchestrator, not re-run) | Value |
| --- | --- |
| Static default selection | 4 journeys sharing 2 browser kinds |
| Valley-only receipt, wall | 10.8 s |
| Valley-only receipt, summed checks | 3.4 s |
| Valley-only receipt, unattributed | 7.4 s |
| Full-suite time, savings, browser launches | not measured |
