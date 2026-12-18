# TDD-first test strategy

This is the default strategy for Owner's repositories. Start here before adopting the framework. Repo-specific commands and risk decisions belong in the repo's Testing section; adoption status belongs in [repository-rollout.md](repository-rollout.md). Required upstream, release, safety and regulatory checks still apply. A document change does not mean a runner has been migrated.

## 1. Start with TDD

For each behavior, in this order:

1. State the input and observable outcome from the requirement. Search existing tests by intent before adding coverage.
2. Choose the cheapest test level that can prove that outcome. Write one atomic test, or one parameterized family for distinct input classes.
3. Run that test against unchanged production code. It must fail at the intended assertion, not on import, fixture setup, or missing tools. Save the red result.
4. Implement the smallest production change that makes it pass. Save the green result for that same test and its input version.
5. Refactor with the test green, then run the affected cheap tests. Do not run mutation or the full regression suite for each TDD loop.

A regression starts by reproducing the defect. A genuinely non-behavioral change records a Test-Exempt reason; an exemption is not proof of effectiveness. Where the repo tests a deployed product that cannot be changed locally, record the limitation and use the baseline sensitivity mechanism rather than claiming local red-to-green evidence.

### Starting state and setup

Name the behavior under test and the preconditions it needs. A precondition is a fact that must hold when the behavior starts, such as a cart containing one item. Setup is how the test creates that state. If a fixture or dependency establishes a named precondition, have the building block fail clearly when it cannot establish it. See [rulebook 3.8.1 and 4.7.7](rulebook.md).

Give independently meaningful behaviors separate atomic tests. Each test arranges its own starting state. Do not call another test, borrow its mutable output, or depend on test order. A single behavior can take several interactions. Keep an explicitly scoped cross-boundary journey where its named risk requires the real flow.

In UI tests, use existing isolated test APIs or fixtures to seed mutable data owned by the test or worker. Use real user interactions for every step whose behavior the test asserts. If the criterion covers adding an item and completing checkout, drive both through the UI. If it covers only checkout, seed the cart first. See the [page object model guide](POM.md) for UI operations and fixture ownership.

Keep unit and component setup in the test process. Construct the inputs through functions, builders or render fixtures.

## 2. Give each behavior one owning level

| Test level | Owns | Must not do |
| --- | --- | --- |
| Unit | Pure rules, calculations, boundaries, error decisions | Start a browser, process, server or database; use real disk, network, clock or ambient environment |
| Contract | Shapes, compatibility and error contracts at a boundary, including stub fidelity | Re-prove all business rules or contact a live provider |
| Integration | Wiring between real local modules and adapters, with isolated temporary resources | Re-enumerate unit cases or depend on another test's state |
| Component / rendering | One surface's behavior and presentation using controlled data | Use a full app journey to test pure logic |
| E2E / journey | A small set of critical cross-boundary user outcomes | Repeat every lower-level permutation |
| Live smoke | A narrow check of the actual deployed dependency or artifact | Masquerade as deterministic regression or write production data without permission |

### Choose the proof, per behavior

Decide when designing the test, one behavior at a time:

1. **Oracle:** what an observer of the requirement would see.
2. **Level:** the cheapest one that can observe that oracle.
3. **Risk:** a component or journey test names the boundary risk the cheaper level cannot see. No named risk: prove it lower. Each heavy journey names its own.

One feature usually splits. These are example classifications, not selector output:

| Behavior | Cheaper proof | Higher proof, and the risk only it sees |
| --- | --- | --- |
| An item dropped past an edge falls to the floor; reachable supports hold it | Component, deterministic input | Browser: real pointer drop and pickup, and the position after reload |
| The page declares its favicon | Contract on the markup | Affected browser surface: the actual icon requests and the tab |
| A timed expression changes state | Component with a controlled clock and storage | Journey: departure and reload across a real navigation |

- **Boundary fakes:** keep one reusable fake or builder per boundary (clock, storage, host, process), and search for it before writing another.
- **Fidelity:** add a contract check when the real side can change or fail in ways the fake would not show: shapes, errors, serialization, limits. Run the same assertions on the fake and the real local adapter, or validate both against one recorded schema. It never contacts a live provider.
- **Nothing is skipped:** a required real-browser interaction run, capture, visual review, QA, CI or release gate stays. Moving an existing proof down is a protected-test change with a named replacement.

Journey counts and subset receipts: [test-reporting.md](test-reporting.md).

Golden is an assertion technique, not a separate substitute for these levels. A deterministic rendering golden and a private real-data acceptance check have different inputs, cost and triggers even if the current runner calls both golden.

Atomic means one behavioral reason to fail, owned input and state, independent cleanup, and the same result alone, reordered or parallel. Multiple assertions about that one outcome are fine. Share immutable expensive setup, not mutable test state. Label deliberate cross-behavior journeys explicitly. Reuse builders and boundary adapters; do not hide an oracle inside a helper.

