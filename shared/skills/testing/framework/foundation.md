# Agentic Testing Framework Spec — Foundation

## How agents consume this spec

This spec is a build guide, read once and one layer at a time. Agents writing tests day to day never load it whole: they load a short core plus the rules for the files they are changing. Long always-loaded rules get diluted, so the always-loaded part stays small.

| Piece | Contents | When it's loaded | Size target |
| --- | --- | --- | --- |
| This spec | All layers, build tasks, acceptance criteria | Once per layer while building the framework | Any; one layer, or one build task, per session |
| `AGENTS.md` core | The non-negotiable rules and pointers | Every task | Within the core cap (default 20 items), each relevant to most test tasks |
| Rule files (`rules/*.md`) | Layer 3 and 4 detail per building-block type, plus rules/tests-common.md and rules/support-common.md for rules shared across types (L2.9), plus rules/analysis.md for analysis-time design rules, with an example each and every rule tagged with its rule ID | Only for the paths being changed; rules/analysis.md whenever an analysis file is written | Within the rule-file cap (default 800 words each) |
| `knowledge/` and `memory/` | Domain facts and lessons learned | Only the knowledge and memory entries tagged for the area under test (L1.3, Mem.1) | Retrieved, never loaded whole |

### Rules for the split

- The core holds only rules relevant to most test tasks. Anything specific to one building-block type goes in that type's rule file, and anything shared by several types goes in the matching shared rule file (L2.9). The core cap and the rule-file cap live in the gate-thresholds file. They limit what every agent run loads and must follow, so loosening either is always human (Gov.7), decided on the agent-eval results (5.5) with the larger budget (in Lite, which has only the validator eval, on the human's judgment). The core cap counts its bullets and numbered items, not rule IDs: one item may carry several IDs that together state one instruction (the draft core below has 13). The core is the always-loaded rules section of AGENTS.md; the rest of AGENTS.md is short pointers and lists (commands, the rule-file map, high-risk paths, tooling choices), and longer detail goes in linked files.
- Every always-loaded rule earns its place: remove it, rerun the evals (5.5), and if quality holds, move it out of the core.
- The validator loads every rule file regardless, because it grades against everything (5.3.1).

### Draft core for AGENTS.md

```markdown
# Testing core rules

Read before any test work. Detail is in rules/ (loaded per path),
knowledge/, and memory/; pointers are below. [n.n.n] is the rule's
spec rule ID; checklist.md and violations.md cite these IDs.

## Before writing
1. [L1.3, Mem.3] Read the requirement and the knowledge/ and memory/
   entries tagged for this area.
2. [3.9.1] Search all suites for an existing test on intent, requirement or
   AC ID, and wording. A match on intent is existing coverage: extend it with a sibling test
   or reference it, never duplicate. An ID or wording match is only a
   lead; decide on intent. A one-variant test doesn't cover a criterion
   for every case; a legacy test or a manual test case never counts.
3. [5.1.2, 5.1.3, 5.1.5] Write the analysis (analysis/<request>.md, or the
   requirement source when it is the store, 5.1.1; rules/analysis.md) before any code: oracle, techniques, test
   type and level with a WRITE/SKIP/DEFER verdict, duplicate search,
   building blocks, AC ledger. Escalate (Gov.7) any ambiguity, missing
   domain fact, or missing risk level.

## Every test
- [3.1.1, 3.1.2, 3.10.1, 3.10.3, L2.13] Owns its subject: fixed inputs (the ones that matter visible in the
  body, 4.7.3) and an expected outcome in a form 3.1.2 allows, never
  behind another file, taken from a source Gov.7 allows (for a building-block test, its block's contract), never from the code, an
  existing test, or a stub.
- [3.3.0, 3.4.1, 3.8.0, 3.8.3] Lowest test level that can prove the fact. One behavior, one
  verification (one comparison, or one UI verification step about one outcome).
- [4.1.2, 4.1.4] Straight line: arrange, act, assert. No loops, branches, or
  defensive code on the proving path.
- [4.2.0, 4.4.1, 4.4.3, 4.4.4, 4.7.3] No comments (4.2.3's infra one-liner aside), magic or environment
  values (in building blocks too: anything that differs per environment comes
  from config), or inline locators.
  Reuse building blocks before creating any.
- [4.3.1, 4.3.2, 4.6.1] Deterministic and atomic: no fixed sleeps; creates its own data,
  with no teardown code; runs alone, in any order, in parallel, unless it belongs
  to an isolation lane.

## Never
- [3.10.4, 5.2.5] Weaken, skip, disable, or delete a test to get green. If the app
  disagrees with the spec, let it fail red as a known-defect test.
- [5.1.6] Invent or derive a traceability ID; use PLACEHOLDER if unverified.
- [L1.2, 5.1.3] Invent a domain fact or building block silently; propose it.
- [Gov.1] Touch high-risk paths, protected tests, or forbidden environments
  without approval (governance.md).

## Before submitting
- [Chk.1–Chk.26, 5.2.5, 4.3.5] Run checklist.md and applicable cheap land checks once on final
  inputs; retain TDD red/green evidence. Deeper qualification and targeted diagnostic
  repeats follow strategy.md. Link receipts rather than rerunning them at land.
```

