# Agentic Testing Framework Spec — Profiles and adoption

## Profiles

All profiles begin with strategy.md: TDD for new behavior, atomic ownership at the lowest adequate test level, cheap affected checks at land, and full regression plus bounded mutation at milestones. test-reporting.md is the common reporting contract. Profile selection controls framework machinery, not permission to duplicate runs, rubber-stamp oracle changes, or infer effectiveness from all-green history. Existing repo migrations are recorded in repository-rollout.md.

The spec has one base profile, Lite, and add-on modules that grow it into Full. Lite is the quickstart: it fits a personal project, internal tooling, or any suite one team works with a human reading every pull request. Add a module when the condition that calls for it appears; with every module in, the repository runs Full.

Lite and Full both keep every rule that protects the oracle: what makes a test a valid proof (the Layer 3 and 4 rules behind the validity- and logic-tier checklist rows, and building-block tests, with every 4.11 check in CI) and what stops agents weakening one (5.2, 5.3, and an eval of the validator itself). Both keep the rest of Layers 3 and 4 too; an adopted suite may deviate only from that rest (A3). When agents write the tests, those checks stand in for a human reading the code, whatever the size of the application. The modules add the infrastructure that pays off with scale and autonomy.

Lite also does from day one what is cheap now and costly to retrofit: rule IDs on every rule, area tags on knowledge and memory entries, traceability metadata with the expected-value source on every test, decision records in a fixed format, and the same file names and folder map as Full, apart from the catalog and combined rule files, which the Catalog and per-type rule files module migrates. Adding a module builds new parts and migrates the rest mechanically.

### Choosing

Start with Lite when all of these hold. Otherwise start with Lite plus the modules the unmet condition calls for. Record the profile, the modules chosen, and the reason in AGENTS.md.

| Lite condition | When it stops holding, add |
| --- | --- |
| A human reads every pull request, including its claims report, before it merges | Arbiter and decision log; Agent evals |
| One team and one agent pipeline work the suite | Memory store and promotion; Catalog and per-type rule files; Full knowledge |
| The product is not regulated or audited (U7) | Regulated, with the modules it requires |
| The same review correction does not recur across three pull requests in memory/review-feedback.md (humans may set another count) | Memory store and promotion |

The generator checks the recurring-correction condition in every pull request it opens and reports the result in the pull request description, raising an ask naming the module when it stops holding. Agents can't observe the other three conditions, so a human records in AGENTS.md when one changes, and the generator raises the ask at its next pull request. At the start, the building agent asks and a human records all three (How to use step 2). Evidence an agent finds in the repository about one (an audit integration, a second team's tests) goes into an ask, never into the profile directly; until the answer is recorded, work that depends on the condition waits (for Regulated, Layer 5, L0.3).

### What Lite builds

