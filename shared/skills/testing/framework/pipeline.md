# Agentic Testing Framework Spec — Pipeline

## Layer 5 — Pipeline

How agents generate tests, prove them, and keep them healthy. The pipeline enforces Layers 1–4 automatically, in this order:

1. Test request, with its risk level (Layer 0)
2. Analysis (reads knowledge and memory)
3. Generate tests
4. Build
5. Run (deterministic); triage classifies any new red test (3.10, 5.4)
6. Authoring checks (4.11)
7. Anti-gaming checks, mutation, and sensitivity (5.2)
8. Independent validation (5.3)
9. Arbiter review (Gov.7): the analysis checklist rows, the claims report (5.6), the evidence the validator recorded on deferred rows (5.1.5), and pending approvals; work that depends on an open ask waits
10. Merge when every gate passes, then results feed memory

### 5.0 Agent roster

Create `agents/` with one instruction file per pipeline role. These files are the agents' prompts: evals (5.5), governance approvals, the audit trail, and provenance all track their versions.

- Required roles: the generator (writes the analysis and the tests, 5.1, and the fixes for test_bug and flaky failures, 5.4), the validator (5.3), triage (5.4), the arbiter (Gov.7, whose file Governance creates), and promotion (Memory). Optional roles, created only when enabled: adversarial (5.3.5), hygiene (Memory), and observation-mode (5.3.8).
- Each file names the role's trigger (what starts it in CI), its inputs, its outputs, and the governance.md entry that bounds it. It points to the core and rule files instead of restating them, and carries, each tagged with its rule ID, the L, Layer 5, Memory, and Governance rules that bind its role (e.g. 5.1.4–5.1.7 for the generator, 5.4 for triage, and for the arbiter Gov.7 plus every L, 5.x, and Mem rule that names it, added here to the file Governance created), so no runtime agent loads this spec; a rule that binds several roles is carried by each of their files, and this spec stays canonical.
- Each file carries a version that the audit trail and provenance record.

**Acceptance criteria**

