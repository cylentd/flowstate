# Agentic Testing Framework Spec — Build procedure

## How to use this spec

Read strategy.md before choosing a build step. Preserve the TDD-first authoring loop and define cheap, milestone and reporting adapters before calling the framework adopted. The source spec is not proof that a repository has implemented those adapters; record gaps in repository-rollout.md.

**For the building agent (the agent building this framework):** follow this protocol.

1. Before anything else, commit this spec's seven files (README.md lists them) to the repository together, in one folder (e.g. docs/testing-spec/). They are the canonical text every rule ID resolves to, and Memory promotions edit them there.
2. Inspect the repository: languages, test frameworks, build tool, CI, the existing test layout, and the environment model (U11). Record what you find in a new `AGENTS.md`, with the profile and its reason, after asking a human the Choosing conditions agents can't observe (Profiles). Layers 0 and 1 add pointers to it; Layer 2 completes it.
3. In an existing repository, Layer 2 maps instead of creating (L2.2): after writing the legacy list (L2.8), it records which existing folders and files play each role this spec names. Never move existing tests as part of the build. If the repository already has test rules or agentic tooling (U12), follow Adopting into an existing suite instead of building those parts: its A6 order replaces the build order in step 5, and its acceptance replaces step 8's per-layer gate until every gap is closed.
4. Skim the whole spec once for its structure. Then work one step per session; for Layer 2, one build task per session, and for Layer 5, one numbered section (e.g. 5.3).
5. Build in the order of the table below, reading its In Lite column for the Lite profile; when adopting, in the A6 order. A module added later follows its migration in Profiles. Governance comes before Layer 5 so no agent runs the pipeline unattended outside its boundaries; this spec presents it last because it governs every layer.
6. Run the thin slice (below) as soon as Layer 2 is done, and rerun it at the end of every later step (Lite: as Profiles sets). Its misfits are resolved before the next step starts (below).
7. While building Layer 2, apply How agents consume this spec. Layer 2 creates these as skeletons: AGENTS.md (from the Draft core), the rule files (each with the paths it governs and empty must and must-not lists), checklist.md, and violations.md (both from the Self-review checklist; you may split a code into finer ones but never lower a severity without human approval). Check How agents consume this spec's acceptance criteria with Layer 2's, except those marked deferred. Layers 3 and 4 then place their rules, using Rules for the split and L2.9 to decide where each goes. 5.2 and 5.3 add the violation codes they need.
8. Each layer ends with acceptance criteria. Don't start the next step until every criterion passes, except criteria marked deferred: those depend on a later layer and are listed there under Deferred here from earlier layers. When adopting, each A6 group is gated instead on the acceptance criteria of the spec parts it closes, plus the Adoption acceptance criteria those parts touch.
9. The parts of a step that depend on a later layer wait for it, and the rest of the step proceeds: in Layers 2–4, the parts that read or write governance.md; in Layers 2–5, the parts that read or write memory/ (in Full, analyses skip memory retrieval, and Chk.1's memory clause doesn't apply, until Memory is built). Core rules that depend on 5.1 (analysis files, traceability IDs) bind from 5.1 on, and earlier work is brought into line there, apart from tests on the legacy list, which change only as L2.8 allows.
10. Until the arbiter's status check first runs (Gov.2), a human makes the decisions this spec gives the arbiter, and agents make their mechanical decisions; each is recorded as a decision record in the 5.6.7 format, in the pull request that applies it or, for a decision made outside one, in the test request or triage record (a human's validator override goes in memory/rejections.md once memory/ exists, 5.3.3). Governance backfills them all into decisions/. From then on, shadow mode logs the arbiter's and the human's decisions directly (Gov.7).
11. If you need information marked ASK, or a gate-thresholds value with no default in this spec that humans haven't set (L2.1), and can't find it in the repo, stop and ask.
12. Keep BUILD-STATUS.md at the repo root current in every pull request: the step in progress, the criteria now met, each open deferred criterion with the step that closes it, and the thin slice's open misfits. A new session reads it first.

### Build order at a glance

Each step starts only when the previous step's acceptance criteria pass, except those marked deferred. The Also load column names the sections a step needs beyond its own (Read every session). The In Lite column is the Lite profile's build order: each step builds only what What Lite builds (Profiles) keeps.

