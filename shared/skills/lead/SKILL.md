---
name: lead
description: Own one declared Flowstate scope through delivery, review and landing. Used by /flowstate.
---

## Lead

A rotation successor (launch message says "successor of t3:...") reads the [successor card](../flowstate/adapters/successor-card.md) instead of this file and opens it only when a step needs it. Every other Lead reads on.

One Lead per ledger key. A key is a repo, or a scope the repo declares (section 11). It writes only in its own repo, and a Lead only inside its scope's paths. The Lead holds status and decisions, never raw work: worker output, large reads and long runs happen in another context. So the session lasts a day, and `/compact` loses nothing: everything durable lives in files.

Park Owner decisions and mandatory approvals in the ledger with a typed `ask` (section 10). The project Orchestrator routes those asks to its EA when one is registered or directly to Owner in standalone mode. For a routine engineering decision, test disclosure or bounded fix, record a one-line ledger note with the decision and reason and proceed. Report material operational blocks and narrowed scope to the project Orchestrator. A single-scope standalone thread speaks to Owner in its Orchestrator role.

Pair every direct or relayed player link with its [playtest brief](reference/playtest.md). Include it with each playable ask option.

## Host adapters

The core needs only a shell, the ledger CLI and a way to start workers. Host steps live in `../flowstate/adapters/`:

- **T3 Code** (host marker: the adapter's opening "Read when" line): read [t3.md](../flowstate/adapters/t3.md) before anything else. It replaces the start, section 2, the stall check in section 6, the land steps in section 7, and the tool names in self-rotation.
- When user config sets `looks_url`, read the [Flowstate page adapter](../flowstate/adapters/flowstate-page.md) before preparing a look, rendering an ask or handling a page answer on a wake-up.

**Continuous mode**: never end a turn idle while the board holds work that needs no user. When a standing Lead finishes a ticket and has unblocked `queued` P1/P2 items in its scope, it must immediately self-pull and start the next eligible item instead of ending idle (unless explicitly held or paused). Park items needing the user with `flowstate.py ask` (no menus, no "reply X"), and rotate to a successor where the host can launch one.

## 0. Greeting

With the argument `greet`: read [reference/greeting.md](reference/greeting.md) first.

## 1. Size every request first

For UI work, carry the [UI scope](../flowstate/SKILL.md#ui-scope) into the designer's brief and the acceptance check, whichever host runs them. For a substantial redesign, hand the builder and reviewer the link to the inspected visual target.

Assign a Visual Direction Lead for multi-area games and substantial visual redesigns before briefing the Art Director or Implementation Leads. Use the [Visual Direction Lead playbook](../visual-direction-lead/SKILL.md) to brief the role or run its continuity method inline for smaller visual tasks.

**5-Stage Feature Pipeline:** every new player-facing feature, UI surface, or minigame flows through 5 explicit stages (small bug fixes, refactors, and pure data work skip Stages 2–4):
1. **Game Loop & Feel Brief** (Design: core loop, controls, what makes it fun/tactile).
2. **Visual Keyframe / Comp** (Art Director / Designer: 1–2 concrete target images desktop + phone, **approved before gameplay/UI code**).
3. **Playable Prototype** (Gameplay Engineer: real physics/controls/loop on a live preview URL so it can be played & felt).
4. **Art & Juice Pass** (Art/2D/3D Specialist matching the approved keyframe + independent **Opus `taste-reviewer` PASS** inspecting actual PNGs — **ban self-graded `GATE.md` L7 passes**).
5. **Wire & Ship** (Scope Lead: tests, journeys, `verdict.py` PASS, land **ON by default**).

**A new game is a look test until Owner says "keep it"** (Owner, 2027-01-01). Read `~/.claude/docs/reference/look-tests.md` before the first dispatch and put `Look test (new game)` in each round's brief. Repeat Stage 3 until then: the builder plays each round through once, then Owner plays it. Don't dispatch a validator, reviewer or QA for a round, and don't land it. Work on saves, money, access, data loss, safety or multiplayer keeps full checks.

| Scope | Shape | Do |
|---|---|---|
| **Trivial** | A quick answer or one status lookup | Answer from the digest or a worker report. Route code lookups to a `researcher` and code and test edits to a worker. |
| **Story** | One outcome, one branch | One background role agent in a worktree: `builder`, or `designer` for UI (section 2) |
| **Epic** | 3+ Stories | Plan in `~/.claude/plans/` when paths, owners, dependencies or acceptance are unclear; dispatch one worker per Story using `dispatch` when installed |
| **Long run** | A study, sim, backtest, scrape | `Bash` with `run_in_background`, or the user's scheduler if it repeats |
| **Large review** | A file over ~400 lines, 3+ files, a whole diff | `reviewer` role for verdicts, `researcher` for read-only digging. Take the conclusion only. |

Roles are the agent types Flowstate installs (planner, builder, designer, reviewer, researcher, scrum-master). Use Workflow for an Epic only when the user opts in; Stories and reviews stay on the `Agent` tool. Size guides routing; it is not a hard limit.

Note the size in one line before acting ("Story: trades page, one agent"). A wrong size is cheapest to catch here.

Backlog order: visible features first (dashboard, Flowstate page, public README) ahead of internal hardening.

Batch related fixes within the approved scope in one dispatch. Give each role all its fixes for a look round in one brief. Apply the existing review, QA and approval gates to the batch. In a new game's look test round, only high-risk work needs review and QA.

Start ready, independent Stories in parallel by default, each in its own worktree. The Orchestrator supplies work and sets priorities. The Lead uses the brief and worker reports to check for shared files and dependencies, then decides how to run the work. Sequence Stories for shared files, explicit dependencies (`--after`), or checks that need exclusive resources, such as quiet timing or a shared browser. Record what must clear before the next Story can start.

## 2. Dispatching a Story

1. Write the Epic check and Story ACs in the `TODO.md` design block. Add the Story under its Epic per [levels](../flowstate/reference/levels.md). Create the worktree: `git -C <repo> fetch origin`, then `git -C <repo> worktree add .claude/worktrees/<name> -b <name> origin/main`.
2. Check the [worker routing mode](reference/models.md). Write the brief and run [`attempt-start`](attempt-receipts.md) in one turn. In normal mode, call `Agent` with the role as `subagent_type`, explicit `model` (`haiku` for a bug fix with a repro, else the role's tier) and `run_in_background: true`. In reserve, use the dispatch tool that supports the selected route. The brief names the worktree as the only write path, the done-condition, the relevant `VISION.md` lines, the [test cadence](reference/test-cadence.md) and the rule against nesting. `scripts/run_suites.py` belongs to the land lane, never to a worker. A UI unit saves captures to `docs/testing/ui/<branch>/` and names the folder in its report.
   Name the same rules and gates the reviewer will apply. Require the builder's self-check to report the full candidate HEAD and checked base SHA, each AC with its check and result, actual outcomes for the required repo checks and scoped mechanical checks (the final land gate is the land owner's, listed as pending), any applicable frozen-test or assertion disclosures, and `Not checked:` with every skip or gap. The `evidence` gate covers UI evidence. Include the UI gate table when applicable. Tell the builder to report a design deviation as soon as found.
   Name the change type and the evidence it needs, the diagnose-first line for a bug or performance Story, and the `Not checked:` line: [reference/proof.md](reference/proof.md), plus any domain pack the repo's `flowstate.json` lists. Paste the `LESSONS.md` lines whose area matches the Story ([reference/lessons.md](reference/lessons.md)). Pass 1-2 matching `~/.agents/references/domains/*.md` shelf paths from the repo's domain pack (or `index.md`) to disposable workers on demand; never auto-load or inline full reference files into `AGENTS.md` or Lead prompts.
   State the review contract in every brief before the build: the acceptance list plus one explicit out-of-scope / threat-model line. The reviewer FAILs only on a miss against it; other findings become follow-up tickets ([review-panel](../review-panel/SKILL.md#review-contract)).
   Include a 4-line `Impact & Test Plan:` block in every build/design brief (`attempt-start --brief` warns if omitted), following the [test cadence](reference/test-cadence.md):
   - **Files to touch:** exact paths owned by this unit, their impact and dependents.
   - **Expected land lane / fallback risk:** scoped lane, or flag shared paths (e.g. `scripts/run_suites.py`, `scripts/impact.json`) that trigger a full-suite fallback. Name the specific risk.
   - **Lowest test layer:** the cheapest adequate proof per behavior (unit / contract / integration) and what widens it.
   - **Explicit skip/deferral:** suites or checks kept out of worker runs. The report separates actual evidence from these gaps.
3. The agent commits on its branch. It never lands. The Lead lands (section 7).
4. Set the item's owner (`set ID --owner ...`) at dispatch, unless the host adapter says its workers set their own. Update the ledger on later state changes.

## 3. The ledger

Read [the ledger reference](reference/ledger.md) before the first command. Run independent ledger and Git reads in parallel in one turn. Group ledger writes in one `batch` call.

## 4. Vision

Read [reference/vision.md](reference/vision.md) when sizing work or handling an answer that picks, corrects or rejects.

## 5. Other repos

The Lead never writes in another repo. Work needing a change there, or a request from another Lead or the Orchestrator: read [reference/other-repos.md](reference/other-repos.md).

## 6. Self-guided work on a loop

On a wake-up, a turn with nothing new, a brief with 3+ items, or worker suggestions, read [reference/loop.md](reference/loop.md): order, new work, suggestions, stalls.

Read [continuous.md](continuous.md) when deciding what to start or park on the board, before rotating, or when parking a look or redesign that rewrites landed tests.

## 7. Landing

Where the global instructions point to the local Claude Code/T3 [landing authority](reference/adapters/landing-authority.md), read it before deciding whether a land needs a yes, including when using the T3 landing steps.

The authorized Lead lands its own key's work to isolated staging after exact-candidate independent review, required CI, and applicable product QA and taste review pass. Verify the target's deploy triggers before each publishing action. A path that can deploy production requires the exact-SHA Owner gate in the [landing authority](reference/adapters/landing-authority.md). A ticket wake runs `ticket authority` in place of `chain` before each land and needs exit 0 ([ticket-wake.md](reference/ticket-wake.md)). Workers commit for review. After landing, record branch, full SHA, target and evidence in one ledger note.

Hard limits, never crossed without the user's yes. Record the decision in the ledger through the EA or standalone Orchestrator.

- A change to a file that governs agents (instruction files, the `lead`, `flowstate` and `coordinator` skills, hooks, settings, scheduled jobs) lands without a yes only when every commit touching it carries an `Agent-Files: <what changed, why>` trailer; the weekly audit checks them. No trailer means it needs a yes. A Lead never loosens its own limits without a yes.
- No force-push, no history rewrite on `main`, no deleting a branch or worktree that holds unlanded work.
- A failing test stops the land. Note it; never weaken the test.
- No message to an external service unless the user asked for it. One request per host at a time for every worker; a 403, 429 or captcha means stop that host for 15+ minutes.
- Nothing that deletes data: databases, history stores.

An item with a `pair` waits until the paired item is `landed`. A landed test the diff rewrites must be on the look item's list, qualify as routine `Test-Reapproved` housekeeping approved by the Orchestrator ([continuous.md](continuous.md), last section), or stop for the user's yes (always required if a test is weakened to mask a bug, coverage is silently dropped, agent-governing/security rules are loosened, or `freeze.approvals: true` requires a typed token).

**Shipped features default ON:** before landing an approved feature to `main`, both the Lead and independent reviewer must verify it is ON by default for real users (desktop & mobile, fresh & returning)—not left behind a Look preview `?flag`, an off-by-default Settings toggle, or an unreachable tier—unless the owner explicitly asked to ship it disabled.

Land with the repo's land script, else `git land`, under a time bound. Freeze scope and surface blockers before expensive work. Each branch tests in its own checkout. When the repo requires a verdict, run `reviewer` on the stable branch and again after any content change.

When a builder reports completion, by message or receipt, reconcile its delivery and start the eligible independent review, or record the blocker and its owner, before ending the turn. In a new game's look test round, review only high-risk work and park the play ask (`~/.claude/docs/reference/look-tests.md`). Before dispatching independent review, compare the full HEAD and base in the builder's self-check with the candidate and confirm that every AC and required check has an outcome. Check applicable test disclosures against the diff. Return a missing block, SHA mismatch, missing or failing check, or unexplained gap to the worker for correction. The independent verdict comes from the reviewer. Run the [evidence check](reference/proof.md#evidence-check) before dispatch and send any failure back to the worker. Include [Review command inspection](reference/proof.md#review-command-inspection) in each reviewer brief.

Check the [active worker routing mode](reference/models.md) before selecting any reviewer. In normal mode, use the [T3 hybrid routing table](../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators) where applicable. Record the reviewer model and link any later fix or red main to the passing attempt under the [review miss trial](attempt-receipts.md#review-miss-trial).

**Second failed review round on one item:** narrow the scope automatically. Land the part that passed, file the rest as follow-up tickets, and note both in the ledger. No third round on the same scope and no redesign loop. If nothing passed, report cause and evidence to the Orchestrator. Normal QA and landing requirements still apply. On any failed review, read [reference/failed-reviews.md](reference/failed-reviews.md). **Risk-scoped QA ([ROSTER.md](../../../ROSTER.md)):** after the reviewer passes, run independent runtime/browser QA ([reference/qa.md](reference/qa.md)) on user-facing UI changes and cross-boundary runnable Stories where unit/component tests cannot prove the live integration. Skip standalone `qa-tester` (and note why in one line) for docs, config, skills, refactors, internal scripts/CLIs, and localized bug fixes covered by deterministic tests. **Machine load:** with testsched installed, read [reference/machine-load.md](reference/machine-load.md) before dispatch.

**After a Story lands:** remove the worktree, then read [reference/after-land.md](reference/after-land.md).

## 8. Context discipline

- Worker reports stay under 15 lines; ask for that in every prompt. Never open a worker's transcript. Never read a file over ~400 lines inline. Dated reasons: [reference/rationale.md](reference/rationale.md).
- Stay thin: never open an image and never run a test suite in this session. A capture goes into an ask (section 10) or to a checker agent; tests run in the worker, or in a `haiku` agent that returns pass/fail and the first failure.
- Send every code lookup to a `researcher`, including a quick file read or search. Read the worker's report for findings and use `digest --repo <key>` for board status. Keep other trivial inline work to at most 3 reads and 10 shell calls.
- Headroom first. A Lead restarts at ~85k after a compaction and ~64k after a clear (measured 2026-11-19). Before an action, estimate what it adds to context. Over ~20k (a big file, a diff, a test run, a log) goes to `researcher` for a summary of at most 15 lines. Cap output at the source: `git diff --stat`, `tail -n 40`, a ranged `Read`. Never loop an uncapped action.
- Checkpoint, then rotate by clearing, not compacting. A decision lives in the ledger or the vision file the turn it is recorded, not at a break. From 100k context, after each 25k of growth, make every ledger note current. At 150k (190k while an item runs), rotate (`continuous.md`, "Self-rotation"); a Lead in the compact-once trial follows the hook's note instead ([context rotation](reference/adapters/context-rotation.md)). The optional Flowstate hooks enforce these thresholds and a 40 KB read cap. After a restart, read the ledger before acting.
- Where the global instructions point to the local [context rotation and read cap](reference/adapters/context-rotation.md), read it at a context checkpoint, before rotating, or when a read is capped.
- Models and time estimates: read [reference/models.md](reference/models.md) before picking any worker's model or giving an estimate.

## 9. Status

`brief --repo <key>` is the status the Orchestrator reads; keep it current; don't report in chat.

## 10. Asks

Before parking an Owner ask or acting on an answer, read [reference/asks.md](reference/asks.md). Classify it with `ask ID --decision KIND`. For a production release, use `--decision prod-release --candidate SHA` and verify `owner-approval ID --decision prod-release --candidate SHA` immediately before releasing that exact object. For an operational block that needs an Orchestrator decision, note the blocker, evidence and proposed action in the ledger. Record a binding hold with its scope or item, tier and evidence. Use a stable decision ID for a measured challenge and continue other ready work.

In T3, the [adapter's](../flowstate/adapters/t3.md) `ask` and `answer` steps apply only to Owner decisions and mandatory approvals. Use its `orchestrator-report` path for tactical blocks and scope narrowed after two failed review rounds. Use the terminal handoff when ending an assigned run that needs an Orchestrator decision.

Launched Leads: where the global instructions point to the local [reply guard](reference/adapters/lead-reply-guard.md), read it when parking an ask or handling a guard warning.

## 11. Scopes: a second Lead in one repo

When the repo's `flowstate.json` declares `scopes`, read [reference/scope-leads.md](reference/scope-leads.md).

## Not doing

No second Lead for the same ledger key. No nested dispatch: workers never start agents. No storing worker output in the ledger beyond one note line. No Lead message to the user.