- [ ] `agents/` has a file for every required role and every enabled optional role, and governance.md has an entry for each (the promotion role's file and entry deferred to Memory).
- [ ] Each file names its trigger, inputs, outputs, and version.
- [ ] Every L, 5.x, Mem, and Gov rule that names a pipeline role is carried, under its ID, by that role's agents/ file (rules naming the promotion role deferred to Memory), and every such ID the core, checklist.md, or violations.md cites is carried by an agents/ file or governance.md.

Deferred here from earlier layers:

- [ ] If the product is regulated or audited, strategy.md records the evidence decision and the required sign-off, and governance.md enforces every reservation it adds (Gov.2, Gov.7) (from Layer 0; checked before 5.0 starts, L0.3).

### 5.1 Spec-first generation

1. A script reading the requirement source (U3), or a human when no script can reach it, writes each requirement's test request from the template below. When the source carries no risk level, the arbiter sets one by the rubric first. With no rubric, the request waits on the ask (L0.2): no analysis starts, and no agent drafts at an assumed level.
   - By default the request is `requests/<requirement ID>/test-request.yaml`, committed with the tests it drives, and its analysis lives in analysis/ (5.1.2).
   - If AGENTS.md records the requirement source as the store (U3), the request and the analysis live there instead (e.g. as a structured attachment or sub-item on the requirement), with the same template and schema. The repository commits only `requests/<requirement ID>.link`, pointing to them. Use one store per project, so the two never drift.
   - In that mode, `<request>` (5.1.2) is `<requirement ID>/test-request` for a test request and `<requirement ID>/maintenance-<trigger key>` for a maintenance request, and maintenance requests (5.1.7) live in the same store. Validation and arbiter records keep using `<request>` for their names (5.3.2, Gov.7).
   - Wherever this spec names the request or analysis file, read it as the stored request or analysis. The validator's bundle excludes the analysis in either store (5.3.1).
   - A requirement refined by child items in the source (such as the stories that implement it) gets one request covering the requirement and its child items. A criterion taken from a child item carries that item's ID in `source_id` and is identified by that ID and its AC ID everywhere a criterion is named: its tests' metadata, which also carries the requirement ID (5.1.4); its ledger rows, generator's and validator's (5.1.5, 5.3.2); the ID check, run against the child item (5.1.6); and the removal rule (3.9.3).

```yaml
requirement_id: STORY-XXXX       # format per U3
title: ""
acceptance_criteria:
  - id: AC-1                     # from the source (U3), never invented
    source_id: ""                # optional: the child item the criterion comes from (5.1.1)
    parent: ""                   # optional: the AC ID this criterion is nested under in the source (5.1.5)
    given: ""
    when: ""
    then: ""
risk_level: high | medium | low  # a human, or the arbiter applying the rubric (Gov.7)
preconditions: []
deferred: []                     # {ac, source_id (optional), type, case (optional), precondition, tracking_key, decision}, decided by the arbiter or an ask (5.1.5); decision while an ask is pending: "ask, unclassified" or "ask, open per <arbiter|human>"
out_of_scope: []
decisions: []                    # optional: decision records (5.6.7) made when the request was written, e.g. a rubric risk level
```

2. **Mandatory analysis.** Before writing code, the agent writes `analysis/<request>.md`, where `<request>` is the request file's path under requests/ without its extension (e.g. STORY-1/test-request; for a requirement-source store, see 5.1.1), containing: the knowledge and memory entries consulted; interpreted behaviors; for each acceptance criterion, the oracle, the case-design techniques, the entry points of a restricted action (3.2.1), the baseline of each test of a change (3.1.5), and a WRITE, SKIP, or DEFER verdict per test type with its test level (3.7); the duplicate search and its matches (3.9); the building blocks it will use and any new ones it proposes; missing domain facts (flagged, never invented); test data needs; and ambiguities.
3. If the analysis lists ambiguities or missing domain facts, the agent sends them to the arbiter (Gov.7) and generates the tests that depend on each only once it is grounded in a source or answered in a grill session; tests that depend on none proceed. A test depends on a fact when its arrange, action, or expected value rests on it. A later gate that might expose a wrong guess, such as a baseline or proof run, doesn't make a dependent test independent. An ask that bears only on the baseline or proof run (which seam swaps the baseline in, or how to inject a fault) holds that run, and so the merge, not the writing of the test. A missing building block doesn't stop generation: the agent adds it in the same pull request with its own test and a catalog entry (4.7.5), flagged for the arbiter's approval (Layer 2, Gov.7).
4. Every test outside support-tests/ (L2.13) carries traceability metadata (tags, markers, annotations, or naming convention): its requirement and acceptance-criterion IDs, shared by every test for that criterion, and its own test-case ID from the test-management tool (U9), unique to the test, and the source and version of its expected values (3.10.1), and, for a test of a change, the baseline it runs against (3.1.5). Record the mechanism in `AGENTS.md`.
5. **AC coverage ledger.** The analysis includes a table, `AC | state | evidence`, with one row per in-scope criterion, named by requirement and AC ID when the request covers several requirements, and by source_id and AC ID for a child-item criterion (5.1.1). A criterion with sub-criteria nested under it (their `parent`, 5.1.1) is carried by their rows, with a row of its own only for content none of them states.
   - *covered:* every type with a WRITE verdict has its test, cited; a legacy test never counts (L2.8). A criterion whose only missing test is a deferred lower-level move (3.9.2) is covered, with that DEFER listed in the test request.
   - *DEFER:* every type still missing a test is deferred in the test request for that type, with its precondition and tracking key; without both, the row is UNCOVERED. A case 3.2 or 3.5 requires that waits on an ask is a deferred entry naming that case, with the ask as its tracking key; its type isn't covered in either ledger until the case has its test, and the row's evidence still cites the tests already written.
   - *UNCOVERED:* otherwise.

   The validator rebuilds the ledger independently from the test request and the code, accepting a DEFER only when the test request lists it for that type with its precondition, tracking key, and decision.
   - An entry whose decision reads "ask, unclassified" (a generator-raised ask no arbiter or human has classified yet, Gov.7) has its precondition checked. When a source the validator receives answers the question, or inspection shows that what the precondition says is missing exists (a control, selector, or building block), it reports the row UNCOVERED under DEFER-UNGROUNDED, a finer code split from AC-UNCOVERED, citing that source or result. Inspection means reading the validator's inputs (5.3.1); it never runs or browses the application. It shows only that something exists, never an expected outcome (3.2.1, 3.10.1), so an ask about the form or value of an outcome is never ungrounded by inspection. A precondition those inputs can't settle is accepted and noted in the row for the arbiter. A maintenance run (5.1.7) checks only entries it added.
   - An entry for an ask classified as open is accepted, with any such evidence recorded in the row for the arbiter.

   Every other UNCOVERED row is an S0 issue under AC-UNCOVERED (DEFER-UNGROUNDED is S0 too, Chk.2), which returns the request to the generator (5.3). If the generator can't cover the criterion, it asks the arbiter (Gov.7) to decide between a DEFER (with its precondition and tracking key) and moving the criterion out of scope, and records the decision in the test request (deferred or out_of_scope), citing its decisions/ entry.
6. **Traceability IDs are never invented.** Test-case IDs come from the test-management tool's creation output, and requirement and AC IDs from the requirement source (U3); all are verified to exist in this project before annotating. Never derive an ID from another one (counting up, copying a sibling's). If IDs can't be generated or verified, annotate with the literal `PLACEHOLDER`, which blocks merge. Test-case IDs come from the U9 fallback source when no tool can create them, so PLACEHOLDER marks a real gap, not a missing tool. If the source lists criteria without IDs, a human adds IDs in the source first. If a test's pull request closes without merging, or is reverted under Gov.5, the generator retires the test cases it created for it in the test-management tool or the U9 fallback source. When a merged pull request lists manual test cases its tests supersede (3.9.5), the generator retires each in the tool with a link to those tests, so the requirement isn't traced to both; a Gov.5 revert of that pull request restores them.
7. **Maintenance requests.** A change to existing tests that no new requirement drives runs on maintenance-request.yaml instead of test-request.yaml. Such changes are a test_bug or flaky fix (5.4), an approved test broken by a refactor (5.2.1), or a source change (5.6.6).
   - **Who writes it:** triage, for a test_bug or flaky failure (including a test_bug a refactor caused); the 5.6.6 CI job, for a source change.
   - **Where:** `requests/<first requirement ID>/maintenance-<trigger key>.yaml`, or the requirement source when it is the store (5.1.1). The trigger key is the triage record's ID (the refactor's pull request number for a test_bug a refactor caused), or, for a source change, the source's ID (L1.4) plus its new version; in every case, any character other than letters, digits, dots, and hyphens is replaced by a hyphen.
   - **Fields** (from a committed template and schema): tests; trigger (kind and link); requirement_ids; the AC IDs under each requirement ID (with its source_id for a child-item criterion, 5.1.1); a risk_level per requirement ID; for a source change, the old and new source versions.
   - **Scope:** the analysis covers only what changes. The validator rebuilds the ledger only for those criteria, accepting a DEFER their requirements' test requests list (5.1.5). Every other gate applies unchanged.