### Acceptance criteria

- [ ] The `AGENTS.md` core stays within the core cap, each rule relevant to most test tasks; everything else lives in a rule file or, in an adopted suite, at its crosswalked or deviation location (A2, A3) (deferred to Layer 4, once Layers 3 and 4 have placed their rules).
- [ ] Every Layer 3 and 4 rule lives in exactly one place: the core, one rule file, or, in an adopted suite, one crosswalked location the validator loads (A2), or, for a deviation, the local rule that replaces it (A3). Every rule in the core and rule files carries its rule ID (Terminology); checklist.md and violations.md cite rule or section IDs, every cited Layer 3 or 4 ID resolves to the rules that carry it (other IDs resolve to agents/ files and governance.md, checked in 5.0), and neither file restates a rule (deferred to Layer 4, once Layers 3 and 4 have placed their rules).
- [ ] `AGENTS.md` maps each rule file to the paths it governs.
- [ ] Evals (5.5) pass with the split in place (deferred to 5.5).

## Layer 0 — Strategy and vision (human input)

Humans decide what matters; agents receive it as input and never set it themselves.

**What agents expect to receive**

- **Priorities:** which features, flows, and risks matter most for the current release.
- **Risk level** per feature or requirement (high, medium, low). This drives test depth in Layer 3. Humans set it directly or through a risk rubric: the factors that make a requirement high, medium, or low risk (such as harm to users, data loss, security, money, regulatory exposure, usage, and defect history), which the arbiter applies (Gov.7).
- **Scope:** what is deliberately not tested, and what stays manual or exploratory.
- **Target test-level mix and quality gates:** the intended balance of unit, integration, API, contract, and end-to-end tests; release entry and exit criteria; and how long a pull request may wait for its test run (4.8.5).
- **Vision:** `vision.md`, a growing account of where the product is going, who it serves, and what matters most, written by humans directly until Governance exists, then built up through grill sessions (Gov.7). Agents use it to decide what to test and how hard, never what the correct output is (Decision rules, Gov.7).

### Agent tasks

1. Store these in `strategy.md` and vision.md, or link to where humans keep them, and reference it from `AGENTS.md`.
2. If a requirement arrives without a risk level, the arbiter assigns one by applying the rubric and citing the factors it used (Gov.7). No agent assigns one by judgment, and with no rubric, ask. If priorities, scope, or the test-level mix are missing, ask before starting Layer 1.
3. If the product is regulated or audited (U7), humans record in strategy.md:
   - whether agent-authored, agent-merged test artifacts may serve as verification evidence;
   - if they may, the human sign-off the quality system requires on each artifact, and where that sign-off is recorded;
   - the decisions Governance must reserve for a human.

   Layer 5 starts only once this is recorded. If agent-merged artifacts may not serve as evidence, the pipeline still runs, and a human merges every pull request that changes a test.

### Acceptance criteria

- [ ] `strategy.md` and vision.md exist or are linked from `AGENTS.md`.
- [ ] If the product is regulated or audited, strategy.md records the evidence decision and the required sign-off (L0.3) (deferred to Layer 5, which it blocks).
- [ ] Every test request carries a risk level set by a human or by the rubric (deferred to 5.1).

## Layer 1 — Domain knowledge

Agents that don't understand the product write tests that compile but check the wrong things. This layer gives them the context a new team member would need.