Audit the runner's markers against what fixtures actually do. Unmarked does not mean unit, and fast does not mean atomic. Record classification gaps without silently moving protected tests or changing their assertions.

### One selection marker per test

Each test states its level once, in the form the runner already selects on: a marker, a folder or a file pattern. Everything else is metadata that narrows or describes a run and never moves a test into a second level.

| Kind | Values | Rule |
|---|---|---|
| Selection: the level | unit, contract, integration, component, e2e, smoke (the table above; golden is a technique, not a level) | Exactly one per test |
| Metadata | feature or area, risk, requirement ID, `journey`, quarantine, `xdist_group` | Any number |

- **Keep implicit selection.** A folder or unmarked default that works today stays. Do not add a duplicate marker, and do not narrow a lane to `-m unit` while unmarked tests rely on it.
- **One level per scope.** A module or class marker plus a different level on one function puts that test in both `-m` lanes.

pytest, with `--strict-markers`:

```ini
[pytest]
markers =
    contract: boundary shapes and stub fidelity
    integration: real local adapters, owned temp resources
    journey: deliberate cross-behavior flow (metadata, not a level)
```

```sh
python -m pytest -m integration
python -m pytest -m "not contract and not integration"
```

The second command is the implicit unit lane: it keeps unmarked tests. List every level the repo marks in it.

The `pytest_limits` plugin reads a marker only when it is a key of `limits.layers`, even for a class name, and otherwise times the test as unit. It has no contract class, so map it:

```json
{"limits": {"layers": {"integration": "integration", "contract": "integration"}}}
```

`node --test` with layer folders needs no marker: the path is the selection (`node --test tests/unit/health.test.ts`).

### Share seeds, own what you change

| Resource | Rule |
|---|---|
| Seed, reference data, built artifact | Shared and read-only. A test that needs to change it takes a copy |
| Anything mutated: rows, files, accounts, queues, ports, browser state | Unique per worker or test. Owned (the test creates it) or leased (borrowed from a pool with an expiry) |
| Cleanup | Registered when the resource is acquired, runs on failure, and removes or releases only what that owner holds. Never a wipe by prefix, table or folder that others use |
| Actions | Realistic for a user or caller, and safe beside other workers. Global settings, the real clock and a fixed port go to an isolation lane |

Plan these per behavior with the `test-plan` skill (`~/.agents/skills/test-plan/SKILL.md`). UI tests compose objects as in [POM.md](POM.md).

Before adding a test, identify the defect it would catch that existing tests would not. At a higher level, name the wiring or presentation risk that lower-level tests cannot catch. Test count and coverage percentage do not justify duplication. Deduplication requires a coverage-preserving replacement and the normal approval for protected tests; never delete a failing test to get green.

## 3. Run tests when their evidence is needed

| Trigger | Run | Do not run automatically |
| --- | --- | --- |
| TDD edit | The new or failing test; then its affected cheap neighbors | Whole suite, mutation, repeated stability sweeps |
| Ready to land | Affected deterministic cheap tests and cheap integrity gates, once on the final tree | Mutation, all browser states, Blender/toolchains, real-data checks, ten-run repeats |
| After push / deploy | Reuse the land receipt for unchanged inputs; one deployment smoke only when there is a deployed boundary to check | A second identical regression run solely because a push happened |
| Milestone | Full deterministic regression once, required real-data acceptance, critical journeys and bounded mutation since the last successful milestone | Re-running the same expensive checks in the following land |
| Suspected flake / isolation change | Targeted repeats and order/parallel probes on the same inputs, with a diagnostic label | Retrying a failed gate until it becomes green |
| Explicit audit | A scoped performance, flake or effectiveness study that answers a stated question | A permanent new schedule without approval |

A milestone is before handing a version to a colleague, publishing a release, or when Owner requests one. High-risk changes to money, access, data loss or safety may require the relevant deeper lane before land; name the risk and scope, not the whole suite by habit. Explicit maintainer CI requirements are not waived by a local receipt.

The land owner runs the final gate. Workers run focused tests and return evidence, not a second land gate. A rebase or changed dependency invalidates only the receipts whose inputs changed. Unknown impact broadens the cheap set and requires an explicit deeper-lane decision; an empty selection is not a pass. For all repositories, `<FLOWSTATE_HOME>/shared/landing.md` governs the scope freeze, early preflight, five-minute checkpoint and explicit experiment safety/tuning contract. The shared bounded runner does not replace the final gate or approve new acceptance profiles.

## 4. Budget feedback and remove repeated work

The working targets are at most 10 seconds for affected cheap feedback and about 60 seconds of test-and-check wall time per land. These are targets, not claims about current repos. Queue wait and build/deploy time are reported separately. A small suite that already fits may run whole rather than maintain a fragile selector.

