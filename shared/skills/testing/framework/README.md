# Agentic Testing Framework Spec — Generic (Any Stack)

Draft 0.4 · October 8, 2026 · Author: Owner Luu

This spec tells a coding agent how to build an agentic test framework in any codebase: a human strategy layer (Layer 0), five agent layers built in order (Layers 1–5), and two cross-cutting layers.

## At a glance

```text
┌─ Governance: what agents may touch, who approves ─────────────────┐
│                                                                   │
│   Layer 0  Strategy and vision            (humans)                │
│      │                                                            │
│      ▼                                                            │
│   Layer 1  Domain knowledge      ◄──┐                             │
│   Layer 2  Architecture          ◄──┤                             │
│   Layer 3  Test design           ◄──┤ promotions (reviewed)       │
│   Layer 4  Test authoring        ◄──┤                             │
│      │                              │                             │
│      ▼                              │                             │
│   Layer 5  Pipeline ──results──► Memory                           │
│                                                                   │
│   Arbiter: decides from cited sources; asks a human when          │
│   sources disagree or run out                                     │
└───────────────────────────────────────────────────────────────────┘
```

Humans set strategy; agents work down through the five layers. Pipeline results feed memory, which updates domain knowledge (Layer 1) and the architecture, design, and authoring rules (Layers 2–4). Governance bounds everything the agents do. The arbiter decides from cited sources and asks a human when they disagree or run out, and it earns each kind of authority in shadow mode before it holds it (Gov.7).

## Parts

*This spec* means the files below together. Read strategy.md first for TDD order, test ownership and execution cadence; test-reporting.md defines the evidence contract and repository-rollout.md records adoption gaps. A section named without its file is found through this table, and every rule ID resolves to the one file that defines it.

| File | Job | Sections |
| --- | --- | --- |
| strategy.md | TDD-first policy shared across repositories | Authoring order, test levels, cadence, budgets, protected expectations |
| POM.md | Page object model for tests that drive a UI | Component, page and application composition; setup, operations and assertions |
| test-reporting.md | Evidence collected without extra test executions | Run receipts, reliability, effectiveness, review report |
| repository-rollout.md | Existing repo commands and migration gaps | Land adapters, local commands, upstream boundaries |
| README.md | What the framework is and the terms every part uses | At a glance, Parts, Scope, Terminology, Key terms, Core principle, What each layer answers, Unknowns |
| build.md | The build procedure | How to use this spec (the protocol, Build order at a glance with its Lite column, Thin slice, Read every session), Building-agent rules and definition of done |
| profiles.md | Which parts a repository builds | Profiles (Lite and the add-on modules), Adopting into an existing suite (A1–A6) |
| foundation.md | What the agents build on | How agents consume this spec, Layers 0–2, and the build steps of Layers 3 and 4 |
| rulebook.md | The rules a test, and a decision, is graded against | Layer 3 and 4 rules (3.1–4.11), the decision rules (Gov.7), the Self-review checklist |
| pipeline.md | How tests are generated, proven, and maintained | Layer 5 (5.0–5.6) |
| memory-governance.md | Learning and agent boundaries | Memory and learning, Governance and agent boundaries |

The building agent reads strategy.md, then build.md. Existing adoption maps retain their rule IDs; execution cadence now follows strategy.md.

## Scope

Any application type (web, mobile, API and services, desktop, data pipelines) and any language. Where tooling differs by stack, this spec names the capability needed and gives example tools; pick what fits and record the choice in `AGENTS.md`.

## Terminology

*Layer* means one of the six numbered layers (0–5) or one of the two cross-cutting layers, Memory and Governance. Unit, integration, API, contract, and end-to-end are *test levels*. The *building agent* builds this framework; the *implementing agent* writes product code. The pipeline roles are defined in 5.0 and summarized in Key terms. Wherever this spec gives the arbiter a decision or approval, a human makes it until the arbiter earns that kind in shadow mode (Gov.7), and outright until the arbiter's status check first runs (How to use step 10).

**Rule IDs.** Every rule carries a written ID, and every citation uses it.

- In Layers 3 and 4, the ID opens the rule's bullet: [3.4.1] is the first rule of 3.4. A section's lead text, tables, and standalone paragraphs form its 0 part ([3.8.0] is the single-verification rule and its table; the paragraph between [3.1.2] and [3.1.3] belongs to [3.1.0]). The 0 part moves as one unit, so a rule that may need to live somewhere else is written as its own bullet. Nested items belong to their parent's ID. Acceptance criteria are not rules.
- Build tasks use their written number: L0.1, L1.1, and L2.1 for those layers' tasks; 5.1.1 for Layer 5 items; Mem.1 and Gov.1 for the cross-cutting layers. Self-review checklist rows are Chk.1 onward, numbered in the checklist's # column.
- A citation names a rule ([3.4.1]), a range (4.3.1–4.3.4: every rule in it), or a section (3.4: every rule in it).
- IDs are permanent. A new Layer 3 or 4 rule takes the next unused number in its section, wherever it is placed. A new build task or numbered item is appended at the end of its list, so its written number always matches its rendered position. A removed rule stays in place marked Retired, so its number is never reused.
- Each rule has one canonical statement, in its numbered section. A mention elsewhere, for context or in a summary table such as 3.11 or 4.11, cites it and is a pointer, not a second rule. If two sections state a rule without citing each other, the Layer 3 or 4 section is canonical; between two Layer 3 or 4 sections, the lower-numbered one is.
- A rule keeps its ID when the building agent moves it into the core or a rule file, so checklist.md, violations.md, and the validator resolve every pointer without loading this spec.
- Once a rule is placed, agents and the validator follow its placed text: its text in the core or a rule file, and every copy an agents/ file carries (5.0). Any change to a placed rule edits every placed copy and the spec's committed copy in the same pull request, so no copy drifts.
- In an adopted suite, a rule whose canonical statement stays in an existing file carries its ID through the crosswalk entry instead (Adopting into an existing suite, A2), and a deviated rule through its docs/adoption.md record (A3).