**Acceptance criteria**

- [ ] Generation refuses to run without a `test-request.yaml` (or, for maintenance work, a maintenance-request.yaml, 5.1.7) that passes a committed schema of its template (every required field present, IDs from the requirement source, a risk level set for each requirement).
- [ ] An analysis file exists for every request, written before any test code.
- [ ] A script confirms 100% of generated tests outside support-tests/ (L2.13) carry traceability metadata, including their expected values' source and version.
- [ ] Every request has an AC coverage ledger with no UNCOVERED row, and every DEFER listed in the test request.
- [ ] A seeded invented ID and a seeded `PLACEHOLDER` both fail CI.
- [ ] A seeded test pull request closed without merging, and one reverted under Gov.5, each have the test cases created for them retired by the generator, in the test-management tool or the U9 fallback source (5.1.6).

Deferred here from earlier layers:

- [ ] A seeded generator pull request that brings a test level into use adds its folder role and an empty exemplar slot (from Layer 2).
- [ ] Every test request carries a risk level set by a human or by the rubric (from Layer 0).
- [ ] Spot check: given a requirement, the analysis cites the relevant rules and workflows (from Layer 1).
- [ ] Analysis files record every field 5.1 lists for each acceptance criterion (from Layer 3).
- [ ] Every exemplar carries verified traceability IDs, and its requirement has its test request and an analysis that counts the exemplar as existing coverage (from Layer 2).

### 5.2 Guardrails against gaming

Agents under pressure to get a green build will weaken tests. These checks stop that. Execution starts with the red-green-refactor loop in strategy.md; integrity checks run at land, while broad mutation and sensitivity studies run once at milestones. The report contract is test-reporting.md.

1. **Role separation and protected paths.**
   - The agent that writes tests is not the one that implements product code.
   - Approved tests (every test merged to the main branch) are read-only to implementing agents, enforced in CI and in agent permissions. A smaller set, the protected tests listed in governance.md (at least the exemplars), needs the arbiter's approval for any change by any agent (Gov.7).
   - So implementing agents don't write or change approved unit tests either. A refactor that breaks an approved test goes to triage (5.4). A product_bug the refactor caused blocks it. A test_bug sends the test to the generator as a maintenance request (5.1.7): the generator's pull request branches from the refactor's head, carries only test changes, and is gated against the refactor's product code. The two merge together, refactor first, with no other merge between them (e.g. as one merge-queue group), each as its own squash commit. Role separation and the read-only check apply to each pull request's own diff, and a Gov.5 revert of the refactor reverts the maintenance pull request with it: two revert pull requests, each by the role that made the original, merged together the same way, the maintenance revert first. Triage treats the pair as one unit: it attributes a red on the main branch to the pair, never to one of its two commits, so Gov.5 reverts both or neither. Each pull request in a pair, forward or revert, runs its test gates on the pair's combined head, since either one alone is red by construction.
   - If unit tests should stay with implementers, humans record that in governance.md (Gov.1). Approved tests then means tests above the unit level.
2. **Diff checks.** CI fails on removed assertions in existing tests, any new skip or disable mechanism, tests with zero assertions, and mocks of the unit under test. A removed assertion passes only when the pull request states one of these reasons and the arbiter confirms it against the cited change (Gov.7):
   - a move to the owning type (3.7), or a level reduction (3.9);
   - a test_bug or flaky fix (5.4), or a maintenance request for a refactor or a source change (5.1.7);
   - a replacement on intent: a new test replaces a legacy test, including a former provisional exemplar (L2.7, L2.8), citing the new test under 3.9.3;
   - a changed or retired requirement, linked to that change in the requirement source (U3);
   - a revert under Gov.5 of the agent pull request that added the assertion.