| Step | Builds | Stand-ins until a later step exists | Also load | In Lite |
| --- | --- | --- | --- | --- |
| 1 · Layer 0 | strategy.md and vision.md, written by humans directly; the evidence decision if the product is regulated (L0.3) | Grill sessions start once Governance exists | None | Layer 0 and the AGENTS.md skeleton: the stack, the profile, a few lines of strategy, and the Unknowns answered |
| 2 · Layer 1 | knowledge/, eight files | A human does the arbiter's source checks | Decision rules (rulebook.md), for the authority levels L1.4 records | The four Lite knowledge files |
| 3 · Layer 2 | AGENTS.md completed, folder map, catalog, skeleton and shared rule files, checklist.md, violations.md, exemplars | A human gives the arbiter's approvals; the validator's pass on exemplars is deferred to 5.3 | Layers 3 and 4 and the Self-review checklist (rulebook.md), for the checklist.md and violations.md skeletons and each provisional exemplar's missed rules; 5.4.4 and 5.5.1 (pipeline.md), for the threshold defaults L2.1 lists | With the Lite reductions |
| 4 · Thin slice | One real requirement through a minimal pipeline (Thin slice); rerun at the end of every later step | A human holds every arbiter and governance role and merges | None | The same; it reruns as What Lite builds sets |
| 5 · Layer 3 | Design rules placed in the core and rule files | None | L2.9 (foundation.md) | The same |
| 6 · Layer 4 | Authoring rules and the 4.11 checks; closes the How agents consume this spec criteria except the evals one (5.5) | None | L2.9 (foundation.md); 5.2.5 (pipeline.md), for the 4.11 skip check's exemptions | The same |
| 7 · Governance | governance.md, enforcement, decisions/, the arbiter's instruction file, shadow mode, the U9 fallback ID source if one is recorded | A human makes each kind of decision until the arbiter earns it in shadow mode (Gov.7) | 5.0, 5.1.2, and 5.3.2 (pipeline.md), for the arbiter's agents/ file and its records | Lite Governance, including the fallback ID source if U9 records one (Gov.8) |
| 8 · Layer 5 | agents/, then 5.1 to 5.6 in order; starts only once L0.3 is recorded, if the product is regulated | Memory reads and writes wait for step 9 (How to use step 9) | For 5.0, every L, Mem, and Gov rule that names a pipeline role (foundation.md, memory-governance.md) | The memory branch, recording, and retrieval (Mem.1–Mem.3, Mem.5) first, so analyses can read it; then the three roles, 5.1–5.4 (Mem.5's regression tests start once they exist), the validator eval, and the claims report and pull request template |
| 9 · Memory | memory/, recording, retrieval, promotion, hygiene | None | Gov.7's decision log (memory-governance.md), for the append-only store mechanism | Built in step 8; promotion (Mem.4) and hygiene (Mem.6) come with the Memory store and promotion module |

### Thin slice

Before the layers harden, prove the pipeline's shape on one real requirement:

- The building agent works interactively, in a local or sandbox environment, and writes an analysis and tests for the requirement from the draft core and whichever exemplar slots are filled (L2.7).
- A reviewer in a fresh session that never saw the authoring checks them against the draft checklist.md.
- CI runs the build, the tests, and whatever lint exists.
- A human makes every arbiter and governance decision, approves every write outside the test folders, and merges.

Each rerun takes a new real requirement, so no run repeats an earlier run's work. Tests a thin-slice run merges go on the legacy list (L2.8), whichever step the run follows, and leave it as L2.8 sets: by the report-mode check (5.3.9) once 5.2 to 5.4 and the claims report (5.6.5) are built, or by replacement once 5.1 is.

The thin slice adds no acceptance criteria of its own. Its output is the list of misfits in BUILD-STATUS.md: rules the repository can't meet, capabilities the spec assumes and the stack lacks, and checks that cost more than they return, each with its evidence. Before the next step starts, each misfit is either fixed in the spec's committed copy, and in the rule's placed text once it has one (Terminology), through a pull request a human approves, or scoped out under Building-agent rule 3.

### Read every session

Whatever step you are on, load BUILD-STATUS.md, README.md, this file, and Profiles (profiles.md), with Adopting into an existing suite when it applies and How agents consume this spec when the step places or moves rules, along with that step's section (for Layers 3 and 4, their rules in rulebook.md too) and the sections its Also load column names. Load Gov.7 in full, with its decision rules in rulebook.md, only when the step makes, records, or enforces a decision.

## Building-agent rules and definition of done

### Rules for the building agent

The core principle, the `AGENTS.md` core, and Governance bind you too. Beyond them:

1. Prefer small pull requests, one layer or sub-task each, listing which acceptance criteria are now met.
2. Every seeded bad example used to verify a check goes in `ci-selftest/` and runs in CI, so the checks stay verified. The suite is excluded from normal lint and test runs and runs in expect-failure mode: each seeded example must fail its target check, and the suite fails if one passes.
3. If part of a layer doesn't apply (e.g. no UI), say so in the pull request and in BUILD-STATUS.md, and skip only that part.

### Definition of done

- All applicable acceptance criteria in How agents consume this spec, Layers 0–5, and both cross-cutting layers are checked, and, in an adopted suite, Adoption acceptance.
- The `ci-selftest/` suite passes, and the eval baseline is committed.
- No exemplar slot is empty or provisional (L2.7).
- The thin slice's last rerun has no open misfit; each misfit it found is fixed in the spec or recorded as a scoped-out part (Building-agent rule 3).
- The memory loop has recorded entries and produced at least one reviewed promotion proposal.
- A human has signed off on a full end-to-end run for at least one real requirement.