## Key terms

| Term | Meaning |
| --- | --- |
| Generator | Writes the analysis and the tests (5.1), and fixes for test_bug and flaky failures (5.4) |
| Validator | Fresh-context agent that grades every generated test (5.3) |
| Triage | Classifies every failure and routes it (5.4) |
| Arbiter | Fresh-context role that decides from cited sources, performs reviews, and turns open questions into asks (Gov.7) |
| Promotion agent | Proposes turning recurring lessons into permanent rules or knowledge (Mem.4) |
| Mechanical decision | Changes nothing a test asserts or what is in scope; the deciding agent makes and logs it (Gov.7) |
| Grounded decision | Every fact it needs traces to a source allowed to decide it, with no contradiction; the arbiter decides it (Gov.7) |
| Open question | Sources disagree or run out; it becomes an ask (Gov.7) |
| Review | Approving a change against cited criteria and gate evidence (Gov.7) |
| Ask | A question for a human; only the work that depends on it waits (Gov.6, Gov.7) |
| Grill session | A batch of asks put to a human, with the answers written back into their sources (Gov.7) |
| Shadow mode | The arbiter records its decision, a human makes the binding one independently, and agreement is measured until the arbiter earns that kind of decision (Gov.7) |
| Known-defect test | Pinned to the spec, failing red against a linked open defect; it runs and reports without blocking unrelated merges (3.10.4, 5.2.5) |
| Building block | Reusable support code: builders, clients, page objects, assertions, fixtures, stubs, flows (L2.3) |
| Isolation lane | A CI stage for tests that can't run in parallel with the suite (L2.14) |

## Core principle

**Agents author tests; execution stays deterministic.** No LLM call runs during a regression or release-gating test run, except product evals for LLM-powered features (5.5). Agents generate, review, triage, and maintain tests. Every change they make to tests, product code, or permanent context goes through a pull request that merges only when every gate passes, with humans deciding what Governance reserves for them and every kind of decision the arbiter hasn't yet earned (Gov.7); appending entries to the memory and decision logs and to the U9 fallback ID source, which live outside the protected branch (Gov.7, Gov.8), is the only exception.

## What each layer answers

| Layer | Question it answers | Owner |
| --- | --- | --- |
| 0 · Strategy | What should we test, and why? | Humans |
| 1 · Domain knowledge | What does the product do? | Agents draft and read; the arbiter confirms against sources |
| 2 · Architecture | Where do tests live, and what are they built on? | Agents build; gates and the arbiter approve |
| 3 · Test design | What does a good test look like? | Agents apply |
| 4 · Test authoring | How is the test code written? | Agents apply; CI enforces |
| 5 · Pipeline | How are tests generated, proven, and maintained? | Agents run; CI gates |
| Memory and learning | What have we learned from past runs? | Agents record; the arbiter approves promotions |
| Governance | What may agents touch, and who approves? | Humans set; tooling enforces |

## Unknowns (ASK if not detectable from the repo)

| ID | Question | Needed in |
| --- | --- | --- |
| U1 | Languages, test frameworks per test level, build tool | Layer 2 |
| U2 | CI system | Layer 2 |
| U3 | Where requirements or user stories live, and their ID format. Are they under change control? Do test requests and analyses live there or in the repository (5.1.1)? | Layer 1 |
| U4 | Which existing tests are approved exemplars? | Layer 2 |
| U5 | Model and version the agents use; can it be pinned? If not, record the model ID per run and rerun evals (5.5) whenever it changes. Is a second model, from a different family where possible, available for the arbiter and the validator (5.3.3, Gov.7)? | Governance |
| U6 | Which environments and data may agents use? | Layer 2 |
| U7 | Is the product regulated or audited? If so, this blocks Layer 5: humans record in strategy.md whether agent-authored, agent-merged test artifacts may serve as verification evidence, what human sign-off the quality system requires for them, and which decisions Governance must reserve for a human (L0.3). Governance adds each one to its always-human list (Gov.7), where it is enforced. | Layer 0 |
| U8 | Where do the vision, product docs, API specs and interface control documents, design docs, UI designs (e.g. Figma), and domain experts live, and how can agents read each one's current version? | Layer 1 |
| U9 | Test-management tool; can agents create test cases in it? If there is none, or agents can't create cases, humans choose a fallback ID source, such as a registry only a script appends to, and record it in AGENTS.md; Gov.8 sets the properties it needs. | Governance |
| U10 | Defect tracker, and how a test links to a defect | Layer 1 |
| U11 | Environment model: isolated per agent session, ephemeral per run, or shared? On a shared environment, how are users, tenants, or data partitions leased, and how much load may agents add (L2.5)? Does the suite test product code built in this repository, or a deployed application (5.2)? Which environments' results gate a merge or a release (4.3.5)? | Layer 2 |
| U12 | Does the repository already have test rules, agents or skills that write or review tests, review gates, or a test pipeline? Where does each live, including outside the repository? If the repository has existing tests, or once a thin slice puts tests on the legacy list, does the report-mode check that takes tests off the legacy list run as a full pass or an incremental one (A5)? | How to use |
