# Test design standards

A good test is accurate, efficient and reusable. Accurate: it fails exactly when the behaviour is broken. Efficient: fast, cheap, at the right layer. Reusable: built from shared parts the next test can use too. Every test an agent writes meets sections 1 to 9. Examples name tools in parentheses only; the rules are stack-neutral.

Scaffolding the layers, the determinism mechanisms (with snippets), the copy map and the ratchets: `build-right` skill, `references/testing.md`. This file cites it and does not repeat it.

## 1. Oracle first

State what correct means before writing the test. One sentence: input, observable outcome.

- **Outcome is observable.** A returned value, persisted state, emitted event or message, rendered content, or an error code and message.
- **Can't state it: stop and ask.** The requirement is ambiguous, and a test written around the gap enshrines a guess.
- **Assert what the caller depends on.** Not private methods, internal call counts or CSS classes, unless that detail is the contract.
- **Expected values come from the requirement or are worked out by hand.** Never from calling the code under test, and never by copying its algorithm into the test.
- **Test through the public interface.** A refactor that keeps behaviour must keep the test green.

## 2. Case derivation techniques and depth by risk

For each acceptance criterion, apply every technique that fits and record which ones in the analysis. Then check the depth for the risk level.

| Technique | Use when | Produces |
|---|---|---|
| Equivalence partitioning | Inputs fall into ranges or categories | One case per valid and invalid class |
| Boundary value analysis | Numeric, length, size, date or count limits | min-1, min, max, max+1; empty, one, many |
| Decision table | Business rules combine several conditions | One case per rule column |
| State transition | Workflows, statuses, lifecycles | Every valid transition plus the key invalid ones |
| Pairwise / combinatorial | Many independent options or configs | A pairwise set, not the cartesian product |
| Negative / error guessing | Always at medium and high risk | Missing, null, malformed, unauthorized, duplicate, concurrent, timeout, dependency failure |
| Property-based | A clear invariant: round-trip, idempotence, ordering, conservation | Properties over generated inputs (Hypothesis, fast-check, jqwik) |

Minimum depth by risk:

| Risk | Minimum cases |
|---|---|
| Low | Happy path plus one negative case |
| Medium | Low, plus boundaries and the main error paths |
| High | Every applicable technique above, plus permission and dependency-failure cases |

Pick the risk from the blast radius of a wrong answer (money, data loss, access, safety), not from how hard the code was to write. When unsure between two levels, take the higher.

## 3. Accuracy and determinism

A test is accurate only if it can fail. Prove it, then keep it from failing for any other reason.

**Structure**

- **Arrange, Act, Assert**, visibly separated, one Act per test.
- **One behaviour per test.** Several assertions are fine when they describe that one behaviour. Group or soft-assert where the framework allows, so one failure shows every mismatch.
- **The name states behaviour and condition.** `rejects_order_when_quantity_exceeds_stock`, never `test1`.
- **No logic in a test.** No loop or conditional that decides what to assert. Parameterize instead.
- **Atomic.** Each test has one reason to fail, sets up its own state, and passes alone or in any order, so a red test names one broken behaviour. A change to one behaviour breaks only that behaviour's tests. (Owner, 2026-10-07)
- **Journeys are labelled.** A test that crosses several behaviours on purpose is tagged `journey`. Keep a handful per repo, for the critical path only; an untagged cross-flow test is a defect.

**Coupling: why a test changes when nothing it checks did** (audit 2026-10-07: worker-app 36 of 60 commits edited old tests)

- **Never restate a value the code defines in a copy, token or constants file.** Read the key, or assert what the value does ("the elite stat is highlighted"), never the text or hex itself. A rewording is a copy-file edit only. Example: `assert title == COPY["welcome.title"]`, not `assert title == "Welcome home"`, so an approved redesign that rewords the title touches no test. A test that must change with an approved look is listed on that look's item, and Owner's yes covers it (`Test-Reapproved: <test> per look #<id> (Owner, <date>)`; a repo with `freeze.approvals: true` still needs his typed token).
- **Never hand-copy a list from code** (an allowlist, a block list, a registry). Import it. A test that must be edited to add a name is a mirror, and a mirror is a scheduled failure.
- **No magic counts.** `assert len(x) == 228` changes every time the data does. Assert the property that makes 228 right: the floor, the ordering, the membership.
- **Snapshots stay small and per-screen.** One golden file holding every screen regenerates on every UI change and reviews as noise.

**Assertions**

- **Exact expected values.** A not-null or truthy check alone asserts nothing about behaviour.
- **Negative tests assert the error type and its code or message**, not only that something failed.
- **Assert the absence of side effects where it matters:** nothing persisted, no message sent, no state change.
- **The failure message says what went wrong** without the reader opening the code.

