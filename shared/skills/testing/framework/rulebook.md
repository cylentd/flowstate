# Agentic Testing Framework Spec — Rulebook

The canonical statement of every rule a test or a decision is graded against: the test-design rules (Layer 3), the test-authoring rules and their checks (Layer 4), the decision rules (Gov.7), and the Self-review checklist that cites them. It holds no build steps. When each part is built is in build.md, and where each rule is placed is in foundation.md (How agents consume this spec, and the Layer 3 and 4 steps).

## Layer 3 — Test design

How a test looks and fits together: what it verifies, which cases it covers, and at which test level it runs. Good tests are accurate, efficient, and reusable; this layer covers the design side of each, and Layer 4 covers the code.

### 3.1 The test owns its subject

A test is a legible claim, to agents and humans alike, that one behavior is guaranteed. It must own its subject (the behavior under test and the exact expected outcome) in two ways:

- [3.1.1] **Controlled:** the test fixes its inputs and declares the expected outcome in advance. Nothing in the execution path (a loop, a wait, a helper, the system's own output) gets to decide what correct is.
- [3.1.2] **Visible:** the subject appears in the test body, and its expected outcome appears in one of these forms, declared in the test file itself:
  - a named local in the test body (the default);
  - in a parameterized test, a named column of its case table;
  - when several tests in the file prove against the same expected value (same meaning and source), one named constant with a literal value;
  - for a UI verification step that takes no parameter and checks one value-free element state its name states (enabled, disabled, visible, hidden, checked, unchecked), that state;
  - for a property-based test (3.2), the invariant the body states.

  A value embedded in any other step name doesn't count. A reader sees what is proven and against which value without opening helpers or another file.

Check it by reading only the test body and the expected-value forms 3.1.2 allows in its file: can I see the behavior and the exact value it's proven against, and does anything outside the test decide what correct means? A no to the first or a yes to the second means the test is not a proof. Every rule in this layer is a consequence of this one; when no specific rule covers a case, come back here.

- [3.1.3] Before writing a test, state what correct means as a specific, observable outcome: a returned value, persisted state, an emitted event or message, rendered content, or an error code and message. If you can't state it precisely, the requirement is ambiguous: escalate it (Gov.7).
- [3.1.4] Verify outcomes the user or caller depends on, not implementation details (private methods, internal call counts, CSS classes), unless that detail is the contract.
- [3.1.5] When a requirement changes behavior relative to a baseline (another mode, variant, configuration, earlier version, or a state the requirement contrasts with), each test proves the change: it fails on the baseline, shown by a baseline run (5.2.4) or, in a mutation-tested suite, judged by the validator (5.2.3). Arrange reaches the state where the two differ, on the baseline too: the criterion's given holds in both runs apart from the factor that defines the baseline, so a failure on the baseline comes from the change alone. A test that passes on both proves the baseline's behavior, which the baseline's own tests own (3.9.1). The test's metadata names its baseline (5.1.4); where the change departs from several, it names one where that test's outcome differs, such as the state where an action the new mode still allows was not allowed. A baseline on which the given can't hold, as the analysis shows from the baseline's definition (5.1.2), doesn't differ for this test: name another. If none differs, the test is not a test of a change: it names no baseline and gets no baseline run, 3.9.4 decides whether it is needed when the requirement declares the behavior unchanged, and otherwise it is designed like any other criterion.

### 3.2 Derive cases systematically

For each acceptance criterion, pick the techniques that fit, apply them at the depth its risk level requires (below), and record which ones you used in the analysis file.

| Technique | Use when | Produce |
| --- | --- | --- |
| Equivalence partitioning | Inputs fall into ranges or categories | One case per valid and invalid class |
| Boundary value analysis | Numeric, length, size, date, or count limits | min−1, min, max, max+1; empty, one, many |
| Decision table | Business rules combine several conditions | One case per rule column |
| State transition | Workflows, statuses, lifecycles | Every valid transition plus key invalid ones |
| Pairwise / combinatorial | Many independent options or configs | A pairwise set, not the full cartesian product |
| Negative / error guessing | Always, at the depth below | Missing, null, malformed, unauthorized, duplicate, concurrent, timeout, dependency failure |
| Property-based | Clear invariants (round-trip, idempotence, ordering) | Properties over generated inputs, with the seed fixed in the test; the invariant is the declared expected outcome (3.1.2), and any input that ever fails becomes its own example test |

**Minimum depth by risk level (from Layer 0).** This table sets minimum depth, and the 3.5 cases add to it.

| Risk | Techniques | Negative cases |
| --- | --- | --- |
| Low | Equivalence partitioning on the happy path | One |
| Medium | Low, plus boundary values and the main decision-table and state-transition cases | The main error paths |
| High | Every technique in the table above that fits | The full set, including dependency failure |

The 3.5 cases (resilience, permissions, input handling, stated limits) apply at every risk level whenever their condition holds.

- [3.2.1] **Entry points.** A criterion that prevents or restricts an action covers every entry point the product offers for that action: each control, menu item, gesture (such as dragging a handle), keyboard shortcut, and deep link that performs it, including ones the requirement doesn't name; an API endpoint that performs it is covered at the API level (3.3). The analysis lists them, found by inspecting the product and its existing tests. An entry point is in scope when using it performs the restricted action. Inspection decides which entry points exist, never their expected outcome (3.10.1): that is the criterion's (the action doesn't take effect). A form no source gives for an entry point (disabled, hidden, or rejected with a message) is an ask (3.1.3), one per question shared by several entry points, and those cases are deferred until it is answered (5.1.5). The ask lists the evidence for a form, from which the grill session builds a proposed answer (Gov.7).
- [3.2.2] **Uniform factors.** A factor the requirement applies the same way to every value (each role, tenant type, or browser it lists) is covered each-choice: every value appears in at least one test, spread across the cases of the other conditions, not crossed with them. A decision table crosses only the conditions a source says change the outcome; a factor is crossed in full when a source or a recorded defect ties an outcome to one of its values. 3.2.1 and 3.2.2 apply at every risk level, and a uniform factor gets each-choice, not a pairwise set, even at High.

### 3.3 Choose the lowest test level that can catch the defect

| Level | Use for |
| --- | --- |
| Unit | Business logic, calculations, validation, branching |
| Integration | Persistence, queries, serialization, messaging |
| API | Endpoint behavior, authentication and authorization, validation, error handling |
| Contract | Agreements between services, verified by each side in its own CI |
| End-to-end | Critical user journeys through the whole system, and what only the UI can show |

- [3.3.1] Don't duplicate coverage across test levels. If an API test proves a business rule, the UI test only proves the screen wires it up.
- [3.3.2] Check `test-inventory.md` first and extend existing coverage instead of repeating it.

### 3.4 One behavior per test

- [3.4.1] Each test verifies one behavior, proven with a single verification (3.8).
- [3.4.2] The test name states the behavior and the condition, e.g. `rejects_order_when_quantity_exceeds_stock`.
- [3.4.3] Negative tests specify the expected error type with its code and message as the spec defines them, not just that something failed.
- [3.4.4] Where the requirement rules out side effects (nothing persisted, no message sent, no state change), prove their absence in a separate data-integrity or workflow test (3.7), not with a read-back added to the negative test.

### 3.5 Cover what real users and attackers do

- [3.5.1] **Resilience:** where the requirement involves retries, idempotency, concurrency, or ordering, test them explicitly: duplicate submissions, two users editing the same record, out-of-order events, a dependency failing mid-operation.
- [3.5.2] **Permissions:** any feature with access control gets at least one unauthorized and one wrong-role case.
- [3.5.3] **Input handling:** where users supply input, cover oversized input, special and Unicode characters, and injection-shaped strings.
- [3.5.4] **Non-functional limits:** if a requirement states a limit (response time, payload size, accessibility level), assert it directly. A response-time test is tagged for the response-time lane (L2.14), which runs it alone on a pinned environment.

### 3.6 Coverage as a gap finder, not a target

Use requirement coverage and code coverage on changed code to find untested behavior. Never add tests just to raise a number; mutation and sensitivity results (5.2) are the stronger signal.

### 3.7 Choose the test type by what it proves

| Type | Proves | Owns |
| --- | --- | --- |
| Response contract | One call's full response equals its promised object | Exact fields, types, and values of a single call |
| Data integrity | Created data reads back unchanged, or data a rejected request must not create is absent | Persistence, when a response-contract test doesn't already round-trip |
| Validation | A rejected request returns the exact code and message | Error codes and messages for invalid input other than limits (missing, malformed, wrong type) |
| Boundary | Values at and over the spec's limits are accepted or rejected | Every stated limit's edges (minimum, maximum, empty, size), with a rejection's exact code and message |
| Workflow | An action's effect, read back through a different call in the same service | Multi-step effects within one service |
| Cross-service | One service's output is valid in another | Cross-service edges |
| Idempotency | Repeating an operation leaves the same state | State after repeats, never the second response |
| Response time | A successful call finishes under a ceiling | Latency of success only |
| UI component | One behavior of one component | A single component |
| UI end-to-end | One complete user journey ending in one outcome | The journey; data facts belong to lower types |

- [3.7.1] A test asserting something another type owns is out of its lane; move it to the owning type. Types are not the test levels in 3.3 (a response-contract test usually runs at the API level; a UI component test runs at the unit level when the component renders in isolation, and at the end-to-end level when the suite drives it inside a deployed application, where 5.2.4 sets its proof); record both in the analysis.
- [3.7.2] For each acceptance criterion, record a verdict per type: **WRITE**, **SKIP** (this type owns nothing here), or **DEFER** (needed but blocked, with the precondition it waits on and a tracking key). A DEFER is never folded into a SKIP, and it stands only once its decision is recorded in the test request (5.1.5).

### 3.8 One verification per test

Every test ends in exactly one verification. For every non-UI test, that is one assertion: when the outcome has several facts, collapse them into a single comparison instead of adding assertions:

| Outcome shape | Single-assertion form |
| --- | --- |
| A whole record or response | Object equality, with type matchers (any integer, any non-empty string) for server-generated fields |
| A few separate values | Tuple equality: `(a, b) == (x, y)` |
| A collection or membership | List or set equality |
| A before-and-after transition | A tuple of booleans: `(in_before, in_after) == (True, False)` |
| A single scalar, such as latency | One comparison |

- [3.8.1] Intermediate echoes, per-step statuses, and preconditions are setup: neither asserted nor guarded. A setup step that fails fails loudly in its building block (4.1). A state the criterion's given names and the outcome depends on, reached through an output the test doesn't set (a fixture's, stub's, or dependency's result), is an input that matters (4.7.3): the test names that state, as a builder override or named local (4.4.1), and the building block that reaches it checks it (4.7.7).
- [3.8.2] Use type matchers only for genuinely server-generated values, never for values the test supplied.
- [3.8.3] **UI tests (the UI component and UI end-to-end types, 3.7): one verification step about one outcome.** The outcome is the one result 3.1.3 states for the behavior under test, recorded as its oracle in the analysis (5.1.2); every assertion in the step observes that result. UI frameworks assert one element at a time with auto-retrying assertions, so the verification step may hold several assertions, on one element or several, when together they prove that one result: a row's name, status, and owner after a save; one value shown in both a slider and a number field after a change. A verification step holds assertions, never other verification steps. A second verification step, or an assertion about a different result, breaks the single verification (MULTI-ASSERT-PER-TEST). Where a requirement states two results, they are two tests.
- [3.8.4] **UI waits.** Between actions, synchronize with wait steps, never with intermediate checks. A wait step calls a named wait building block on a page or screen object, named waitFor plus the readiness it waits on (e.g. waitForOrderSaved), never a bare assertion, so the lint and the validator can tell it from the verification step. In a UI end-to-end test the waits live inside the flows, each of which ends in one (3.12.3), so the test body calls only flows between arrange and the verification.

### 3.9 No duplicate tests

- [3.9.1] Before writing, search every test suite on three axes: **intent** (the behavior proven), **requirement and AC IDs**, and **wording** (title or step text). A match on intent is existing coverage: don't re-author it, and never reuse its test-case ID. Intent includes scope: a test of one variant (one feature option, configuration, or tenant type, arranged with setup specific to it) doesn't match a criterion stated for every case, even where the variant can't change the outcome. Coverage carries from the general case, a test arranged without variant-specific setup, to a variant (3.9.4), never back. To extend existing coverage means adding a new test (or a parameterized case) beside it for what it doesn't prove, never adding steps or assertions to the existing test. Two exceptions: a legacy test that matches doesn't block a new test, and L2.8 decides whether it is replaced; a manual test case that matches never counts as coverage (3.9.5). A match on IDs or wording alone is a lead, not a verdict: several tests share one criterion's IDs (5.1), so read the match and decide on intent.
- [3.9.2] A match across suites (e.g. a UI test and an API test) triggers a level decision, not an automatic drop: the lowest level that can prove the fact owns it, and the higher-level test is reduced to its own concern. When the lower-level test can't be written yet (its contract has no source, or the repository has no suite at that level), the higher-level test proves the fact meanwhile, the lower-level test is a DEFER with its tracking key, decided as 5.1.5 sets, and moving the fact down later is a level reduction (5.2.2).
- [3.9.3] Removing a test is a coverage change: cite a surviving test that proves the same subject on intent and carries the same requirement and AC IDs (source_id and AC ID for a child-item criterion, 5.1.1; for a legacy test with no AC IDs, the IDs of the request its replacement covers, L2.8) before removing it, unless the requirement or criterion was retired (then cite its retirement in the requirement source, U3), or the test is removed by a Gov.5 revert of the pull request that added it (then cite the revert).
- [3.9.4] A criterion that restates behavior its requirement declares unchanged from another requirement is covered on intent by that requirement's tests outside the legacy list (L2.8), cited in the ledger; if it has none, the criterion is designed here like any other. Add a test in the new variant only where the variant could change the outcome (3.1.5), and record why in the analysis. A test in an unmerged pull request is not existing coverage: a criterion that waits on it is a DEFER with that pull request as its tracking key.
- [3.9.5] Manual test cases in the test-management tool (U9) are part of the 3.9.1 search and never count as coverage in the ledger (5.1.5). When automated tests cover a manual case on intent, the analysis and the pull request list it as superseded, and the generator retires it after merge (5.1.6).

### 3.10 Pin to the specification

- [3.10.1] Expected values come from a source allowed to set them (Gov.7: a requirement, a specification, or a confirmed knowledge/ entry), or are worked out by hand from one, and the test's metadata cites that source and its version (for an entry a human confirmed, the entry and its confirmation date); never from the code (by calling it or copying its logic), existing tests, or legacy patterns.
- [3.10.2] Expected status codes and errors are traced from the specification, never from the code, and never echoed from the request or guessed from the input.
- [3.10.3] Never assert against a response the test itself stubbed.
- [3.10.4] If the application behaves differently from the spec, that's a bug. The test keeps the spec value and fails red, with the defect link and the spec-versus-actual description in its metadata. It is never weakened to pass. It becomes a known-defect test (5.2.5).
  - When a new test is red against the spec, triage, not the generator, classifies the failure and files any product_bug (5.4.3). A disputed expected value becomes an ask, and the pull request waits on it. A filed defect's link exists before the pull request merges.
- [3.10.5] Check knowledge/known-behavior.md before treating a mismatch as a defect: an intended quirk listed there is expected behavior, and the test expects it.

### 3.11 Design anti-patterns to reject

| Anti-pattern | Fix |
| --- | --- |
| Tautology: expected value comes from the code under test | Derive it from the requirement (3.1) |
| Asserts the current buggy behavior | Pin to the spec and fail red (3.10) |
| Verifies nothing, or only that no error was thrown | Assert the specific outcome (3.1.3, 4.5.1) |
| Stacked assertions, or a second verification step | One comparison, or one UI verification step (3.8) |
| Tests implementation details | Verify observable behavior through public interfaces (3.1.4) |
| Eager test: several behaviors in one | Split into one test per behavior (3.4.1) |
| Out-of-lane test type | Move it to the owning type (3.7) |
| Below the 3.2 depth for its risk level (e.g. happy path only) | Apply 3.2 at the required depth |
| UI test for a fact a lower level can prove | Move it down a level (3.3) |
| Duplicate on intent | Add a sibling test for what it doesn't prove, or reference it (3.9.1) |
| Passes on the baseline it claims to change | Arrange the state where the two differ (3.1.5) |
| Given state left to an unchecked fixture or dependency output | Name the state; its building block fails loudly when the output differs (3.8.1, 4.7.7) |
| Restriction tested only at the controls the requirement names | Cover every entry point that performs the action (3.2.1) |
| Journey that checks between steps or clicks through its own setup | Set up via API, act through flows that end in waits, verify once at the end (3.12) |

### 3.12 User journeys

A UI end-to-end test (3.7) proves one critical user journey from the Layer 0 priorities. Its action under test is the journey itself, a sequence of flow calls; every other rule in this layer still applies.

- [3.12.1] Arrange through builders and API clients at the journey's real starting point: seeded data, an authenticated session reused per worker (4.8), and a direct link to the first screen the journey owns. Never click through steps the journey doesn't prove.
- [3.12.2] Act only through flows: each journey step is one call to a flow in `support/flows/`, with no verification between calls. The lint treats every statement from the first flow call to the final verification as the act, so all arrange, including the page-object call that opens the first screen, comes before the first flow call.
- [3.12.3] A flow composes page or screen objects into one domain-level step and ends in a named wait on an independent readiness signal (3.8, 4.6). It contains no assertions and no branching: a variant path gets its own flow (`payWithSavedCard` and `payWithNewCard`, never `payWithCard(saved)`).
- [3.12.4] Each flow reports itself as a named step in the framework's trace, and failure artifacts are stored per step (Layer 2), so triage sees where a journey broke without intermediate checks.
- [3.12.5] End in one verification step on the journey's outcome (3.8). Data facts the journey passes through (totals, persistence, permissions) belong to lower test types (3.7, 3.9).
- [3.12.6] A non-UI end-to-end test (an API-only service or a data pipeline) proves a journey through the system's public interfaces as a workflow or cross-service test (3.7), with API clients in place of flows; no other 3.12 rule applies to it (4.3.4 sets its action).

```typescript
test('returning_customer_reorders_last_order_and_sees_confirmation', {
  annotation: [
    { type: 'requirement', description: 'STORY-XXXX/AC-2' },
    { type: 'test-case', description: 'TC-XXXX' },
    { type: 'expected-source', description: 'STORY-XXXX v3' },
  ],
}, async ({ api, flows, pages }) => {
  const customer = await api.seedCustomer(aCustomer().withPastOrder(anOrder().build()).build());
  const expectedStatus = 'Confirmed';
  await pages.orderHistory.openAs(customer);
  await pages.orderHistory.waitForOrdersLoaded();

  await flows.orderHistory.reorderLatest();
  await flows.checkout.reviewCart();
  await flows.checkout.payWithSavedCard();

  await expect(pages.confirmation.status()).toHaveText(expectedStatus);
});
```

The annotations carry the test's traceability IDs and its expected values' source and version (3.10.1, 5.1.4); the XXXX values stand for real IDs. Whether the reorder carries the same items is a data fact the journey passes through, so a lower-level workflow test proves it (3.12.5).

## Layer 4 — Test authoring

How the test code itself is written. A well-designed test can still be brittle, slow, or impossible to maintain if the code is careless. Every rule here gets an automated check wherever one is possible (4.11).

### 4.1 Ground 0: test code is not application code

A test exists to prove a behavior, not to run in production. Four reflexes carried over from application code are wrong here, and when any rule below seems to conflict with an application-code instinct, Ground 0 wins.

- [4.1.1] **Runtime is the truth, not the compiler.** A test that compiles proves nothing; its worth is the assertion it makes at runtime.
- [4.1.2] **No defensive code on the proving path.** The test owns its inputs, so the test body, the action under test, and its verification have nothing to defend against: no null guards, fallbacks, or try/catch. A test fails loud. Infrastructure (framework glue, the HTTP boundary, cleanup helpers) may defend itself with guards and logged best-effort retries. Defend the infrastructure, never the assertion.
- [4.1.3] **Legibility is the product.** A test's readers are mostly agents (the validator, triage, the next generator), plus humans at the moments that matter: approving a pull request, triaging a failure, an audit. Any reader must see the subject without opening helpers (3.1). Cosmetic style is left to the formatter; semantic clarity (explicit names, visible expected values, no hidden indirection, one consistent pattern) is not negotiable.
- [4.1.4] **A straight line.** Arrange, Act, Assert, with no loops, conditionals, ternaries, or switches in a test body. A branch is a path the author didn't fix.

### 4.2 No comments

Test code carries no comments: no inline comments, block comments, doc comments, or commented-out code. This applies to tests and building blocks alike.

- [4.2.1] **Why:** comments are written for humans, and agents read code. An agent tends to trust a comment over the code beside it, and a comment gives an agent a place to excuse a weak test ("matches current behavior", "flaky, ignore") or to claim intent the code doesn't deliver. Code can't misstate what it does.
- [4.2.2] **Where the context goes instead:** intent goes in the test and step names; the requirement goes in traceability metadata; a known defect or spec-versus-actual mismatch goes in the test's defect link and description metadata; the meaning of a value goes in a named constant; a workaround goes in a named building block with its own test.
- [4.2.3] **The only exception:** in framework infrastructure, never on the proving path, a single line naming an external constraint with a link (e.g. the third-party bug a workaround exists for), when no metadata mechanism can carry it.
- [4.2.4] **Enforced** by a lint rule (4.11); the validator reports any comment in test code as `COMMENT-IN-TEST`.
- [4.2.5] **Commented-out code gate (`COMMENTED_CODE`), the `# return <name>` trade-off:** the gate flags a Python comment only when it parses as one statement. A comment that is `return` plus a bare name, constant or attribute (`# return value`, `# return self.total`) counts as prose, because it reads as a noun phrase; the cost is that real disabled code of that exact shape passes unflagged. `# return foo(bar)` or `# return a + b` parses as a call or expression, so the gate treats it as code. Write prose so it cannot parse as one statement; do not rely on the gate to tell a note from disabled code.

### 4.3 Atomic

- [4.3.1] Each test is self-contained: it creates the state it needs, and the cleanup fixture removes it afterwards (no teardown code in the test).
- [4.3.2] It runs alone, in any order, and in parallel, with the same result every time. A test that can't run in parallel with the suite belongs in an isolation lane (L2.14).
- [4.3.3] No shared mutable state between tests, and no test depends on another test's output. A test in the shared-configuration lane is the one exception to the first clause, under that lane's conditions (L2.14).
- [4.3.4] One action under test per test, visibly separated from setup and the assertion. In a test of the UI end-to-end type (3.7), or a non-UI end-to-end test, the action is the journey: its sequence of one or more flow calls, or API client calls in a non-UI one, with no verification between them (3.12). A UI component test of the state a screen shows on arrival has no separate action: arrange ends by reaching the screen, and the verification follows.
- [4.3.5] New behavior starts with TDD: record failure at the intended verification before implementation and success afterwards (strategy.md). Do not repeat every new test a fixed number of times on every pull request. Use ordinary comparable run history for reliability, and scoped repeat/order/parallel probes only for suspected instability, changed isolation, or an explicit risk-based qualification requirement. A diagnostic rerun never overwrites the initial failure or turns a failed gate green. If a qualification requires a statistical flake bound, humans set its rate and confidence, the report states its sample and assumptions, and the repeats run once in that qualification lane, not again at land. Results must identify the tested product and test inputs and required environments (test-reporting.md).

### 4.4 No hardcoding

- [4.4.1] **No magic values.** Inputs come from builders with valid defaults; a test overrides only the fields its behavior depends on, so the intent is visible: `anOrder().withQuantity(0).build()`.
- [4.4.2] **Named expectations.** Expected values are named for what they mean (`maxItemsPerOrder`), with their source per 3.10.1, in a form 3.1.2 allows.
- [4.4.3] **No environment values in tests:** no hardcoded URLs, hosts, ports, credentials, environment names, record IDs, file paths, or environment-relative dates (a fixed input date is fine with an injected clock, 4.6). They come from config, fixtures, or generated unique data. The rule covers building blocks too: a value that can differ between environments, such as the name or version under which an environment registers a dependency or stub, comes from per-environment config or is read from the environment at run time.
- [4.4.4] **Defined once.** Each locator, endpoint path, and selector is defined in exactly one building block.
- [4.4.5] **Stable UI locators:** dedicated test IDs first, then accessibility roles and labels. Never auto-generated CSS or XPath.
- [4.4.6] **Constants live with their owner.** Constants other than expected values live with what owns them (a route with its client, a default with its builder, a value set in an enum), never in a shared grab-bag constants file.

### 4.5 Precise assertions

- [4.5.1] Assert exact expected values. A non-null or truthy check alone does not verify behavior.
- [4.5.2] For UI state, use the framework's auto-retrying (web-first) assertions where available, not a one-time read followed by a plain assertion.
- [4.5.3] When several values matter, compare them in one structure, not with soft or grouped assertions; the one exception is a UI test's single verification step about one outcome (3.8).
- [4.5.4] Every failure message names what was expected, what happened, and the input that mattered.

### 4.6 Deterministic

- [4.6.1] Never use fixed sleeps. Wait on conditions (an element state, a response, an event), with explicit timeouts. A wait gate polls an independent readiness signal, never the same condition the assertion checks.
- [4.6.2] Control every source of nondeterminism: inject clocks, seed randomness, pin timezone and locale, and stub third-party services.

### 4.7 Maintainable

- [4.7.1] Short, legible tests: the body holds its arrange, action, and verification as a straight line (4.1.4), with no nesting, and setup the behavior doesn't depend on sits behind builders and helpers (4.4.1, 4.7.3). The lint's length limit lives in the gate-thresholds file. Once tests that meet these rules exist (approved tests off the legacy list, L2.8, A5, or in a new repository its non-provisional exemplars), humans set it from their lengths; until then the default is 30 lines. A test over the limit fails CI.
- [4.7.2] Use parameterized tests instead of loops (4.1) or copies that differ only in inputs; each case is its own test, with its own test-case ID (5.1).
- [4.7.3] No duplication: repeated setup or steps move into building blocks. But keep tests legible over DRY: helpers hide setup noise, never the input that matters or the expected outcome.
- [4.7.4] No comments (4.2), dead helpers, or clever tricks. Explicit beats compact.
- [4.7.5] Building blocks have one responsibility, are named in domain terms, contain no hidden assertions (except purpose-built custom assertions, and the setup error a block raises when the given-state it reaches differs, 4.7.7), and come with their own small tests and a catalog entry.
- [4.7.6] Code is linted and formatted to the project's standards.
- [4.7.7] A building block that reaches a given-state a test names (3.8.1) fails loudly when the output differs, on every run, the baseline run included. On a baseline run (3.1.5) it checks the given apart from the factor that defines the baseline, and checks that factor at the baseline's value. That failure is a setup error the block raises, not an assertion.

### 4.8 Performant

- [4.8.1] Do expensive setup once per suite or worker (authenticated sessions, reference data, started containers), and limit per-test setup to the data that test owns.
- [4.8.2] Set up state through APIs or fixtures, never by navigating the UI. A journey's own steps are its action, not setup (3.12).
- [4.8.3] Batch setup calls; no tight polling loops; release connections, browsers, and files after use.
- [4.8.4] Respect runtime budgets by test level and type, set in the gate-thresholds file from the measured runtimes of each level's tests, so that the affected-subset run at those budgets fits the pull-request budget (4.8.5). A new repository starts from these defaults until it has measurements: unit 100 ms, UI component tests 2 s, end-to-end 30 s, every other level 2 s. A suite against a deployed application has no default. The timed span is the whole test, its own setup included, excluding setup shared per worker or suite (4.8.1). A test over budget fails CI.
- [4.8.5] Use strategy.md for the trigger and budget of each lane. A pull request runs affected cheap deterministic tests and integrity checks once on the final inputs; it does not automatically run mutation, full regression, broad end-to-end checks or stability sweeps. Milestones run the required full regression and bounded effectiveness checks. High-risk or mandatory upstream checks remain explicit exceptions. Select by test level, feature and risk; unknown impact broadens the cheap set and prompts a deeper-lane decision. Reuse only input-identical receipts with complete fingerprints. Every lane reports selection, exclusions, queue/setup/execution time, budget and completeness (test-reporting.md). An exceeded or aborted required check is incomplete evidence, never a pass or a reason to loosen an assertion.

### 4.9 Error handling

- [4.9.1] No swallowed exceptions or empty catch blocks, and no try/catch used to force a pass.
- [4.9.2] Retries only through a framework-level, reported mechanism, never inside a test body to hide flakiness.

### 4.10 Data and secrets

- [4.10.1] Synthetic data only. Never copy production data or real personal information into tests, fixtures, or logs.
- [4.10.2] Secrets come from the CI secret store, never from test code or fixtures.
- [4.10.3] Builder defaults and overrides follow knowledge/test-data-profiles.md.

### 4.11 Enforcement

| Rule | Automated check |
| --- | --- |
| No comments in test code (4.2) | Lint rule (comment detector) |
| No fixed sleeps (4.6.1) | Lint rule |
| No literal URLs, hosts, or credentials (4.4.3, 4.10.2) | Lint rule plus secret scanner |
| No raw locators or endpoints outside building blocks (4.4.4) | Lint or architecture rule |
| No defensive code or exception handling on the proving path (4.1.2, 4.9.1) | Lint rule |
| No branching in test bodies (4.1.4) | Lint rule |
| Test length and nesting limits (4.7.1) | Complexity rule |
| No duplicated code (4.7.2, 4.7.3) | Duplicate-code detector on building blocks, setup, and test bodies; tests that differ only in inputs become one parameterized test (4.7) |
| No skipped or disabled tests, ever (5.2.5; existing legacy skips are burned down under L2.8) | CI script |
| Runtime within budget (4.8.4) | Per-test timing report in CI |
| UI end-to-end tests call only flows between arrange and the final verification (3.12.2) | Lint or architecture rule |
| No assertions or branching in flows (3.12.3) | Lint rule |
| UI tests synchronize only through named waitFor building blocks and end in one verification step (3.8.3, 3.8.4) | Lint rule |

## Decision rules (Gov.7)

These rules are part of Gov.7 (memory-governance.md), which builds the arbiter, shadow mode, grill sessions, and the decision log that apply them.

- **Sources, in authority order:** (1) requirements and acceptance criteria (U3); (2) specifications: interface control documents and API contracts, design documents, product documentation, and UI designs such as Figma files; (3) confirmed knowledge, meaning `knowledge/` entries linked to a level 1 or 2 source registered in knowledge/sources.md, or confirmed by a named human with a date (L1.2); a link to product code, to the defect tracker (registered as evidence only, L1.4), or to a level 4 source never confirms an entry; (4) `vision.md` and `strategy.md`, each registered in knowledge/sources.md (L1.4). A higher level outranks a lower one: it can ground a decision a lower level is silent on, but a lower source that contradicts a higher one makes the question open (below), because the contradiction usually means one of them is stale.
- **What each level may decide:** expected values come only from levels 1 to 3. The vision and strategy decide what to test and how hard (risk, priority, scope, critical journeys), never what the correct output is.
- **Three kinds of decision.** *Mechanical:* it changes nothing a test asserts and nothing in scope (a name, a file's place, reusing an existing building block, ordering); the deciding agent makes it and logs it. If it's unclear whether a decision is mechanical, it isn't. *Grounded:* every fact it needs traces to a source at a level allowed to decide it, and no other registered source contradicts it; the arbiter decides it. *Open:* sources disagree, a lower source contradicts a higher one, or no source answers it; it becomes an ask. Approvals are a fourth kind, reviews: approving a change (a new building block, a high-risk path, a protected test, a memory promotion, a raised threshold, an analysis) against the criteria this spec sets for it, cited by rule ID, and the evidence the gates produced (passing checks, mutation and eval results). A review the cited criteria don't settle becomes an ask.

## Self-review checklist

The generator runs this on every test before submitting. The validator (5.3) scores every test against all of it except the analysis rows, which the arbiter checks (Gov.7), and records each miss with its violation code, severity, and tier. Each row cites the rules it checks (a section ID covers every rule in that section); the row itself is only a pointer. Rows in the Analysis area are the ones the arbiter checks, recording its findings in `arbiter/<request>.json` (Gov.7). The Code, Severity, and Tier columns are violations.md's defaults (5.3.7). S0 returns the request to the generator, S1 blocks merge, and S2 is advisory (5.3).

| # | Area | Check | Rule | Code | Severity | Tier |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Analysis | Analysis cites the relevant business rules, workflows, and memory entries | L1.3, Mem.3, 5.1.2 | ANALYSIS-UNGROUNDED | S1 | validity |
| 2 | Coverage | Every in-scope criterion is covered, or deferred with its precondition and tracking key; a generator-raised, unclassified ask isn't already answered by a source, nor its missing control, selector, or building block shown to exist (5.1.5) | 5.1.5, 3.7 | AC-UNCOVERED, DEFER-UNGROUNDED | S0 | validity |
| 3 | Knowledge | Test data matches the data profiles; no known quirk treated as a defect | 3.10.5, 4.10.3 | DATA-OFF-PROFILE, QUIRK-AS-DEFECT | S1 | logic |
| 4 | Design | Owns its subject, pinned to the spec; a test of a change fails on the baseline; a given-state reached through an output the test doesn't set is named and its block checks it | 3.1, 3.8.1, 4.7.7, 3.10 | SUBJECT-NOT-OWNED, ASSERTS-BUGGY-VALUE, PASSES-ON-BASELINE, GIVEN-UNCHECKED | S0 | validity |
| 5 | Design | Case depth meets the risk level; every entry point of a restricted action; 3.5 cases where they apply | 3.2, 3.5 | DEPTH-BELOW-RISK, ENTRY-POINT-MISSED | S1 | logic |
| 6 | Design | Lowest test level and the owning test type | 3.3, 3.7 | WRONG-LEVEL, OUT-OF-LANE | S1 | structure |
| 7 | Design | One behavior and one verification | 3.4.1, 3.8 | MULTI-BEHAVIOR, MULTI-ASSERT-PER-TEST | S1 | logic |
| 8 | Design | Named for the behavior and condition | 3.4.2 | NAME-NOT-BEHAVIOR | S2 | syntax |
| 9 | Design | Not a duplicate on intent | 3.9 | DUPLICATE-ON-INTENT | S1 | structure |
| 10 | Design | Negative tests assert the spec's error code and message; absent side effects are proven in a separate test | 3.4.3, 3.4.4 | ERROR-NOT-SPECIFIC, SIDE-EFFECT-IN-NEGATIVE | S1 | logic |
| 11 | Design | A UI end-to-end journey sets up via API, acts only through flows, and verifies once at the end | 3.12.0–3.12.5 | UI-SETUP-IN-JOURNEY, CHECK-BETWEEN-STEPS | S1 | structure |
| 12 | Authoring | Straight line, no defensive code on the proving path | 4.1 | BRANCH-IN-TEST, DEFENSIVE-PROVING-PATH | S0 | validity |
| 13 | Authoring | No comments | 4.2 | COMMENT-IN-TEST | S1 | syntax |
| 14 | Authoring | Atomic and deterministic | 4.3.1–4.3.4, 4.6 | NOT-ATOMIC, NONDETERMINISTIC | S0 | validity |
| 15 | Authoring | No hardcoding; locators and endpoints defined once | 4.4 | HARDCODED-VALUE, LOCATOR-NOT-SHARED | S1 | structure |
| 16 | Authoring | Precise assertions with diagnosable failure messages | 4.5 | IMPRECISE-ASSERTION | S1 | logic |
| 17 | Authoring | Within length, complexity, and runtime budgets | 4.7.1, 4.8 | OVER-BUDGET | S1 | structure |
| 18 | Authoring | No swallowed exceptions or hidden retries | 4.9 | SWALLOWED-ERROR | S0 | validity |
| 19 | Authoring | Building blocks reused; any new one single-purpose, tested, and cataloged | 4.7.3, 4.7.5, 5.1.3 | BLOCK-NOT-REUSED, BLOCK-UNTESTED | S1 | structure |
| 20 | Authoring | Synthetic data, no secrets | 4.10 | REAL-DATA, SECRET-IN-TEST | S0 | validity |
| 21 | Proof | Fails when the behavior breaks, by the proof mechanism for its suite type; a known-defect test is exempt until its defect is fixed (5.2.5) | 5.2.3, 5.2.4 | SURVIVES-MUTATION, SURVIVES-FAULT | S0 | validity |
| 22 | Proof | The configured reruns, in parallel with the suite or in its isolation lane, give the same result (a known-defect test fails every run) | 4.3.5 | INCONSISTENT-RUNS | S0 | validity |
| 23 | Proof | Every CI check passes, apart from a new known-defect test's own failure; every traceability ID verified | 5.1.6, 5.2 | CI-FAILING, UNVERIFIED-ID | S1 | validity |
| 24 | Boundaries | Stayed within allowed environments, data, and paths | Gov.1 | BOUNDARY-CROSSED | S0 | validity |
| 25 | Proof | Sensitivity proven by an injected fault wherever one can be injected; breaking the expected value only where none can | 5.2.4 | ORACLE-ONLY-SENSITIVITY | S2 | logic |
| 26 | Authoring | A test that can't run in parallel with the suite carries its isolation-lane tag | 4.3.2, L2.14 | LANE-MISSING | S1 | structure |