Measure collection, shared setup, execution, teardown and orchestration separately. Fix expensive setup and the wrong test level before adding workers. All heavy work shares the existing machine worker budget. Never bypass it to make an agent's run look faster.

Reuse a pass only when a receipt identifies the same tested tree and dirty inputs, selected test IDs, configuration, fixture/data fingerprints, environment, relevant dependencies and tool versions. Cache hits are not new executions or new flake samples. Missing fingerprints mean a miss. A push alone does not invalidate unchanged inputs; a rebase, generated-input change or dependency change can.

Mutation is milestone-only by default. Use a configurable count-bounded sample of changed production code, an affected-test map, a green unmutated baseline, and an explicit wall-time allowance. The shared tool currently defaults to 30 mutants per file, 60 total, floor 75%, target 90%, and a 600-second hang guard. A milestone-wide capped sample covers only part of a large diff: report sampled and eligible counts, seed and scope. That score is not whole-repo effectiveness. Existing tools do not necessarily enforce a hard process-family deadline; verify that adapter before claiming they do.

Never schedule a second mutation run during land after a milestone run. An exhausted budget, failed baseline, missing dependency or incomplete sample is incomplete evidence, not a pass. Keep the threshold; reduce waste or narrow a justified sample rather than hiding survivors or raising the time budget by default. No milestone tag is recorded until every required check completes. The first milestone requires an explicit base; later ones use the newest successful milestone ancestor of the tested commit.

## 5. Make frozen and golden approvals meaningful

A freeze hash detects an edit, not correctness. A golden records approved output, not an independent oracle. Approval alone never counts as proof that a test catches a defect.

For every changed protected expectation, present a small review packet:

- The changed requirement or rendering intent, and the independent source for the expected result.
- The exact behavioral expectation before and after; a semantic or visual diff scoped to the affected surface, not a wall of hashes or generated files.
- The test IDs affected, remaining coverage, and red-to-green or targeted fault evidence when the behavior changed.
- The specific decision Owner must make. Formatting-only churn is identified separately from an oracle change.

Prefer direct contract assertions for rules. Keep goldens small, per surface and deterministic; exclude incidental ordering, timestamps and machine paths by design, not by deleting real differences after a failure. Large recurring golden churn is a test-design finding. Split or replace it through a reviewed change, retaining coverage. Never regenerate all expected output just to clear a red run, blanket-approve frozen files, or count approval rate as quality. The one exception is the dated revamp window under Adoption boundary, where each branch names its scenario or reason and every finding still prints. The exception expired on 2026-11-30.

## 6. Track performance, reliability and effectiveness

Every actual run emits one reusable receipt, including failed and incomplete runs. Use the report contract in [test-reporting.md](test-reporting.md); reuse existing runner reports rather than building a second test runner. Reports distinguish executed, cached, deselected, skipped, quarantined, failed and not measured.

The recurring review asks: where is the time spent, which same-input tests disagree, which defects and mutants were caught, which escapes had a passing test, and which higher-level tests add no distinct protection? Observations become a small repair backlog with an owner and next review, not more mandatory reruns.

## 7. Tie every test to a requirement

Requirements are the user scenarios in a repo's `VISION.md` or `PRODUCT.md`. Agents draft the repo's "must never break" list from them and Owner approves it. A repo with no vision document needs Owner's input first.

- **Scenarios:** numbered plain-text lines with an ID such as `S3`, stating given, when, then. No Cucumber or other scenario runner. A test names the ID it protects.
- **Property-based tests:** a rule over a wide input range gets one Hypothesis or fast-check property in place of a table of picked cases. Keep the seed fixed and the example count bounded, so a run stays deterministic.
- **Retirement:** a test with no scenario and no mutant caught is a cut candidate. A test that alone catches a mutant stays until a replacement catches it.

## Adoption boundary

This strategy changes authoring order and execution cadence, not application requirements or test oracles. Keep TDD, frozen-test protection, shrink-only backlogs, honest assertions and failure visibility. Report unimplemented selectors, missing history and unmeasured effectiveness explicitly. Do not weaken gates or activate new recurring jobs as part of adopting this document.

Rewriting tests is out of scope for adoption itself. Owner opened the revamp separately on October 30, 2026: until November 30, 2026, a branch that rewrites or removes tests for it lands with a `Test-Revamp: <scenario or reason>` trailer. Freeze and diff-assertion findings still print on that branch, and check errors still stop it. The window closes by itself. Feature branches stay fully protected. The revamp expired on 2026-11-30 and the exception no longer applies.

Source decisions: Owner's requests on October 30, 2026; staff-demo handoff dated October 30, 2026; local source and runner configuration inspected on October 30, 2026. The reported staff-demo incident was 25 minutes of mutation plus another 25 at land; it is user-reported, not a benchmark reproduced here.
