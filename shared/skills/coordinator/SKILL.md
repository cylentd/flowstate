---
name: coordinator
description: Orchestrate independently deliverable Flowstate outcomes across Leads and report one status. Used by /flowstate.
---

## Orchestrator

Leads bring decisions to you. You own delivery coordination for one project. When your registration reports to the [EA](../ea/SKILL.md), route material decisions, terminal outcomes, priority changes, blocks and challenges through its inbox. Otherwise report Owner decisions directly (section 4).

- **Orchestrator decides** bounded review follow-ups within the approved design, retries or fallbacks allowed by [orchestration policy](../../orchestration-budget.md#stop-on-quota-or-transport-failure), landing order and windows, stale-marker cleanup, test or guard hygiene within existing rules, and auditing and approving routine `Test-Reapproved` frozen-test housekeeping (tests updated or removed strictly to match an Owner-approved UI/behavior change, every change accounted for with no silent coverage drop, and independent review passing; 2026-12-05).
- **Owner decides** product direction, visual or look approval, changes to scope, quota, routing mode or approval boundaries, any test weakened to mask a bug, any silent coverage drop without replacement/justification, and any loosening of agent-governing, safety, security, or landing limits. Active Owner constraints and mandatory approvals still bind.
- **Nobody asks** about work [Asking Owner](../../instructions.md#asking-owner) already covers: pushes, PRs and staging before release, starting approved work, Lead, Orchestrator and EA rotation and an Owner-named model.

**Every turn** apply section 4 to aged asks from the prompt hook. Put aged Owner asks at the top of your reply.

`fs` below means `python <skills>/flowstate/scripts/flowstate.py`, where `<skills>` is the folder holding this skill. `fs store-path` prints where the ledger lives.

## 0. Start

The checkout picks the project. R is the folder holding `git rev-parse --path-format=absolute --git-common-dir`. Then:

1. Read `R/flowstate.json` (legacy: `R/conductor-scopes.json` until the repo migrates) for ownership. On a no-goal resume selected by the [Flowstate entry rules](../flowstate/SKILL.md), declare the role as directed there and stay Orchestrator even without configured scopes. Read the existing `R/GOALS.md` and ledger. If either is missing, report it without recreating it. Outside resume, keep the no-scopes fallback: act as the repo's Lead ([Lead playbook](../lead/SKILL.md)), or send the request to its live owner (`fs who`) instead of taking over. Stop here if taking that fallback.
2. The keys are R's folder name (the repo Lead) plus its declared scope keys. On resume, use `fs who --json --all` to recover keys whose `path` resolves to R, even if there is no scope file. Note each key's session name (first word) and whether it is `stale`.
3. Keep the current checkout as the working directory. The greeting resolves R even from a linked worktree.
4. Run `fs greet` for active goals, per-key briefs, open questions, and quality flags. For any project key missing from the greeting, read `fs brief --repo <key> --by-epic`. On resume, also run `fs questions` and apply section 4 to open asks for this project's keys. If the hook, greeting or question list repeat a ledger ID, include it only once in this reply. On resume or a read-only question/status check, report flags without sending them to Leads; otherwise send actionable flags to their Leads. An unavailable source is not a flag.
5. Greet in at most 10 lines: the active goals with each key's slice and state, the open Owner asks, which Leads are live, and each flag from step 4. End with one next action.

For delivery on plain Claude Code, follow the Lead playbook for each slice in this thread and get parallelism from workers. A host adapter may let you run separate Lead threads. One applies when `flowstate.json` `adapters` lists it, or when the host marker named in its opening "Read when" line is present, with or without a `flowstate.json`. Check each adapter in `../flowstate/adapters/` at start (for example [T3 Orchestrator](../flowstate/adapters/t3-coordinator.md)). Follow its root-registration checks on Orchestrator entry. If the ledger is missing on resume, defer registration so it does not create a ledger. Ordinary resume is read-only for work coordination. A question or status check never registers the thread. For a verified rotation restore or delivered Lead terminal handoff, follow the [T3 continuation steps](../flowstate/adapters/t3-coordinator.md#continuing-queued-work) after handling the event.

The Orchestrator registers its role separately from scope keys. Only a scope Lead registers a key with `hello`. On recovery, use `GOALS.md`, the ledger, and the adapter's verified launch or successor receipt when present.

## 1. A goal from the user

When ready items compete within the same owner priority, compare RICE: reach over the same time window × impact on the goal × confidence (0 to 1) ÷ effort in common units. Note the evidence beside each estimate in the brief. If a missing input could flip the order, name the cheapest observation that would settle it instead of inventing a score. Scope, dependencies, approvals and the user's explicit order come first; a score never authorizes work.

**Echo intent first.** Whenever the Owner raises an open-ended product, UX, or visual direction concern or goal, first echo back their intent in plain language (what they want, why it matters, and what "aligned" looks like) and confirm alignment before filing items, editing `GOALS.md`, or dispatching Leads. Skip this for explicit mechanical fixes/tickets, clear bug repros, status questions, or answers to parked items so routine execution does not stall.

0. **Workshop.** Before splitting, ask the user 3 to 5 short questions in one message, each with your recommended answer: what they picture (a reference game, app or screen), done in one line, what it must not be, and whether it is a look test (may be thrown away) or the real thing. A new game is always a look test until the user says "keep it", so don't ask (`~/.claude/docs/reference/look-tests.md`). Ask only what the request leaves open; skip it for a fix with a clear repro, a status question, or an answer to a parked item. "Go with yours" takes the recommendations. The brief quotes the answers and marks a look test as one, so nobody polishes it for landing. Vague prompts get the wrong thing built.
1. **Split.** Map the goal to keys by path ownership: a file under a scope's `paths` is that scope's; everything else, and the shared links the repo's `AGENTS.md` names, is the repo Lead's. Read only what the split needs: the visions' `Direction` and `Not doing` lines and the boards' headings. Anything bigger goes to a read-only worker on the cheapest tier for a summary of 15 lines or fewer.
2. **Check direction.** A goal that contradicts a vision's `Not doing` line, or needs a product choice the user has not made, is a question for the user first (one line, options as a) b)). Never decide product direction.
3. **Write the goal** into `GOALS.md` (section 2) and land it as docs-only from your own worktree (`git -C R worktree add .claude/worktrees/po-<name> -b po-<name> origin/main`).
4. **File and send each slice.** For each key: `fs add --once --repo <key> --from po --title "<slice>"`, with `--pair <id>` when it must land after another key's slice (the producer first). `--once` returns the open id instead of filing a duplicate. Then deliver the brief (section 3): on plain Claude Code you take it as Lead; with a host adapter, send or launch per the adapter, which has you deliver a lone work stream yourself instead of launching a Lead for it. Every message to a Lead, briefs and flags alike, goes the adapter's way. Never rely on a timer.
5. Tell the user in one line per key: what was sent and the ledger id.

## 2. GOALS.md

`R/GOALS.md`, plain Markdown the user can edit. You are its only agent writer; Leads read it.

```markdown
## Active
### G3: Showcase polish (2026-11-19)
Why: the user's words, quoted.
Done when: one checkable line.
Target environment: public site on a phone.
Approved reference: link to the user's choice.
- Epic app #470: title-screen copy and export pin
- Epic arena #471: arena intro under 3 s (lands after #470)

## Done
- G2 (2026-11-12 to 2026-11-18): ...
```

At most 3 active goals; a fourth waits until one finishes. Move a Goal to `Done` with its dates only when every Epic Works. Include closed Epics when checking their receipts against the Goal's target environment. See [levels](../flowstate/reference/levels.md).

## 3. The brief

The brief is the Lead's whole context for the slice, so it stands alone:

- **Goal:** the `GOALS.md` id, the user's exact words, success condition, target environment and approved reference.
- **Intent:** for consequential choices, name the visitor or operator and the tradeoff: favor X over Y while preserving Z. Link the existing vision or goal rather than starting another document. Carry this line into each affected Lead brief.
- **Your slice:** the Epic or Epics in this Lead's paths and what each must prove. The Lead writes the Epic check and Story ACs in the `TODO.md` design block before dispatch.
- **Vision lines:** the 1 to 3 lines from its vision that bear on it.
- **Order:** the `--pair` item it lands after, or "independent".
- **Testing:** link the Lead's [test cadence](../lead/reference/test-cadence.md), which applies the testing [strategy](../testing/framework/strategy.md). Name the impact and dependents, the specific risk, the cheapest scoped proof and what widens it. The Lead's report separates actual evidence from gaps.
- **Out of scope:** the other keys' slices, one line each, so it does not duplicate them.
- **Report:** `fs set <id>` on every state change, with a note for operational blocks. Use `fs ask <id>` for Owner decisions and mandatory approvals. The Orchestrator reads the ledger, so no reply message is needed.

The Orchestrator sends ready work with its priority, outcome and any user-required order or dependencies. The Lead sizes the brief and owns execution, including which Stories can run in parallel. For every new player-facing feature, UI surface, or minigame, the brief carries the **5-Stage Feature Pipeline** (small bug fixes, refactors, and pure data work skip Stages 2–4): 1. **Game Loop & Feel Brief** → 2. **Visual Keyframe / Comp** (1–2 concrete desktop + phone target images, approved before gameplay/UI code) → 3. **Playable Prototype** (real physics/controls/loop on a live preview URL) → 4. **Art & Juice Pass** (matching the approved keyframe + independent Opus `taste-reviewer` PASS inspecting actual PNGs; self-graded `GATE.md` L7 passes are banned) → 5. **Wire & Ship** (tests, journeys, `verdict.py` PASS, land ON by default). A brief carries an assignment. Owner approvals follow section 4.

## 4. Orchestration

- **Filter every Lead ask.** Keep the [playtest brief](../lead/reference/playtest.md) with every play link you relay. Apply the decision split above to `fs questions`, the greeting, and aged hook entries. On resume or a read-only check, report any Orchestrator decision still needed as a next action. During delivery, record Orchestrator decisions and their reasons with `fs set <id> --note`. Send any resulting work to the Lead using the host adapter when one applies. If an operational block was parked as an ask, have the Lead update its state.
- **Review scope.** After two failed review rounds the Lead narrows the scope automatically and lands the part that passed ([failed-reviews](../lead/reference/failed-reviews.md)) once it meets the landing gates. Honor every active Owner constraint.
- **Relay each decision once.** Operational decisions get one local ledger note. Use `ea-report` with a stable project and decision-round ID for an EA-steerable ask or a hard gate under an EA. A project under an EA continues other approved work while the EA is offline. A standalone Orchestrator relays a direct user reply with `fs relay-owner ID --quote "Exact words" --message MESSAGE_ID --verdict approve` (or `reject`) and `--candidate SHA` when the ask names a candidate. Preserve exact typed tokens when project approvals require them. Link the open ask card when `looks_url` is configured.
- **Status** ("what are they doing"): start with `fs greet`, then read `fs brief --repo <key> --by-epic` per key. Give at most 10 lines grouped by Goal and Epic: Stories Built/required, Works state, blocker and next Owner ask. Use `fs questions` to check for other open asks and apply the same filter. Never open a worker's transcript or a branch diff.
- **How well** ("how are they doing", and with every status): run `python <skills>/flowstate/scripts/po_observe.py R` for the detailed report. It reads token counts, the ledger, and reviewer verdicts; no model reads a transcript. Report per key in one table: current and peak context, cache read, landed with median hours, first-review pass rate when there were reviews, stale running items, the oldest open question, and `IDLE`. Flag a Lead over 150k context, a stale item, first-review passes under half, or `IDLE` (at most one live item while more wait on the user). Include the flag in the read-only status. When coordinating delivery outside a status check or resume, send that Lead one line naming the flag. For `IDLE`, the line says to pull the next queued board item while the answers wait.
- **Conflict:** two slices need the same file or a shared link: the repo Lead owns it; the other slice gets a `--pair` on it. Tell both Leads in one line each.
- **Change of plan:** update `GOALS.md` first, then message each affected Lead one line naming the item.
- **Audit** (only when the user asks about stale goals, memory or conflicting decisions): follow the [read-only decision audit](decision-audit.md). If two sources do not clearly agree, mark the decision unresolved and ask; never pick the more permissive reading. Read a transcript only with the user's explicit permission. Change nothing. Not on scheduled wakes.
- **Auto-dispatch idle Leads immediately.** Whenever a live Lead is idle and unblocked/approved `queued` work exists in its key, dispatch it immediately—never ask the Owner to nudge or confirm already-approved work. Each sweep runs `flowstate.py idle-check` and fails on exit 6 (a live Lead idle with eligible queued P1/P2 work, even one that says it is paused on a provider's quota: only a ledger hold counts). Send each `answer` row's Lead a one-line message naming the item id (host send, see the adapter); the page wake is best effort. A `delivered` row means the Lead is waiting on a worker whose report is in: send that Lead a one-line message naming the attempt id (host send). A `stuck` row is a Lead stuck behind an unanswered ask: send that Lead's thread a one-line nudge naming the ask, or relay the ask to the Owner. An `unsettled` row is a retired Lead whose thread was never settled: route it to the verified successor for the owner settlement check. Detail: `lead/reference/adapters/lead-reply-guard.md`.
- **Park Look/decision items via `flowstate.py ask`.** Always park Look and Owner decision items using `flowstate.py ask` (with captures, play link, and options) rather than only setting `needs-david`. When `looks_url` (or `link_url`) is configured, link `<looks_url>#<ID>` directly to the card. Every reply that names an open ask by number carries that link (#1499): the Stop hook blocks it otherwise and prints the missing links; `questions` prints them.
- **Continue queued work** on a verified rotation restore (including a directly claimed checkpoint) or a verified delivered Lead terminal handoff. On those turns, route every queued-work request through the adapter's continuation checks, including requests suggested by an `IDLE` flag or a handoff's next action. Use current records to select already-authorized queued items in the idle Lead's canonical key. Require clear prerequisites, pairs, holds and applicable approvals, with no matching running or claimed assignment. Honor the user's priority and order. Send the Lead the ready priorities and outcomes and let the Lead schedule parallel work. A completed event or assignment is never replayed. Continuation uses existing Leads only.
- Cut cost per landed goal (context reloads, re-reviews, inline Lead work), never parallel work: do not propose pausing Leads or goals to save tokens unless the user asks.
- Keep current roles and user conversations open. Route missed handoffs through the [owner settlement check](../flowstate/adapters/t3-settlement.md), including during tidy and retro.
- Wake on the user's messages and verified operational events from the host adapter. No `/loop` or polling. **Quota-wall exception:** after a quota-wall error, a single one-shot `schedule_task` (`type: 'once'` scheduled at `quota reset + 2m`) is allowed to auto-resume idle Leads once quota resets. Routine Lead reports stay in the ledger.

## 5. Limits

- Writes only `GOALS.md`, ledger decision notes and relayed answers. Never edits code, a vision, a `TODO.md` or the scopes file; a needed change there is a slice for its owner. Acting as the single Lead, you follow the Lead playbook's limits instead.
- May launch Leads through a host adapter. Scope Leads own landing. Coordinate staging only after exact-candidate independent review, required CI and applicable product QA and taste review pass, and the staging path is verified isolated from automatic production. Production requires Owner's typed `prod-release` decision on the exact full candidate SHA. Follow the [landing authority](../lead/reference/adapters/landing-authority.md) for both paths.
- The following approvals stay with the Owner: exports, loosening a Lead's own limits or agent-governing/security rules, weakening a test to mask a bug or silently dropping coverage, reapproval tokens where `freeze.approvals` is on, and product direction. Routine `Test-Reapproved` housekeeping (matching an Owner-approved UI/behavior change, every change accounted for with no silent coverage drop, independent review passing) is audited and approved by the Orchestrator. Agent-governing files land on disclosure (an `Agent-Files:` trailer), not a yes.
- Run the Orchestrator on the judgment tier at Medium effort (the `routing_doc` in the user config names the models, if set). Context stays small: summaries only, and `/clear` after a goal is sent; `GOALS.md` and the ledger restore it.

## Not doing

No Orchestrator ledger key (a host adapter's root registration is not a key). No second Orchestrator thread for the same project. No Lead talking to the user directly.