3. **Mutation testing**, where the code under test is built from this repository (see the table below), runs at a milestone on production changes since the last successful milestone and code exercised by new or changed tests in that range. It is not an automatic per-edit, per-worker, per-push or per-land gate. An explicit high-risk qualification may select a narrower relevant scope before land. Reuse a receipt only for identical tested inputs; never run the same mutation study again merely because the branch is landing.
   - **Threshold:** the score must reach the threshold in the gate-thresholds file. It starts at the higher of a floor humans set and the score measured on the existing code under test when the gate is built. From then on, the arbiter raises it when current results already meet the new value, and only a human lowers it (Gov.7).
   - **Scope:** each mutant runs only the tests that exercise its code, with only their setup (4.8.5). A mutant the tool can't map to tests (such as code that runs when a file loads) runs against the test files that load its file, directly or through a building block, and counts in the score. The report gives such mutants per class with their count and time cost, and excluding a class narrows the gate (Gov.7).
   - **Kills:** a mutant is killed only when a test fails at its verification (5.2.4). One that times out is killed only if it times out again when rerun alone, with the timeout set to that test's measured runtime times the mutation timeout factor; otherwise it survives.
   - **Attribution:** report surviving mutants by changed behavior and, only where the tool supplies trustworthy attribution, per test. Otherwise report a scoped suite score and mark per-test effectiveness unmeasured. A sample is count-bounded, names eligible and executed counts, seed and scope, and retains its threshold. An exhausted time budget or incomplete sample is not a pass.
   - **Baselines:** a mutation-tested suite gets no baseline run; the validator judges 3.1.5 for each test of a change from its arrange and the baseline's definition.
4. **Assertion-sensitivity checks** where mutation testing does not apply: use the TDD baseline distinction for a new behavior during authoring, and bounded fault checks at milestones for end-to-end/deployed coverage (UI component code built here can use mutation). A script breaks behavior, not the oracle, and confirms failure at verification; a surviving fault is reported as SURVIVES-FAULT. Broad fault sweeps are not repeated on every land.
   - **Failing at its verification:** the verification step's assertion fails, a negative test's asserted error doesn't occur, or the action under test raises an error the test doesn't assert. That includes the action timing out while it waits for its target to accept it (such as a disabled control), as the framework's error reports it, when the timeout recurs on a rerun of the test alone. An error in arrange or setup, a runner or infrastructure crash, and any other timeout are not that failure (for mutants, 5.2.3's timeout rule governs). Every gate that needs a test to fail counts only this kind (5.2.3, 5.2.5, 4.3.5).
   - **The baseline is the first fault** for a test of a change (3.1.5), because a generic fault also fails a test that proves only the baseline's behavior. The test runs against the baseline its metadata names (a configuration, or an arrange that reaches the baseline state through a seam the script swaps without editing the test) and must fail. A baseline run that errors in arrange counts as not failing (PASSES-ON-BASELINE) until the arrange reaches the baseline. Where the baseline can't be run (an earlier version no longer deployable), the script reports that, and the validator judges 3.1.5 as 5.2.3 sets.
   - **Other fault sources,** cheapest first: a stubbed or intercepted dependency returning a wrong value for the field the verification reads; a feature flag that turns the behavior off; a seeded fault in a test build of the service.

   Where no fault can be injected, breaking one expected value is the fallback. It proves only that the assertion compares, so the validator reports it as ORACLE-ONLY-SENSITIVITY (S2).
5. **No disabling, ever.** Any skip or disable mechanism (skip annotations, commented-out tests, conditional skips) fails CI, with or without a ticket (for legacy tests, see L2.8). A failing test stays loud. Two states are not skips, because the test still runs and reports every time:
   - a known-defect test: pinned to the spec and failing red against an open, linked defect that reproduces on the main branch (3.10, 5.4);
   - a flaky test under a stabilization ticket (5.4).

   CI reports both without blocking unrelated pull requests. CI fails a known-defect test that starts passing; triage then confirms the defect is closed and removes the defect link and description in a metadata-only pull request, or reopens the defect if it isn't closed. A new known-defect test can merge red: its pull request passes when its only failure is that test, failing at its verification (5.2.4) against its linked defect. Mutation and sensitivity checks leave it out until the defect is fixed.
6. **Removal is a coverage change.** CI enforces the removal rule in 3.9. Flakiness and maintenance cost are never grounds for removal.

**Proof mechanism by suite type.** Record each suite's type in AGENTS.md (U11).

| Suite | Proof that a test can fail | Gate |
| --- | --- | --- |
| Tests of product code built from this repository (unit, integration, UI component) | Mutation testing (5.2.3) | Mutation score per pull request and per test |
| Tests against a deployed application where a dependency can be stubbed or intercepted, or a flag turned off | Fault injection (5.2.4) | The test fails under the fault |
| Tests where no fault can be injected | Breaking one expected value (5.2.4) | ORACLE-ONLY-SENSITIVITY, advisory |

| Stack | Example mutation tool |
| --- | --- |
| Java / JVM | PIT (pitest) |
| JavaScript / TypeScript | StrykerJS |
| C# / .NET | Stryker.NET |
| Python | mutmut, Cosmic Ray |
| Go | go-mutesting, Gremlins |
| Rust | cargo-mutants |
| Ruby | Mutant |

**Acceptance criteria**