| Part | In Lite |
| --- | --- |
| Core principle, Layer 0 | Kept; strategy.md may be a few lines. L0.3 applies only with the Regulated module. |
| Layer 1 | knowledge/sources.md (L1.4), business-rules.md, known-behavior.md, and test-data-profiles.md (L1.1), with UNVERIFIED marking (L1.2) and area tags (L1.3). domain-model.md, roles-and-workflows.md, and system-map.md come with the Full knowledge module, and test-inventory.md with the Traceability module. |
| Layer 2 | Kept, with two reductions. The catalog (L2.3) is a Building blocks section of AGENTS.md, exemplars included. Rule files (L2.9) may be fewer: the two test rule files, rules/tests-common.md, rules/support-tests.md, rules/analysis.md, and rules/ci.md stay as L2.9 sets them, and the support/ and infra/ types may share one or more combined files with rules/support-common.md folded in; each stays within the rule-file cap and is mapped to the paths it governs. L2.14 comes in once any test needs a lane. |
| Thin slice | Once after Layer 2, once after Layer 5, and again whenever the model or the agent instructions change. |
| Layers 3 and 4 | Kept whole, including every 4.11 check in CI. |
| 5.0 | Three roles: generator, validator, and triage, each with its agents/ file and its governance.md entry. |
| 5.1–5.4 | Kept, without the adversarial agent (5.3.5). |
| 5.5 | The validator eval only: the known-bad variants from 5.5.1, scored for the validator's recall (5.5.2) on every trigger in 5.5.3, smoke and full, with its baseline committed. The core-rule removal test in How agents consume this spec needs generator evals, so until the Agent evals module is in, a rule leaves the core only by a human decision. |
| 5.6 | The claims report (5.6.5) and the pull request template (5.6.7), which carries the provenance (5.6.3). Each warning from a gate run outside a pull request (such as the nightly validator eval) becomes an ask for the human reviewer. The rest comes with the Traceability module. |
| Memory | memory/ lives on a dedicated branch built as the append-only store mechanism sets (Gov.7), minus the append-only check, written directly, and only, by the recording roles' tokens and humans recording validator overrides (5.3.3), so no pull request is involved (Mem.1–Mem.3, Mem.5). The append-only check, promotion (Mem.4), and hygiene (Mem.6) come with the Memory store and promotion module; until then a human promotes a lesson by hand. |
| Governance | governance.md holds each role's boundaries (Gov.1) and the protected tests (at least the exemplars). Kept: Gov.3, Gov.4 (CI run logs carrying the provenance serve as the audit trail), Gov.5, Gov.6, Gov.8 (a registry it builds goes on the branch Reading the spec in Lite sets), and from Gov.2 the agent permission settings, scoped tokens per role, network allowlists, and branch protection requiring a human approval on every pull request. From Gov.7, Lite keeps the source authority order, what each level may decide, and the decision kinds, with mechanical decisions logged as decision records in the pull request; the governance.md entries and agents/ files carry these under Gov.7. The arbiter, shadow mode, decision log, grill sessions, and the always-human list (Gov.7) come with the Arbiter and decision log module. |
| Self-review checklist | Kept whole. |

### Reading the spec in Lite

Until the module that provides it is in (built and meeting its acceptance criteria, not only recorded as chosen), read these terms as follows. This holds for any target profile: a repository adding modules one at a time, or adopting toward Full, reads each term this way until its module is in.