**Proving accuracy**

- **See it fail for the right reason.** Run it before the code exists, or break the behaviour (mutation or sensitivity check) and confirm the test catches it. A failure on an import error is the wrong reason.
- **Pass 10 consecutive runs, including in parallel.** One failure in ten is a flake, not an unlucky run: fix it before merge. What to do with a flake: the flaky table in section 9.

**Determinism**

- **Wait on conditions, never durations.** Framework auto-waiting, an awaited element state, a network response, an event, or polling with a deadline.
- **Control every source of nondeterminism:** inject the clock, seed random, pin timezone and locale, block the network, clear ambient env. Mechanisms and snippets: `build-right` `references/testing.md`, "Determinism".
- **Each test creates the data it needs.** Unique identifiers per run; no dependence on existing environment data or on another test.
- **A skip is about the machine, never the fixture.** A missing tool may skip. Missing data is an assert, or the test plants the data itself.

## 4. Layers and efficiency

Test each behaviour at the cheapest level that can observe its oracle. `../framework/strategy.md` section 2 owns the levels and the choice; this table adds assertions and budgets.

| Layer | Asserts | Budget | Must not |
|---|---|---|---|
| Unit | Business logic, calculation, validation, branching, through the public interface | Under 100 ms each; sub-second per file | Touch I/O, network, clock, filesystem or env; mock anything but a true boundary |
| Integration | Persistence, queries, serialization, messaging against the real store or queue | Seconds per file; the container starts once per suite | Share state between tests; depend on leftover rows (fresh schema or rollback per test) |
| API | Status, schema, body values and contract headers; auth, validation, not-found, conflict, idempotent retry | Under 1 s each | Re-prove unit-level arithmetic; skip the missing-auth and wrong-role cases |
| Contract | The agreement between two services, from the consumer's side; the provider verifies it in its own CI | Seconds in total | Need a shared environment; render anything or reach the network |
| Component / rendering | One surface's behaviour and presentation from controlled data | Seconds per file | Walk a whole app journey to prove a rule |
| UI / e2e | Critical journeys, each with a named cross-boundary risk, and what only a screen can show: layout, wiring, the visible outcome | A few seconds each; few in number | Prove a rule a lower layer can prove; set up state by clicking through other screens |

The "never touches" detail per layer, and the smoke layer that is allowed the real thing: `build-right` `references/testing.md`, "Four layers".

**Efficiency rules**

- **No duplicate coverage across layers.** If an API test proves the rule, the UI test proves only that the screen wires it up.
- **Logic with no layout is not a browser test.** Move data-to-data logic to the unit layer. A ratchet that counts pure-logic calls made through the browser, and only goes down, keeps it moved.
- **Expensive setup once per suite or worker:** authenticated state, seeded reference data, started containers, a shared browser. Per-test setup is only the data that test owns.
- **Safe in parallel and shardable.** No fixed ports, shared files or global singletons.
- **Parameterize near-identical tests.** One body, a table of inputs and expected outputs. Pairwise for configuration combinations.
- **Tag by layer, feature and risk** so a change selects its affected tests; run triggers are in `../framework/strategy.md` section 3. Every test file belongs to one area, and a new file with no area fails the build.
- **Budget:** targets are in `../framework/strategy.md` section 4; a required CI stage keeps its own. A test that pushes a stage over budget is justified or moved to a slower stage. Ratchet the budget: it only tightens.

## 5. Reuse: building blocks and locators

Search the repo's building blocks (the `## Testing` section names where) before writing anything. Reuse a helper, fixture, builder, page object or client whenever one fits. Propose a new block only when none does, and flag it for review.

| Block | Holds | Rule |
|---|---|---|
| Data builder / factory | Valid defaults for a domain object | A test overrides only the fields its behaviour needs, so intent shows: `anOrder().withQuantity(0).build()` |
| API client / setup helper | Creates state directly: a user, a case, a login | Shared by API, integration and UI tests alike |
| Page or screen object | Locators and user actions for one screen | Intent-level methods (`submitOrder()`), never raw clicks; no business-outcome assertions. Composition and examples: `../framework/POM.md` |
| Custom assertion | A check repeated across tests | A clear failure message; the one place a helper may assert |
| Fixture | Lifecycle: sessions, containers, clocks, cleanup | One concern each; teardown runs on failure too |

**Rules for shared code**