- [ ] Seeded pull requests that delete an assertion without an approved reason, skip or disable a test, or add an assertion-free test each fail CI.
- [ ] Where mutation testing applies (the proof-mechanism table), it runs on that scope and reports a score against a configurable gate.
- [ ] A seeded mutant that only times out, and doesn't time out again when rerun alone under the mutation timeout factor, counts as a survivor, a seeded fault that makes a test error in arrange doesn't count as caught, a seeded baseline on which the action under test times out on a disabled control, on the run and its rerun, counts as failing there, a seeded baseline whose fixture produces a different given, other than in the factor that defines the baseline, errors in arrange and counts as PASSES-ON-BASELINE, as does a seeded baseline seam that reaches neither the test's state nor the baseline's, and a seeded over-budget gate run fails with its runtime and its tool's diagnostics.
- [ ] The sensitivity script flags any test in its scope (end-to-end, or run against a deployed application) that still passes when its behavior is broken, and reports each test where it fell back to breaking the expected value.

Deferred here from earlier layers:

- [ ] Every building block added before 5.2 has mutation coverage from its own tests at the threshold (from Layer 2).

### 5.3 Independent validation

Agents grading their own work miss things, so a second agent with fresh context checks every generated test.

1. The validator receives only `test-request.yaml` (or, for maintenance work, maintenance-request.yaml plus the test-request.yaml of each requirement it covers, whose deferred entries the ledger needs, 5.1.5, 5.1.7), the generated tests, `AGENTS.md`, `knowledge/`, the exemplars, catalog.md, every file in rules/, checklist.md, violations.md, governance.md, in an adopted suite docs/adoption.md with the text of every crosswalked or deviation rule at its pinned version (A2), test-inventory.md plus read-only search over the existing test suites (for the duplicate check), the run's audit-trail entries (for the boundary check), the product code under test, the sources the tests cite, the asks named in the test request's deferred entries with read access to the sources registered in knowledge/sources.md (for the DEFER check, 5.1.5), and the pull request's CI results (authoring checks, the rerun report, mutation and sensitivity scores, and any baseline run, 5.2.4). Of knowledge/, it receives only the entries tagged for the area under test (L1.3), which include the data profiles and known behavior the checklist's Knowledge row needs. It never sees the generator's analysis or conversation, and it never runs or browses the application: its inspection is limited to these inputs (5.1.5).
2. It writes `validation/<request>.json` (one per request in the pull request, `<request>` as in 5.1.2, so a pull request covering several requests never collides) as a CI artifact of the run, kept with the audit trail (Gov.4) and never committed to the pull request branch, so writing it starts no new run:

```json
{
  "requirement_ids": ["STORY-XXXX"],
  "verdict": "pass | fail",
  "ac_ledger": [{"requirement_id": "STORY-XXXX", "source_id": "", "ac": "AC-1", "state": "covered|DEFER|UNCOVERED", "types": [{"type": "a 3.7 type", "verdict": "WRITE|SKIP|DEFER", "level": "unit|integration|api|contract|e2e", "tests": ["..."], "defer": [{"case": "", "precondition": "", "tracking_key": ""}]}], "evidence": ""}],
  "issues": [{"code": "MULTI-ASSERT-PER-TEST", "severity": "S0|S1|S2", "tier": "validity|logic|structure|syntax", "test": "", "finding": ""}],
  "risk_depth_met": true
}
```