| The spec says | In Lite |
| --- | --- |
| the arbiter, or an arbiter review | the human reviewer of the pull request |
| an ask | an issue in the tracker, assigned to the human reviewer. Its answer is written into its source through a pull request the human approves, or through the source's own change process, as Gov.7 sets for grill sessions. |
| a grill session, or building a source through grill sessions | the human answering open asks in the tracker, each answer written into its source as the ask row sets |
| `arbiter/<request>.json`, or the arbiter's findings on the Analysis rows | the human reviewer's review on the pull request; a Chk.1 finding there blocks merge, as an S1 does |
| a decisions/ entry | a decision record in the pull request description, in the template's fixed format (5.6.7), until the arbiter's status check first runs; from then on, a decisions/ entry (How to use step 10) |
| a decision made outside a pull request (a rubric risk level, 5.1.1; a product_bug's expected value on the main branch, 5.4.3) | a decision record the human writes into the test request or the triage record, in the same format |
| catalog.md, or a catalog entry | the Building blocks section of AGENTS.md |
| test-inventory.md | a direct search of the test suites (3.9.1), until the Traceability module generates the inventory |
| a U9 fallback registry Gov.8 builds, on the append-only store mechanism (Gov.7) | a registry on its own branch, built as the append-only store mechanism sets (Gov.7), minus the append-only check, that only the issuing script's token may write |
| the workflows an analysis cites (Chk.1, the Layer 1 spot check) | not applicable until the Full knowledge module adds roles-and-workflows.md |

### Lite acceptance and definition of done

Each step checks the acceptance criteria of the parts Lite builds, read through the table above. Criteria that span Lite and a module read as follows:

- Layer 1, "All eight files exist": the four Lite files exist, plus the files of each chosen module (Full knowledge, Traceability).
- Layer 2, "Each building-block type has a rule file": every building-block type in use is covered by exactly one rule file.
- Governance: the criteria on governance.md existing and being referenced, protected tests, forbidden environments, the audit log, the kill switch and rollback, the fallback ID source, mechanical decisions logged without an ask, every logged decision marked mechanical or citing its sources or criteria (read against the decision records in pull requests, test requests, and triage records), and lowering a severity apply. The criterion on a question no source answers and a conflict between two specs applies with each ask read as a tracker issue and the logged decision as a decision record. The criterion on high-risk-path and building-block pull requests, and the deferred high-risk-path criterion, read as branch protection requiring a human approval on those pull requests. The criteria on backfill, shadow mode, and change-controlled answers come with the Arbiter and decision log module.
- Memory: the criteria on a proposed promotion pull request and on evals after a promotion come with the Memory store and promotion module.
- 5.0, "a file for every required role" and the rule-carrying criterion: they cover the roles the profile builds (in Lite, the generator, validator, and triage). The arbiter's file comes with the Arbiter and decision log module, and the promotion role's with Memory store and promotion.
- A criterion deferred to a part Lite doesn't build waits for the module that builds it.

**Lite definition of done:** every Lite acceptance criterion is checked, and in an adopted suite every Adoption acceptance criterion too; the `ci-selftest/` suite passes; the validator eval baseline is committed; no exemplar slot is empty or provisional (the generator fills each slot, L2.7, and the human reviewer approves it); the thin slice's last rerun has no open misfit; and a human has signed off on a full end-to-end run for at least one real requirement.

### Lite build order (quickstart)

The Lite build order is the In Lite column of the build order table (build.md): the Full order, each step reduced to what Lite builds, with Memory's Lite part moved into Layer 5's step.

### Stepping up: add-on modules

Each module can be added on its own, except where it names a requirement.

| Module | Adds | Reuses from Lite | Migration |
| --- | --- | --- | --- |
| Arbiter and decision log | The arbiter, shadow mode, decisions/, grill sessions, and the always-human list (Gov.7); the rest of Gov.2: the arbiter's status check, code-owner rules on the gate files, a human on loosening violations.md, checklist.md, the gate-thresholds file, this spec, or any gate tool's configuration, the arbiter's review of the core and rules/, and append-only enforcement on decisions/; the arbiter's agents/ file | Decision records in pull requests, test requests, and triage records, and validator overrides in memory/rejections.md; the U9 registry branch, if Gov.8 built one | Add the append-only check to the U9 registry branch, if Gov.8 built one (Gov.8). Put the always-human list and the Gov.2 rules in place, and once the arbiter's status check first runs, backfill the records into decisions/ (How to use step 10). Then replace Lite's human approval on every pull request with those rules: a human approves what is always human and every kind still in shadow mode, and the arbiter holds each kind once it is granted. |
| Agent evals | The rest of 5.5: generator and triage cases, and arbiter cases once Arbiter and decision log is in | The validator's known-bad set; merged pull requests and their review comments | Mine golden cases from that history (5.5.1) and commit the baseline |
| Memory store and promotion | Mem.1's append-only content check, promotion (Mem.4), hygiene (Mem.6), the promotion agent's file | The memory branch with its write restrictions, its entries, and their tags | Add the append-only check to the memory branch |
| Catalog and per-type rule files | catalog.md (L2.3); one rule file per type plus the shared files (L2.9) | The Building blocks section; the rule ID on every rule | Move the section into catalog.md; split rule files by moving rules with their IDs |
| Full knowledge | domain-model.md, roles-and-workflows.md, and system-map.md (L1.1) | sources.md and the area tags | Write the files from registered sources |
| Traceability | The traceability report and test-inventory.md, generated by one command (5.6.1); pipeline metrics (5.6.2); source-change tracking (5.6.6) | The metadata and expected-value source on every test | Generate the report and the inventory, and enable the source-change job |
| Regulated | L0.3, formal verification (5.6.4), a durable audit trail (Gov.4) in place of expiring CI logs, and the decisions strategy.md reserves for a human (U7) added to the always-human list | — | Requires Arbiter and decision log, Agent evals, and Traceability. Record L0.3 before adding it. |
| Adversarial agent | 5.3.5 | — | Optional |

When every module except the optional one is in, the repository runs Full, and every acceptance criterion applies.

## Adopting into an existing suite

Use this path when the repository already has tests and agentic tooling: rule files, prompts or skills that write or review tests, review gates, or a pipeline (U12). It replaces building with mapping. Existing parts that meet a spec rule stay canonical, and only the gaps get built, so no rule ends up stated twice. The profile choice (Profiles) still applies; it decides which parts the map must cover.

### A1. Conformance map

Write `docs/adoption.md` and point to it from AGENTS.md. It holds one row per part of the chosen profile:

| Spec part | Existing equivalent | Status | Action |
| --- | --- | --- | --- |
| A rule ID or section | The file and line, gate configuration, skill, or human step that does it | equivalent, partial, missing, or conflict | Crosswalk, gap, or decision (A2–A6) |

Each row cites evidence that can be opened: a file and line, a gate's configuration, a CI run. A description of what a tool does, or a recollection of it, doesn't count. Where the evidence can't be found, the row is missing.

Classifying a row as equivalent or partial is a review when its spec part protects the oracle (the parts A3 lists): a decision record by a human, or the arbiter's review once that module is in (Gov.7). An agent may classify the other rows, citing its evidence.

### A2. Crosswalk for equivalent rules

An existing rule that states a spec rule stays canonical where it is. The crosswalk in docs/adoption.md gives, for each such spec rule ID, the existing rule's location and its local violation code, if it has one; the rule carries its spec ID through that entry (Terminology). checklist.md and violations.md are created with the map, from the Self-review checklist (How to use step 7), with each existing local violation code recorded beside its spec code; they, and the agents/ files, cite the spec ID. The validator's bundle (5.3.1), and each agents/ file that cites a crosswalked rule, include docs/adoption.md and the crosswalked rule's text, so every crosswalked rule is graded rather than skipped.

One exception: an existing always-loaded instruction file counts as the core. Its test rules move into AGENTS.md's core, written with their spec IDs; they count toward the core cap, and any overflow is a gap that moves into rule files. Its other rules (build, style, tooling) stay where they are, and the tool-specific file imports AGENTS.md (L2.1), so every tool reads one core.

Rules that live outside the repository, such as a shared rules repository, are referenced from AGENTS.md at a pinned version, and the validator loads them at that version. Moving the pin is a change to agent instructions: it triggers the evals the profile runs (5.5), needs the approval Gov.1 sets for instruction changes, and its pull request shows the rule diff between the old and new pins.

### A3. Conflicts

A conflict is an existing rule or practice that contradicts a spec rule. Each gets one decision, written as a decision record (5.6.7) by a human:

- **Adopt:** the spec rule replaces the local one. Either the local text is removed and the spec rule is placed where L2.9 puts it, or the local text is rewritten to the spec rule in place with a crosswalk entry (A2), so the rule still lives in one place. Tests that change because of it go through the 5.2 gates.
- **Keep as a deviation:** the local rule stays, with its reason. AGENTS.md lists every deviation, and the validator grades against the local rule. docs/adoption.md records each deviated rule's spec ID beside the local rule's location, so a citation of that ID resolves there, as it does through a crosswalk entry (A2). A 4.11 check that enforces the spec rule keeps running in CI, reconfigured to enforce the local rule (below), and its seeded violation and ci-selftest/ example are rewritten to violate the local rule in the same pull request.
- **Merge:** one rule that satisfies both, canonical in the local file, with a crosswalk entry.

An adopt or merge decision changes the local rule's text in the pull request that records the decision. A rule outside the repository changes when a pin move brings in the changed text (A2); until then, docs/adoption.md quotes the superseded text beside the decision, the AGENTS.md reference to the pinned rules lists each superseded rule with its replacement, and every agent and the validator read that text as replaced. A local check or scanner that enforces the superseded text, or a 4.11 check a deviation reconfigures, is changed in the same pull request as the decision; when the change stops enforcing something, it is a loosening, and Gov.7's before-and-after results apply.

Deviations are allowed only outside the parts that protect the oracle. No deviation touches a row in the validity or logic tier of the Self-review checklist, a rule such a row cites, building-block tests (4.7.5, L2.13), 5.2 (role separation, 5.2.1, included), 5.3, or the validator eval, and no deviation removes a 4.11 check from CI (Profiles). A conflict there is resolved by adopting or merging. Rules cited only by structure- and syntax-tier rows, such as where constants other than expected values live (4.4.6) or how journeys are composed, may deviate.

### A4. Existing agents and roles

Map each existing agent, skill, prompt, or human step to the role in 5.0 it performs, by what it does rather than what it is called. A role's required properties are the rules its agents/ file carries under 5.0 (the L, Layer 5, Memory, and Governance rules that name it) and the acceptance criteria of its section; for the validator, that includes a logged input bundle that provably excludes the generator's context (5.3).

An existing prompt that lives in the repository becomes the role's agents/ file in place, gaining 5.0's fields (trigger, inputs, outputs, version, governance entry). One outside the repository is pointed to from an agents/ file at a pinned version. A role a human performs stays human until the profile's modules hand it to an agent. Each property that fails is a gap in the map.

### A5. Existing tests and the ratchet

- Existing tests start on the legacy list (L2.8), so none counts as coverage or serves as a style reference until it has been checked.
- A test leaves the list by passing the report-mode check (5.3.9). The check applies in any repository, adopted or not (L2.8). Humans choose its scope (U12) and record it in AGENTS.md: a full pass over the suite, run in batches, highest-risk areas first, where the project has the compute for it; or an incremental pass that checks only legacy tests in areas with active work, leaving the rest on the list until their requirements come up. Humans may widen an incremental pass to a full one at any time.
- Before the generator replaces a legacy test that matches on intent (3.9.1), it runs that test's report-mode check (5.3.9). A test that passes leaves the list and counts as coverage instead of being replaced.
- Run each 4.11 check across the suite in report mode, and commit each check's set of violating locations as its baseline in the gate-thresholds file. CI fails on any violation not in its baseline. A change that removes a violation removes its entry in the same pull request; adding an entry loosens a gate, which is always human (Gov.7).
- Exemplars are chosen from tests that have left the list (U4), provisional where none meets every rule (L2.7). A slot with no candidate stays empty until the generator fills it (L2.7).

### A6. Close the gaps

Close the map's missing and partial rows in this order, one gap per pull request:

1. Boundaries for the agents already running: Gov.1, Gov.3, agent permission settings and scoped tokens per role (Gov.2), the kill switch and rollback (Gov.5), and the U9 fallback ID source (Gov.8).
2. Oracle protection: the traceability metadata mechanism (5.1.4), which names each test's baseline for the baseline runs; the 5.2 gates (role separation, diff checks, the proof mechanism for the suite type, no disabling, the removal rule); and every 4.11 check in CI against its A5 baseline.
3. The test request template and its schema (5.1.1), which the validator, its eval cases, and the claims report read with the group 2 metadata; then validator independence (5.3) and the validator eval (5.5). Until Layer 0 and L2.2 close in group 5, the golden set needs one case per test level the suite already has, and the per-priority minimum (5.5.1) applies once Layer 0 records priorities. When adopting, 5.3's end-to-end pipeline criterion and its legacy-metadata criterion wait for group 5, which builds generation and triage. Of 5.1's criteria, including those deferred to it, the traceability-metadata script gates group 2 and the risk level on every test request gates group 3; the rest wait for group 5 too.
4. The claims report and the pull request template (5.6.5, 5.6.7).
5. The rest of the chosen profile, in the order its build order sets; then the A5 legacy pass, which needs the validator, the claims report, ID verification (5.1.6), and triage (5.4).
6. Modules, as their conditions appear (Profiles).

Run the thin slice after each group of gaps closes. Its misfits are resolved as How to use step 6 sets. It may also run before the first group closes, to size the gaps. A finding the slice's tests can't avoid until an open gap closes (e.g. no knowledge/ or memory/ to cite for Chk.1, no home for building-block tests for Chk.19, no proof mechanism for Chk.21) is reported as that gap, citing the map row, and doesn't block the slice's merge; a rule the existing suite lacks but the slice's tests can still follow stays a defect in them.

### Adoption acceptance

- [ ] docs/adoption.md covers every part of the chosen profile; each row cites evidence that can be opened, and each equivalent or partial classification of a part that protects the oracle has a decision record.
- [ ] Every equivalent rule has a crosswalk entry that resolves to a location, at a pinned version for rules outside the repository, and the validator's bundle loads it.
- [ ] Every conflict has a recorded decision, and no deviation touches the parts A3 protects.
- [ ] Every role the chosen profile builds has an owner, and each required property passes or is a gap with a tracking key.
- [ ] Every 4.11 check runs in CI against a committed baseline of violating locations, and a seeded new violation fails.
- [ ] Every existing test is on the legacy list or has passed the report-mode check (5.3.9).
- [ ] The thin slice ran after each group of gaps.

Once every gap for the chosen profile is closed, that profile's acceptance criteria and definition of done apply, and Adoption acceptance stays part of that definition of done.