- **One responsibility per block**, named for what it does in domain terms.
- **No hidden assertions or test logic in helpers**, except a custom assertion built for it.
- **The test body stays readable over DRY.** A helper hides setup noise, never the input that matters or the expected outcome; the reader sees both in the test.
- **Locators use stable hooks:** test IDs first, then accessibility roles and labels. Never generated CSS classes or positional XPath.
- **Define each locator once**, in its page object.
- **Every context a test opens has an owner** that closes it when the test ends, pass or fail.
- **A new block ships with its own small test** and a catalog entry.

Rule of three applies to blocks: the third copy of a setup is the extraction, not the second.

**Keep test code simple.** KISS, YAGNI, DRY and SOLID apply to tests as they do to source (`build-right/references/principles.md`, its tie-breaks included). Budgets, from the 99th percentile of agent-config's tests on 2026-10-30:

| Limit | Budget | Instead |
|---|---|---|
| Lines in a test or helper | 15 | Split the behaviour, or move setup to a fixture |
| Asserts in a test | 6 | One behaviour per test |
| Patches in a test | 3 | Inject the boundary: clock, network, runner |
| Uses of a helper | at least 2 | Inline it |

The land gate's `shape` check enforces these on Python test functions a branch adds or changes. A real exception, such as a race that needs the whole sequence, ends its `def` line with `# shape: allow <reason>`. Hold other languages to the same numbers by review.

## 6. Anti-patterns

Reject all fourteen. `scripts/honest_tests.py` catches tautology, no assertions and fixed sleeps. The validator reads for the rest.

| Anti-pattern | Breaks | Fix |
|---|---|---|
| Tautology: expected value taken from the code under test | Accuracy | Derive it from the requirement or by hand |
| Asserts nothing, or only "no exception" | Accuracy | Assert the specific outcome |
| Over-mocking: only verifies that mocks were called | Accuracy | Mock true boundaries only; assert outcomes |
| Tests implementation details | Accuracy | Assert observable behaviour through the public interface |
| Mystery guest: depends on data not visible in the test | Accuracy | Create the data in the test with a builder |
| Fixed sleeps | Accuracy, efficiency | Wait on a condition |
| UI test for a rule a lower layer can prove | Efficiency | Move it down a layer |
| Setup by clicking through the UI | Efficiency | Set up through an API or fixture |
| Near-duplicate tests | Efficiency, reuse | Parameterize |
| Inline locators or ad hoc setup duplicated across tests | Reuse | Move into page objects, builders or helpers |
| Snapshot accepted without review, for logic | Accuracy | Assert specific values; snapshots only for rendering, read as a diff (section 9) |
| Literal copied from a copy, token or constants file | Maintainability | Read the key, or assert the effect |
| List hand-copied from code (a mirror) | Maintainability | Import the list |
| Magic count | Maintainability | Assert the property behind the number |

## 7. Self-review checklist

Run before submitting. The validator scores each test against the same list. Each item is one line.

**Accurate**

- [ ] The expected value comes from the requirement or a hand calculation, not from the code.
- [ ] Case techniques were applied at the depth the risk level requires, and are listed in the analysis.
- [ ] Arrange, Act, Assert; one behaviour; a descriptive name.
- [ ] Atomic: passes alone and in any order; a cross-flow test is tagged `journey`.
- [ ] No literal from a copy, token or constants file, no hand-copied list, no magic count.
- [ ] Negative tests assert the error type and message, not only a failure.
- [ ] Side effects that matter (nothing saved, nothing sent) are asserted.
- [ ] A failure message names the AC, the input that mattered, expected versus actual.
- [ ] The test was seen to fail for the right reason (broken behaviour or mutation).
- [ ] It passed 10 consecutive runs, in parallel too.
- [ ] No fixed sleep, real clock, unseeded random, network or ambient env outside smoke.
- [ ] No skip without a machine-level reason; no weakened or deleted assertion.

**Efficient**

- [ ] Lowest layer that can catch the defect; no duplicate coverage higher up.
- [ ] Setup goes through an API or fixture, never through the UI.
- [ ] Safe in parallel and sharded; creates and cleans its own data.
- [ ] Near-identical cases are parameterized.
- [ ] Tagged by layer, feature and risk; mapped to an area.
- [ ] Inside the stage time budget.

**Reusable**

- [ ] An existing builder, fixture, client or page object was used wherever one fits.
- [ ] No duplicated locator, setup or near-identical test.
- [ ] A new building block has one purpose, its own test and a catalog entry.
- [ ] The test body shows both the input that matters and the expected outcome.

**Additional (section 8)**