3. It scores every test against checklist.md, except the items about the analysis, which the arbiter checks (Gov.7). It runs at a pinned model version where U5 allows one (otherwise it records the model ID per run, as U5 says), with its settings recorded, and on a different model from the generator where one is available (U5), so the two don't share blind spots. A fail verdict stands for that commit: the validator is never rerun on the same commit to get a pass. A human may override it only with a decision record (5.6.7) giving the reason, recorded in memory/rejections.md (until memory/ exists, in the pull request).
4. CI blocks the merge if the verdict is `fail` or any issue is `S0 or S1`.
5. Optionally, an adversarial agent proposes extra edge cases as pull-request suggestions.
6. **Review in priority order:** validity (owns its subject, pinned to spec, no forced pass, deterministic, atomic), then logic (the right assertion for what the action changed), then structure (right test level, test type, file, and reuse), then syntax and style. A later tier never redeems an earlier failure, so review effort goes top-down.
7. **Named violation codes.** Every finding uses a code from `violations.md` (e.g. `MULTI-ASSERT-PER-TEST`, `ASSERTS-BUGGY-VALUE`, `COMMENT-IN-TEST`) with a severity: S0 stops the pipeline at validation and returns the request to the generator, S1 lets the run finish but blocks merge until the generator fixes the finding in a new commit, which the pipeline validates as a fresh run, and S2 is advisory. Any S0 or S1 issue makes the verdict fail. A recurring new finding gets a new code. violations.md starts from the defaults in the Self-review checklist.
8. **Mode separation (the observation-mode agent).** When an agent explores the running application to check or fill in the specification, it works only from the specification and the running application and never reads test code, so it can't inherit the tests' mistakes. What it observes never becomes an expected value on its own: it confirms the spec, or it is recorded as UNVERIFIED until the arbiter finds a source that confirms it or a human confirms it (L1.2, 3.10, Gov.7).
9. **Report-mode check for legacy tests.** A legacy test (L2.8) leaves the list when this check passes on it. First, the generator adds the traceability metadata (5.1.4) the test lacks, verified as 5.1.6 sets, in a metadata-only pull request, a change L2.8 allows; for a test whose metadata is already complete and passes the 5.1.6 check (such as one a thin slice merged after 5.1), the pull request opens with no change to the test (e.g. one empty commit), so the checks below can run in it; a test with no requirement ID, or with a requirement ID and no AC IDs, takes the requirement and AC IDs triage maps it to (5.4.5), or an ask where none fits. The arbiter confirms the cited expected-value source in that pull request's claims report (5.6.5); a test whose expected value no source supports stays on the list. The validator then grades the test in report mode, with the proof mechanism for its suite type and the new-test reruns (4.3.5) run on it (5.2.3, 5.2.4). The 4.11 checks also run on it in report mode in that pull request's CI, and their results join the validator's bundle. Report mode grades the test, not a request: the bundle carries the test request of the test's requirement where one exists, no ledger is rebuilt, no analysis is written, and the rows that grade a request or its analysis (Chk.1, Chk.2, Chk.5) don't apply, for the validator or the arbiter. The run's validation and arbiter records read `<request>` as `<requirement ID>/legacy-<test-case ID>` (5.3.2, Gov.7), so they never collide with a request's records or another legacy test's. If it reports nothing in the validity or logic tier, and the test passes every 4.11 check (in an adopted suite, its existing violations are already in each check's A5 baseline), the same pull request removes the test from legacy-tests.txt, in a last commit that changes nothing else, and merges. On that commit CI reruns the 4.11 checks and the 5.2 skip checks, now enforcing on the test; the report-mode verdict, the proof-mechanism and rerun results, and the decisions already recorded in the pull request stand for that commit, since the test is unchanged. Report mode never blocks through 5.3.4: structure- and syntax-tier findings are reported but don't keep the test on the list. A test that stays on the list keeps none of the new metadata: its pull request closes without merging, and the generator retires the test cases it created for it (5.1.6). The triggers below start only once triage (5.4) and the claims report (5.6.5) are built (when adopting, A6 group 5); until then a legacy test leaves the list only by replacement. In either scope, the generator runs the check on a legacy test before replacing it (3.9.1, L2.8, A5). The other triggers follow the scope AGENTS.md records (U12, A5). For an incremental pass, the generator also runs it on the legacy tests in the area of each request it works. For a full pass, a scheduled job runs it in batches, highest-risk areas first.

**Acceptance criteria**

- [ ] The validator's input bundle provably excludes generator context (log the file list it receives).
- [ ] A seeded test that only checks a status code or page load for a functional criterion is marked `UNCOVERED`.
- [ ] A seeded generator-raised DEFER waiting on a control that already exists is reported DEFER-UNGROUNDED; a seeded DEFER on the form of an outcome that inspection shows is accepted; a seeded DEFER whose precondition the validator's inputs can't settle is accepted with a note for the arbiter, and the logged input list shows no application access; a seeded parent criterion whose nested sub-criteria are all covered gets no row of its own.
- [ ] A failing verdict blocks the merge.
- [ ] The full pipeline runs end to end on one real requirement (its triage step deferred to 5.4, its claims-report review to 5.6, and its memory step to Memory).
- [ ] A seeded legacy test without metadata gets verified metadata in a metadata-only pull request and leaves the list, even with a seeded WRONG-LEVEL finding, once the report-mode check finds nothing in the validity or logic tier and it passes every 4.11 check; a seeded legacy test with a validity- or logic-tier finding, a 4.11 violation outside any A5 baseline, or an expected value no source supports stays on the list, and its pull request closes without merging (5.3.9; the triage mapping for a test with no requirement or AC IDs deferred to 5.4 and the claims-report confirmation to 5.6, or in an adopted suite the whole criterion to A6 group 5).

Deferred here from earlier layers:

- [ ] Every exemplar that isn't provisional passes the validator (from Layer 2).

### 5.4 Triage and maintenance

Agents maintain tests through reviewable pull requests, never through silent auto-healing.

1. On a failure, the triage agent collects logs, stack traces, failure artifacts, recent product and test diffs, and the test's pass/fail history over the runs the results store keeps (L2.6), with the deployed version of each run. Each failure gets a triage record, with an ID, holding the evidence, the classification, and the actions taken, at the location AGENTS.md records for triage records (e.g. the results store or the defect tracker), which keeps any record holding a decision record at least until Governance's backfill (Gov.7) has copied it into decisions/; a 5.4.5 mapping is a triage record too.
2. It classifies the failure as `product_bug`, `test_bug`, `environment`, or `flaky`, with a confidence level and evidence, checking `known-behavior.md` and `memory/` first.
3. Actions by class:
   - `product_bug`: first decide whether a change under review caused it.
     - If the test, run against the product code at the pull request's base commit, passes there and fails only with the pull request's product changes, the pull request caused it.
     - If the suite can't run against a base commit (it tests a deployed application), compare against the test's last green run on the same environment: a test green on the previous deployed version and red on this one, with no change to the test, is attributed to that deployment.
     - A failure a pull request caused is reported to its author and blocks its merge. It files no defect, and the test never becomes a known-defect test this way, because the regression never reaches the main branch.
     - A failure attributed to a deployment is reported to the change that deployed it, and handled at once as in every other case below, with the defect linking that change. The test becomes a known-defect test right away, so it stops blocking unrelated merges; reverting or fixing the change makes it pass, and 5.2.5 closes the loop. When the deploying change is an agent pull request, Gov.5 reverts it instead: no defect is filed and the test doesn't become a known-defect test.

     In every other case, file a defect report with reproduction steps and evidence once the arbiter confirms the expected value against its sources (3.10, Gov.7). Never change the test's steps, assertions, or expected values; through a pull request, change only its metadata, adding the defect link (U10) and the spec-versus-actual description, which makes it a known-defect test (3.10). For a new test whose pull request is still open, add the metadata to that pull request instead of opening another.
   - `test_bug` (e.g. a renamed selector or field): hand the failure to the generator as a maintenance request (5.1.7), which opens a pull request through the 5.2 and 5.3 gates.
   - `flaky`: never disabled, skipped, or deleted. File a stabilization ticket and add its key to the test's metadata (the marker CI reads to report the test without blocking; the test still runs every time), then hand it to the generator as a maintenance request (5.1.7), which opens a stabilization pull request that fixes the root cause (a race, a weak wait, a data dependency) through the gates, and record it in `memory/flaky.md`.
   - `environment`: report it to the environment owner; change no code.
4. Track flake rate per test and overall. Until fixed, a flaky test keeps running and reporting under its stabilization ticket (5.2). A test still flaky after the stabilization window in the gate-thresholds file (default 14 days) becomes an ask (Gov.7), because a test that reports without blocking proves nothing reliably.
5. **Requirement mapping for legacy tests.** Before the report-mode check on a legacy test with no requirement ID, or with a requirement ID and no AC IDs (5.3.9), the generator requests a mapping from triage. Triage matches the test's intent against the requirement source (U3) and writes a triage record giving the requirement and the AC IDs whose criteria the test proves, each citing the source and its version, or raises an ask where none fits. The mapping is a grounded decision (Gov.7): the arbiter confirms it in the metadata-only pull request, alongside the claims report.

**Acceptance criteria**

- [ ] Triage writes a structured record per failure.
- [ ] A seeded test-side break produces a `test_bug` pull request that passes the gates.
- [ ] A seeded product defect produces a filed defect and at most a metadata-only change to the test, and a seeded regression in an implementing agent's pull request blocks that pull request and produces neither a defect nor a known-defect test.
- [ ] For a suite against a deployed application, a seeded failure that first appears on a new deployed version is attributed to that deployment, reported to its change, and becomes a filed defect linking that change and a known-defect test in the same triage pass (5.4.3); when the deploying change is a seeded agent pull request, the same failure instead triggers its Gov.5 revert and redeploy, with no defect filed and no known-defect test.
- [ ] A flake report exists.
- [ ] A seeded refactor that renames a selector an approved test uses produces a maintenance pull request gated against the refactor's head; the two merge together and the main branch stays green.

Deferred here from earlier layers:

- [ ] The full pipeline run on one real requirement includes triage of any red test (from 5.3).
- [ ] A seeded red main branch that an agent merge caused is reverted, the revert passes the 5.2 gates, and a seeded red the merge didn't cause triggers no revert (from Governance).
- [ ] A seeded legacy test with no requirement ID, and one with a requirement ID and no AC IDs, each get, on the generator's request, the requirement and AC IDs triage maps it to, confirmed by the arbiter, before its report-mode check (5.4.5) (from 5.3).

### 5.5 Evals for the agents

Detect regressions in agent behavior when the model, prompts, instructions, catalog, or knowledge change.

1. Build `evals/golden/` with enough requirement cases that a drop of each metric's allowed size (5.5.2) shows above run-to-run noise, at least one case per Layer 0 priority and per test level in use (L2.2); humans set the count in the gate-thresholds file (default 15) and recheck it once the allowed drops are committed (5.5.2). Each case has a test request, a human-approved reference suite, and known-bad variants for the validator. Add labeled arbiter cases on the same basis (default 15), covering grounded questions, open questions, conflicting sources, and reviews, each with the human's decision. Mine the cases from history where it exists: requirements whose tests merged after human review give reference suites, the review comments on them give known-bad variants, and past human decisions give the arbiter's labels. A human approves each mined case before it enters the golden set.
2. Measure: for the generator, build and pass rate, criterion coverage, test-level choice, authoring-check violations, and mutation or sensitivity score; for the validator, recall on seeded bad tests (a seeded test counts as caught only when the validator reports the code of the issue seeded in it, or a finer code split from it) and false-reject rate; for triage, classification accuracy on labeled past failures; for the arbiter, agreement with the human decisions in its cases, the share of open questions it turned into asks, and the rate of its decisions humans later overturned. With the baseline, commit each metric's allowed drop to the gate-thresholds file (L2.1).
3. Run evals in CI in two tiers, each within its cost and latency budget in the gate-thresholds file, reported and enforced as 4.8.5 sets for every gate:
   - **Smoke subset**, on any change to `AGENTS.md`, `knowledge/` (except the generated test-inventory.md), the catalog, the exemplars, rules/, checklist.md, or violations.md.
   - **Full set**, on any change to the agent instruction files (5.0), agent configuration, or model version; on every memory promotion; and nightly, so changes the smoke subset missed surface within a day.
4. Pin the model version where possible (U5; otherwise record the model ID per run and rerun evals when it changes), and record the model ID and prompt version in every generated artifact.
5. If the product itself has LLM-powered features, give them a separate eval stage with golden datasets and LLM-as-judge scoring calibrated against human labels. This is the only place model calls run inside a test run. Agent evals and the validator also gate CI, but they grade the agents and their output; they are not test runs.

**Acceptance criteria**

- [ ] Evals run with one command and output a scored report.
- [ ] A baseline is committed.
- [ ] Every test level in use (L2.2) has at least one golden case with its known-bad variants.
- [ ] CI fails when any metric drops below its baseline threshold.

Deferred here from earlier layers:

- [ ] Evals pass with the core and rule-file split in place (from How agents consume this spec).
- [ ] Agent actions appear in the audit log with model and prompt version (from Governance).

### 5.6 Traceability and metrics

1. Generate a traceability report (requirement → criterion → test → latest result → commit) with one command; it also regenerates `test-inventory.md`.
2. Track pipeline health through test-reporting.md: comparable first-attempt outcomes and diagnostic attempts, runtime by lane and test level, duplicated identical-input runs, TDD evidence, scoped mutation/fault detection, escaped defects, golden/freeze churn and explicitly unmeasured effectiveness. Reuse native runner/history artifacts; reporting must not trigger another test run. Keep governance decision and agent-evaluation reports separate from deterministic test results.
3. Every generated test records provenance: model ID, prompt version, date, validation report, and the decisions it relied on. Provenance lives in metadata, the pull request, or the audit trail, never in a code comment (4.2).
4. **Only if regulated or audited (U7):**
   - run formal verification on a tagged build with deterministic execution only;
   - archive results immutably with build and tool versions;
   - export traceability in the required format, including, for each agent-authored test, the human sign-off L0.3 requires;
   - draft `docs/ai-tooling-assurance.md` describing the agents' intended use, their assurance activities (validation, evals, shadow-mode agreement), and the evidence decision from L0.3, marked for compliance review.
5. **Claims report.** For each requirement, generate a plain-language table: the criterion and its given/when/then from the test request (for a legacy test whose requirement has none, from the requirement source at its current version, cited in the claim), the test name, the expected value as the test asserts it (read from the 3.1.2 form that holds it, never from words stored beside it), and the source and version from the test's metadata. The arbiter checks every claim against its source before merge. It is also the page a human reads when answering an ask about that requirement.
6. **Source changes.** When a registered source (Gov.7) changes version, a CI job flags every decision and test that cites the old version, and the arbiter re-checks each: the generator opens one pull request through the gates (a maintenance request, 5.1.7) that updates every changed expected value and moves every flagged test's cited version to the new one, and contradictions become asks. If a known-defect test's new expected value matches the product, triage removes its defect link and description in that pull request and closes the defect, citing the new version (5.2.5).
7. **Pull request template.** Every pull request an agent opens carries, from a committed template:
   - the claims report for each requirement it touches (5.6.5);
   - the decisions it relies on, each as a decision record (question, kind, decision, sources and versions or criteria and evidence, decider), citing its decisions/ entry once the decision log exists;
   - any deviation from a rule, with the approval that allows it;
   - the manual test cases its tests supersede (3.9.5);
   - provenance: model ID, prompt version, and agent-file versions (5.6.3);
   - the gate results: authoring checks, reruns, mutation or sensitivity, validation verdict, each with its runtime against its budget and its tool's warnings (4.8.5).

   A human reviewing the pull request reads the claims report first; the rest is evidence for it.

**Acceptance criteria**

- [ ] The traceability report generates with zero untraced generated tests.
- [ ] Pipeline health metrics are reported per run.
- [ ] Provenance exists for 100% of generated tests.
- [ ] If regulated: a formal run produces an archived, immutable result bundle.
- [ ] A claims report generates for every requirement, with a source and version on every claim.
- [ ] A seeded change to a cited source flags every test and decision that cites it.
- [ ] Every agent-opened pull request follows the template (5.6.7).

Deferred here from earlier layers:

- [ ] `test-inventory.md` regenerates from one command (from Layer 1).
- [ ] The full pipeline run on one real requirement includes the arbiter's claims-report review (from 5.3).
- [ ] A seeded legacy test's report-mode pull request carries a claims report whose expected-value source the arbiter confirms before the test leaves the list, and a seeded legacy test whose expected value no source supports stays on the list (5.3.9) (from 5.3).