### Build tasks

1. Create a `knowledge/` folder with these files, written from the sources registered in knowledge/sources.md (task 4, created first) and from human input (U8). Product code may show where to look, but a link to it never counts as a source link:
   - `domain-model.md`: core entities, their relationships, and a glossary of domain terms, including terms that are easy to confuse.
   - `roles-and-workflows.md`: user roles and permissions, and the main end-to-end workflows step by step, including which steps depend on others.
   - `business-rules.md`: rules, invariants, valid states and transitions, limits, and edge cases, each with a source link.
   - `system-map.md`: services, APIs, data stores, and how a user action flows through them, with links to API specs and contracts.
   - `test-data-profiles.md`: what valid, typical, and edge-case data looks like for each key entity.
   - `known-behavior.md`: past defects, fragile areas, and intended quirks that must not be reported as bugs.
   - `test-inventory.md`: what is already covered, at which test level, and where. Until traceability metadata exists (5.1), write it from a scan of the existing suites, marking legacy tests that carry no metadata; from then on the 5.6 command generates it and keeps those legacy entries.
2. Mark every statement you inferred, rather than found in a source, as `UNVERIFIED` until the arbiter finds a source that supports it (Gov.7) or a human confirms it; then replace the marker with that source link, or the confirmer's name and the date. An UNVERIFIED statement is never an expected value.
3. Reference `knowledge/` from `AGENTS.md`, with an instruction to read the entries tagged for the area under test before analyzing any requirement. Tag every entry in the hand-written files with the area (feature or path) it concerns, as memory entries are (Mem.1); an entry that applies everywhere is tagged all.
4. Create `knowledge/sources.md`, registering every source the arbiter may cite (Gov.7): requirements, interface control documents and API contracts, design documents, UI designs such as Figma files, product documentation, the defect tracker (U10, as evidence for past defects in known-behavior.md, never for an expected value), strategy.md, and `vision.md`. For each, record a short ID (letters, digits, and hyphens, used in file names such as 5.1.7's trigger key), its location, its authority level (1 to 4, as the Decision rules in rulebook.md set; the defect tracker is recorded as evidence only, with no level), and how an agent reads its current version (for a tracker item with no version numbers, the change-log entry ID of the last change to its requirement fields, or its last-updated timestamp where no change log exists). Domain experts are not registered: what they say enters as a human confirmation (L1.2).

### Acceptance criteria

- [ ] All eight files exist, and every entry in the hand-written files carries an area tag (L1.3); every hand-written statement outside test-inventory.md (a scan of the suites, not a claim about the product) links to a registered source, names the human who confirmed it and the date, or is marked `UNVERIFIED`.
- [ ] The arbiter has checked that a cited source supports every entry in business-rules.md (each needs one, L1.1) and every source-linked entry in known-behavior.md; other known-behavior.md entries are human-confirmed or UNVERIFIED (L1.2).
- [ ] `test-inventory.md` regenerates from one command (deferred to 5.6).
- [ ] Spot check: given a requirement, the agent cites the relevant rules and workflows in its analysis (deferred to 5.1).

## Layer 2 — Architecture

The framework the tests are built on. Agents copy whatever structure they see, so the structure must be deliberate and written down.

### Build tasks

1. **`AGENTS.md`** at the repo root, the cross-tool instruction file many coding agents read (agents.md). Confirm that each agent tool in use actually loads it: some read their own file instead, and skip AGENTS.md whenever that file exists. For such a tool, its own file imports or symlinks AGENTS.md (for example, a CLAUDE.md containing `@AGENTS.md`) and holds nothing that restates it. A prose or Markdown link doesn't load it, and a tool-specific file that neither imports nor symlinks AGENTS.md hides it. AGENTS.md holds:
   - the detected stack, the environment model (U11), and the folder map (task 2);
   - exact commands to run a single test, a single file, one test level, one isolation lane, and the full suite;
   - pointers to `strategy.md`, `knowledge/`, `memory/`, `governance.md`, the exemplars, and the catalog;
   - the testing core (see How agents consume this spec) and links to the rule files;
   - a pointer to the gate-thresholds file in config/, the one place CI reads the thresholds in use.

   The gate-thresholds file holds the values set in 4.7, 4.8, 5.2, and 5.4 (the test-length limit, runtime and run budgets, the mutation floor, threshold, and timeout factor, the stabilization window); the eval allowed drops and golden-set sizes humans set in 5.5; the highest flake rate p a new test may show (per environment where humans raised it) and the confidence c its reruns prove it at (4.3.5); the core cap and the rule-file cap (How agents consume this spec); the agent load budget on shared environments (task 5); the cost and latency budgets for agent runs and evals (5.5.3); and, per kind of arbiter decision, the shadow-mode agreement threshold, the minimum decision count, and the overturn-rate threshold (Gov.7); in an adopted suite, each 4.11 check's baseline of violating locations (A5). Each entry declares its stricter direction: higher for a mutation score, the mutation timeout factor (fewer timeouts then count as kills), a confidence, an agreement threshold, a minimum decision count, or a case count; lower for a flake rate, a runtime budget, a size cap, a time window, a load or cost budget, an overturn-rate threshold, or an eval allowed drop; fewer entries for a violation baseline. CI and Governance use the direction to tell tightening from loosening (Gov.2, Gov.7). Humans set each value's starting point or accept the default this spec gives; a value with no default waits on an ask (How to use step 11).
2. **Project structure.** In a new repository, create:
   - one folder per test level in use (unit, integration, API, contract, end-to-end; defined below). UI component tests get their own folder beside the unit folder (in a repository that builds the component, they run at the unit level, 3.7.1), and UI end-to-end tests get their own folder beside the end-to-end folder when the product also has non-UI end-to-end tests;
   - `support/`, with one subfolder per building-block type (`builders/`, `clients/`, `pages/`, `assertions/`, `fixtures/`, `stubs/`, `flows/`); fixture code and its static data files live together;
   - analysis/ for analysis files (5.1.2), committed with the tests they plan, and requests/ for test and maintenance requests (5.1.1, 5.1.7), unless the requirement source holds them (U3, 5.1.1);
   - support-tests/ for building-block tests (task 13), `infra/` for the high-risk infrastructure (task 12), and `config/`.

   In an existing repository, map instead of move. Record in AGENTS.md which existing folder or file pattern plays each role above, and create only the roles with no existing equivalent. Where one folder holds several roles (e.g. a feature module holding its page objects, steps, and tests), map each role by file pattern. Moving existing tests is a separate refactor, never part of this build. Wherever this spec names one of these folders, read it as its mapped equivalent.

   A test level is in use when the Layer 0 test-level mix targets it or the suite has tests at it outside the legacy list (task 8). In an existing repository, write the legacy list before this map, so the set is known when the map is made. The building agent, and the generator once it runs, checks the set in every pull request it opens. When a level has entered the set (through a Layer 0 change, a test written at it, or a test taken off the legacy list), that pull request adds the level's folder role to the map and its exemplar slot to the catalog, listed as empty (task 7); once evals exist (5.5), it also proposes a golden case at that level (5.5.1), which enters the golden set once a human approves it. When a level leaves the set, its exemplar slot and its golden-case minimum lapse. The UI component folder and its exemplar slot are in use when the product has a UI and the level its component tests run at (3.7.1) is in use.

   Document the dependency direction over the mapped paths: tests use building blocks, building blocks use drivers and clients, never the reverse, and tests never import other tests.
3. **Building-blocks catalog** (`support/` plus `catalog.md`): data builders and factories, API clients and setup actions, page or screen objects, custom assertions, fixtures, stubs, and flows (task-level UI steps built from page or screen objects, 3.12), each type in its own `support/` subfolder. Document how entries are named, found, and added. New entries need their own tests (4.7.5), mutation coverage (deferred to 5.2, which builds mutation testing), and the arbiter's approval (Gov.7).
4. **Configuration:** one config source per environment. URLs, credentials, timeouts, and feature flags come from config and the CI secret store, never from test code (4.4.3, 4.10.2). Local and CI runs use the same mechanism.
5. **Test data and environments:** data is created per test through builders and API setup, with unique IDs per run; stores are isolated or resettable (containers, ephemeral databases, transaction rollback); third-party dependencies use stubs or service virtualization. Parallel agents must not collide. Where the environment model allows (U11), each agent session gets its own isolated environment. On a shared environment, each session leases its users, tenants, or data partitions, and the load agents add (pipeline runs, new-test reruns) stays within the load budget in the gate-thresholds file.
6. **Reporting and artifacts:** adapt native runner results and existing history to test-reporting.md. Keep immutable receipts for passes, failures, interrupted runs and diagnostic attempts, with comparable input/environment fingerprints and per-test outcomes. Store sanitized artifacts and local history outside tracked source, shared safely across worktrees. Retain at least the stabilization window. Reporting never runs tests again; missing reports, skipped prerequisites and cache hits are not new successful executions. Record the report command and history location in AGENTS.md.
7. **Exemplars:** approved tests (U4), left where they live, one per slot: one per test level in use (task 2), one UI component test if that folder is in use, and one negative-path test. Each is listed in the catalog with a one-line note on why it is exemplary, never as a comment in the code.
   - An exemplar meets every Layer 3 rule and passes every Layer 4 check.
   - If no existing approved test does, pick the closest and mark it provisional in the catalog, listing each rule it misses. Agents copy a provisional exemplar's structure, never its listed gaps. Replacing one is a memory promotion (Mem.4): the promotion agent proposes a merged test that fills the same slot and meets every rule, and the arbiter approves it; until the Memory store and promotion module is in, the generator proposes it and the human reviewer approves it. If no merged test fills a slot as the definition of done nears, the generator writes one through the pipeline for a requirement in that slot. The replaced original stays in the suite as an ordinary test on the legacy list (task 8), removed only under 3.9.3.
   - A slot with no candidate (no existing test fits it, as in a new repository) stays empty and is listed as empty in the catalog. The generator fills it through the pipeline for a requirement in that slot, and the arbiter approves it. Until then, agents work from the core and the filled slots.
   - From 5.1 on, every exemplar carries verified traceability IDs (5.1.4), and its requirement has a test request (5.1.1) and an analysis that counts the exemplar as existing coverage (3.9.1). Exemplars chosen earlier get them when 5.1 is built (deferred to 5.1).
   - The validator passes every exemplar that isn't provisional (deferred to 5.3). At the definition of done, no slot is empty and no exemplar is provisional.
8. **Legacy quarantine:** list low-quality legacy tests in `legacy-tests.txt`, leaving them where they are (the build never moves existing tests, task 2). Agents never use legacy tests as style references.
   - The 4.11 checks, the 5.2 skip checks, and the validator apply to every test outside the legacy list. A legacy test is changed only by replacing it (below), and the replacement meets them, apart from the metadata-only changes triage makes: adding or removing a defect link and description, or a stabilization-ticket key (5.4.3, 5.2.5), and the generator's addition of verified traceability metadata before a report-mode check (5.3.9).
   - The 5.2 diff checks and the removal rule (3.9.3) apply to legacy tests too, so no assertion or test leaves the suite silently.
   - A legacy test that matches a new test on intent (3.9.1) is replaced by it when it carries the same requirement and AC IDs, the same requirement ID and no AC IDs, or no requirement or AC IDs at all: it is removed in the same pull request under 3.9.3, citing the new test. One whose requirement or AC IDs trace it to another requirement or criterion stays, and the analysis records the overlap.
   - Skips already in legacy tests are listed with a removal ticket and burned down, never added to.
   - A test leaves the legacy list in one of two ways, in any repository. By the report-mode check: it passes the check in 5.3.9, at the scope AGENTS.md records (U12). By replacement: its requirement gets a test request (5.1.1), and a new test that meets every rule replaces it as above. A maintenance fix (5.1.7) to a legacy test is such a replacement: the fixed test meets every rule, and one fixing a test with no AC IDs starts from a test request for its requirement (for a test with no requirement ID, the one triage maps it to, an ask where none fits).
   - A legacy test never counts as covering a criterion in the AC coverage ledger (5.1.5).
9. **Rule files.** One short rule file per building-block type, each with a "must contain" list, a "must not contain" list, and one minimal correct example. Every rule carries its rule ID (Terminology).
   - Per-type files: tests (two files: one for UI tests, governing the UI end-to-end and UI component folders; one for every other test-level folder, non-UI end-to-end included), data builders and factories, API clients and setup actions, page or screen objects, custom assertions, fixtures, stubs, flows, infrastructure (governing infra/), and building-block tests (rules/support-tests.md, governing support-tests/).
   - rules/analysis.md governs analysis/ and holds the design rules applied there: 3.2 depth (its minimum-depth table moved whole) with its entry points and uniform factors, 3.3.1–3.3.2 level choice, the 3.5 cases, 3.6 coverage use, 3.7 type verdicts, 3.1.5 baseline discrimination, 3.9.2 cross-suite level decisions, 3.9.4 restated and unmerged coverage, and 3.9.5 manual test cases. The 3.9.1 duplicate search stays in the core.
   - 3.12 splits three ways: the flow rules (3.12.3, 3.12.4) go in `rules/flows.md`, 3.12.6 in the rule file for the other test-level folders, and the rest in the UI tests rule file.
   - rules/ci.md governs the CI configuration and holds the suite-level rules no single test file can break: 3.9.3, 4.8.5, 4.11, and the isolation lanes (task 14).
   - Two shared files: rules/tests-common.md holds the rules for every test and loads with either test rule file and with rules/support-tests.md; rules/support-common.md holds the rules for every building block and loads with any support/ or infra/ rule file.
   - Rule files govern disjoint paths, so they never conflict with each other. Where a mapped folder holds several roles (task 2), a rule file governs by file pattern instead of folder. A rule lives in the narrowest file whose paths it covers, so no two files state it. A rule that binds both tests and building blocks goes in the core when it is relevant to most test tasks; otherwise it is split into a test half and a block half, each its own bullet and ID (as 3.8.1 and 4.7.7 are), placed in rules/tests-common.md and rules/support-common.md.
   - Rule files inherit from the core and never restate it; when one conflicts with the core, the core wins. `AGENTS.md` maps each file to the paths it governs, so an agent loads only the rules for the file it is changing.
   - checklist.md (the Self-review checklist) and violations.md (the violation codes and severities the validator uses, 5.3) sit at the repo root, outside rules/, because they govern no path. Both cite rules by ID and never restate them.
10. **Automatic cleanup.** Every client call that creates data records it, including calls expected to fail, and a fixture deletes the recorded data at teardown with best-effort retries. A client call that changes shared configuration records the prior value, and the fixture restores it. Tests never write teardown code (4.3.1). Data created where no client call records it (an end-to-end test acting through the UI) carries the test's unique prefix from its builder, and the fixture also deletes by that prefix. Cleanup finds entities by a stable identity, so it can never delete data the test didn't create. A scheduled job also deletes prefixed entities older than a retention window, catching data whose cleanup failed.
11. **Honest stubs.** Stubs start from a real response recorded against the service's sandbox or test account using synthetic data only (4.10), refreshed on a schedule by a CI job whose updated recordings go through a pull request and the gates, and checked by contract tests, and override only the fields a test needs. They keep tracking the real contract without calling the real service during a run. Fully static stubs are only for empty or scalar responses. A stubbed state sets every field the consumer depends on (including permissions), and stubs are registered before the call they intercept.
12. **High-risk infrastructure.** List the paths every test depends on (base classes, the HTTP boundary, the cleanup and data-recording mechanism, CI configuration, each gate tool's configuration, and the shared factories and fixtures every test uses) in `AGENTS.md`. Base classes, the HTTP boundary, and the cleanup mechanism live in `infra/`; shared factories and fixtures stay in their `support/` subfolders and rule files and are listed by path. Changing any listed path needs a stated reason, a full-suite run that passes on the change, and the arbiter's approval (Gov.7).
13. **Building-block tests.** The tests each building block needs (L2.3, 4.7.5, 5.1.3) live in `support-tests/`, mirroring `support/` and `infra/`, under their own rule file (rules/support-tests.md). They prove the block's own contract, so they carry no requirement, AC, or test-case IDs and cite no expected-value source (5.1.4 and 3.10.1 don't apply), and they are left out of the traceability report and test-inventory.md. Every other Layer 3 and 4 rule, the 4.11 checks, the 5.2 diff and mutation checks, and the validator apply to them.
14. **Isolation lanes.** A test that can't run in parallel with the suite carries a lane tag, and CI runs each lane in its own stage after the parallel run. Lanes cover at least:
    - response-time tests (3.5.4), alone, on a pinned environment (the same dedicated environment and configuration every run);
    - tests that change shared configuration other tests read (e.g. a tenant-wide setting), run one at a time and always restore the setting through the cleanup fixture (task 10); on a shared environment they also run in their own leased tenant or an isolated environment (task 5), so no other run reads the changed setting;
    - tests that hold a scarce real dependency (a rate-limited external service, a slow shared queue), run with the concurrency that dependency allows.

    AGENTS.md lists each lane, its tag, its environment, and its concurrency. Tests outside every lane must be parallel-safe (4.3.2).

### Acceptance criteria

- [ ] `AGENTS.md` exists and every command in it runs.
- [ ] Each agent tool in use loads AGENTS.md, shown by that tool's list of loaded instruction files or, where it lists none, by its answer to what its project instructions say.
- [ ] The folder structure (or, in an existing repository, the folder map) and the dependency rules are documented and enforced by a lint or architecture check.
- [ ] A seeded pull request that brings a test level into use adds its folder role and an empty exemplar slot (L2.2) (the generator's pull requests deferred to 5.1).
- [ ] No environment-specific values appear in test code (checked by a lint rule).
- [ ] Two agent sessions can run the full suite in parallel without interfering, on isolated environments or through leases on a shared one.
- [ ] A seeded failing test produces its failure artifacts in the expected place, and its result reaches the results store.
- [ ] Exemplars pass when run, each provisional exemplar lists the rules it misses, each empty slot is listed in the catalog, and legacy tests are listed in legacy-tests.txt (exemplars meeting every Layer 3 rule is deferred to Layer 3, passing every Layer 4 check to Layer 4, and the validator passing them to 5.3).
- [ ] Each building-block type has a rule file with must and must-not lists and an example (deferred to Layer 4; Layer 2 creates the skeletons).
- [ ] A test that creates data leaves none behind after a run, with no teardown code in the test, and the scheduled sweep deletes a seeded orphan.
- [ ] Each isolation lane runs in its own CI stage, lane-tagged tests stay out of the parallel run, and AGENTS.md lists each lane (L2.14), so each lane exists before its first test does.
- [ ] High-risk paths are listed in `AGENTS.md` and protected by branch rules that require the arbiter's approval (deferred to Governance).

## Layer 3 — Placing the design rules

Layer 3's rules are 3.1–3.12 in rulebook.md. This step places them in the `AGENTS.md` core and the rule files, as Rules for the split and L2.9 set.

### Acceptance criteria

- [ ] Layer 3's rules relevant to most test tasks are in the `AGENTS.md` core, and the rest are in rule files (analysis-time rules in rules/analysis.md); in an adopted suite, a rule may instead stay at its crosswalked or deviation location (A2, A3).
- [ ] Analysis files record every field 5.1 lists for each acceptance criterion (deferred to 5.1).

Deferred here from earlier layers:

- [ ] Every exemplar that isn't provisional meets every Layer 3 rule, and each provisional one lists the Layer 3 rules it misses (from Layer 2).

## Layer 4 — Placing the authoring rules

Layer 4's rules are 4.1–4.10 in rulebook.md, and its checks are the 4.11 table there. This step places the rules as Layer 3's are placed and puts every 4.11 check in CI.

### Acceptance criteria

- [ ] Every check in 4.11 runs in CI.
- [ ] Seeded violations (a sleep, a literal URL, an inline locator, an empty catch, an over-budget test, an assertion between journey steps, an assertion inside a flow, a comment, a branch in a test body, an over-length test, duplicated test bodies, a bare assertion used as a UI wait) each fail CI; for a check a deviation reconfigures, the seeded violation is one of the local rule (A3).

Deferred here from earlier layers:

- [ ] Every exemplar that isn't provisional passes every check; each provisional one lists the checks it fails (from Layer 2).
- [ ] Every Layer 3 and 4 rule lives in exactly one place: the core, one rule file, or, in an adopted suite, one crosswalked location the validator loads (A2), or, for a deviation, the local rule that replaces it (A3). Every rule in the core and rule files carries its rule ID; checklist.md and violations.md cite IDs that resolve, and neither restates a rule (from How agents consume this spec).
- [ ] The core stays within the core cap and everything else lives in a rule file or, in an adopted suite, at its crosswalked or deviation location (A2, A3) (from How agents consume this spec).
- [ ] Each building-block type has a rule file with must and must-not lists and an example (from Layer 2).