- [ ] A failure leaves diagnostic artifacts (logs, bodies, trace or screenshot).
- [ ] Every stub is checked against the real contract and includes failure responses.
- [ ] Access-controlled behaviour has an unauthorized and a wrong-role test.
- [ ] Data is synthetic and no secret sits in test code.
- [ ] A stated non-functional limit is asserted directly.
- [ ] A test made obsolete or redundant by this change is deleted in the same change.

**Before a merge request**

- [ ] Each new or changed test has one selection level, and the repo's command collects it (list the IDs).
- [ ] Shared seeds are read-only; mutable resources are owned or leased and cleaned up on failure (`../framework/strategy.md` section 2).
- [ ] Existing builders, helpers and page objects were reused; UI locators are stable and scoped (`../framework/POM.md`).
- [ ] The description says what ran, what was only selected, and the real-user risk left unproven.

## 8. Additional standards

These close the gaps that make a suite untrustworthy over time.

| Standard | Rule |
|---|---|
| Failure artifacts | On failure, capture what a person needs without rerunning: logs, request and response bodies, traces, screenshots or video for UI, correlation or request IDs. Output names the requirement and AC, the input that mattered, expected versus actual. |
| Honest stubs | Check every stub of an external service against that service's real contract or schema (a contract test, or recorded-schema validation), so stubs can't drift into fiction. Stubs include realistic failures: timeout, 5xx, malformed payload, rate limit. |
| Resilience | Where the AC involves retries, idempotency, concurrency or ordering, test it: a duplicate submission, two users editing one record, out-of-order events, a dependency failing mid-operation. |
| Security and permissions | Any endpoint or screen with access control gets at least one unauthorized and one wrong-role case. Where the AC takes user input: oversized input, special and Unicode characters, injection-shaped strings. |
| Data | Synthetic data only. Never copy production data or real personal information into tests, fixtures or logs. Secrets come from the CI secret store, never from test code or fixtures. |
| Non-functional | When an AC sets a limit (response time, payload size, accessibility level), assert it directly: a latency budget on an API test, an automated accessibility scan (axe) on a key screen. |
| Coverage | A gap finder, not a target. Read line and branch coverage on changed code to find untested branches, then add tests for behaviour that matters. Never add a test to move a number. Mutation score is the stronger signal. |
| Mutation | Start with TDD red/green evidence. At explicit milestones run bounded mutation or fault checks with a green baseline and independent oracle; report scope and sample counts. Mutation is not a routine land step. A survivor is a finding, not permission to lower the floor. See references/strategy.md and SKILL.md section 4. |
| Suite hygiene | When a requirement changes or goes, update or delete its tests in the same change. Delete tests redundant with a lower layer or covering behaviour that no longer exists. Test code is linted, formatted and reviewed like production code. |
| Ratchets | A budget a suite already breaks becomes a named backlog entry with its current size. It may only shrink, and a stale entry fails the build. Raising a number to turn a build green is the thing the ratchet exists to catch. See `build-right` `references/testing.md`, "Ratchets". |

## 9. Goldens, snapshots and flaky tests

**Goldens and snapshots**

- **The diff supports review; it is not the oracle.** A refactor claiming no output change has an empty semantic golden diff. A hash match or automatic approval does not demonstrate fault detection.
- **An intended golden change needs a review packet:** independent requirement/rendering intent, a small before/after semantic or visual diff, affected test IDs and remaining coverage. Regenerate only after that change is understood; never use regeneration as the fix for a red run.
- **Never hand-edit a golden.** Regenerate it, then read the diff.
- **Goldens are protected paths.** An implementing agent does not edit them; a test author does, in the test's own commit.
- **Only deterministic input.** A golden built from live data, the real clock or unseeded random is a flake with a delay.
- **Use them for rendering, not logic.** A rule is asserted with specific values (anti-pattern 11).
- **Regenerate in one process.** Parallel workers that each rewrite the one golden file clobber each other; run the update flag serially.

**Flaky tests**

| Step | Action |
|---|---|
| 1. Detect | A run that fails then passes on rerun with no code change, or a failure in the 10-run gate. Track the rate per test and in aggregate from the run history |
| 2. Quarantine | Exclude it from the gating run with the framework's marker. It still runs elsewhere so the data keeps coming |
| 3. Ticket | Open one ticket per test, naming the suspected cause (timing, shared state, order, environment, data) |
| 4. Escalate | A test quarantined past the agreed number of days goes to a human with its history. Fix it or delete it; no test stays quarantined for good |

**Do not:** retry until green, widen a timeout, add a sleep, or mark the test "known flaky" and leave it in the gate. A retry hides the defect, which is either a real race in the product or a missing wait in the test. Classify before acting: product bug (file a defect, leave the test), test bug (fix the test through the normal gates), environment (report to the owner), flaky (steps above).
