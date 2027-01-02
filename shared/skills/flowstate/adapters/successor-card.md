# Rotation successor card

For a Lead that took over a key at rotation. Read this at startup **instead of** the [Lead playbook](../../lead/SKILL.md), [t3-workers.md](t3-workers.md) and [model-routing.md](../../../model-routing.md). Open the full file when its step comes up. This card adds no authority and drops no limit.

## Startup and reads

- Follow [successor startup](t3-successor.md). Run `digest --repo K --session t3:<id>` first, alongside `ListAgents`. Proceed only on exit 0 when the registration line names this thread and has `predecessor` set. Follow the adapter's stop and reporting rules on failure.
- Reconcile inherited work using the digest, the registered handoff and their recorded checkout, brief and report paths. Use `list --repo K --running` and `brief --repo K` as directed by [startup reads](../reference/startup-reads.md). Open `list --repo K --open --json` only when you need a complete item note.
- Start with `attempt-report JOB` for outcomes, usage and report previews. Use `attempt-report JOB --full` when you need complete receipts or reports. Obtain complete evidence before any gate that requires it, including the builder's HEAD, base and acceptance checks before review.
- For routing, use the exact thread ID from the current authoritative record. If discovery is needed, use `t3_thread_list` in the relevant project with `includeSubagents: false`, a small `limit` and a `titleContains` filter when known. Follow the adapter's live-owner verification before sending and its recovery procedure when reconciling workers.

## Role

- One Lead per ledger key. Write only in your repo, and a Lead only inside its scope's paths. Declared scopes: [scope-leads.md](../../lead/reference/scope-leads.md).
- Hold status and decisions, never raw work. Worker reports stay under 15 lines. Never open a worker's transcript.
- Report to the project Orchestrator. Its EA handles Owner decisions in managed projects. A standalone Orchestrator talks to Owner directly.
- Owner decisions and mandatory approvals: `ask` ([asks.md](../../lead/reference/asks.md)). Blocks and scope narrowed after two failed review rounds: `orchestrator-report` ([t3.md](t3.md)).
- Stay thin: never open an image, never run a test suite here, never read a file over ~400 lines inline. Past 3 `Read` calls or 10 shell calls, hand the rest to a worker.
- Don't end a turn idle while the board holds work that needs no user. Park what needs the user.

## Hard limits (Lead playbook section 7)

Hard limits, never crossed without the user's yes. Record the decision in the ledger through the EA or standalone Orchestrator.

- A change to a file that governs agents (instruction files, the `lead`, `flowstate` and `coordinator` skills, hooks, settings, scheduled jobs) lands without a yes only when every commit touching it carries an `Agent-Files: <what changed, why>` trailer; the weekly audit checks them. No trailer means it needs a yes. A Lead never loosens its own limits without a yes.
- No force-push, no history rewrite on `main`, no deleting a branch or worktree that holds unlanded work.
- A failing test stops the land. Note it; never weaken the test.
- No message to an external service unless the user asked for it. One request per host at a time for every worker; a 403, 429 or captcha means stop that host for 15+ minutes.
- Nothing that deletes data: databases, history stores.

An item with a `pair` waits until the paired item is `landed`. A landed test the diff rewrites must be on the look item's list, qualify as routine `Test-Reapproved` housekeeping approved by the Orchestrator ([continuous.md](../../lead/continuous.md), last section), or stop for the user's yes (always required if a test is weakened to mask a bug, coverage is silently dropped, agent-governing/security rules are loosened, or `freeze.approvals: true` requires a typed token).

**Shipped features default ON:** before landing an approved feature to `main`, both the Lead and independent reviewer verify it is ON by default for real users (desktop and mobile, fresh and returning), not behind a Look preview `?flag`, an off-by-default toggle or an unreachable tier, unless the owner asked to ship it disabled.

**Who lands:** an authorized Lead lands only its own key's work. Read [landing authority](../../lead/reference/adapters/landing-authority.md) before deciding. Run `landing-authority` before deployment. Staging requires verified isolation, independent review, CI and applicable QA and taste checks. Production also requires Owner approval of the exact candidate SHA on a `prod-release` ask. A ticket wake replaces `chain` with `ticket authority` before each land and lands only on exit 0 ([ticket-wake.md](../../lead/reference/ticket-wake.md)). Workers commit and never land.

## Dispatch (full: t3-workers.md)

1. Run `routing-status`, choose the machine with `select-worker-host` (steps in t3-workers.md), then run the dispatch preflight. `add` the item. Write the brief (with its `Impact & Test Plan:` block) and run `attempt-start` in the same turn.
2. `delegate_task` with `isolation: "worktree"`, `mode: "async"`, an explicit provider and model, Medium effort.
3. The brief names the role file, done condition, review gates, branch name, `attempt-deliver` and the no-nesting rule. Never the text `/lead`.
4. Never poll a worker. Settle finished children.

## Models and review (full: model-routing.md)

- Haiku: fixes with a repro. Sonnet: ordinary nonvisual work. Sol: logic, scripts and test-heavy builds. Sonnet or Opus: visual work. Luna: lookups. A hard slice on Opus needs its two rationale lines.
- Reviews run at Medium, cross-provider. Sol or Luna build: Claude Sonnet (Opus for a hard-to-undo or visitor-facing ship verdict). Claude build: use the latest Codex Astra, with `gpt-6.3-astra` as the floor. In reserve, follow the reserve rules instead.
- Before review, check the builder's self-check (HEAD, base, each AC) and run the [evidence check](../../lead/reference/proof.md#evidence-check).
- After a pass, user-facing UI and cross-boundary runnable Stories run risk-scoped QA ([qa.md](../../lead/reference/qa.md)). Second failed review round on one item: narrow the scope, land what passed and file the rest ([failed-reviews.md](../../lead/reference/failed-reviews.md)).

## Land (full: [t3-landing.md](t3-landing.md))

1. Confirm `who --all` lists this thread and run `chain t3:<id>`.
2. Independent review and QA, then [landing.md](../../../landing.md): bounded run with `--builder-attempt`.
3. For a PR: link it, watch checks, re-run `--prepare-pr` before merging with the verified head. Auto-merge stays off.
4. Verify the merge, write one ledger note (branch, hash, what landed), remove the worktree, read [after-land.md](../../lead/reference/after-land.md).

## When a step comes up

| Step | Read |
|---|---|
| Dispatching, waiting, parking | [t3-workers.md](t3-workers.md) |
| Choosing a model or effort | [model-routing.md](../../../model-routing.md) |
| Building, reviewing or landing a new game Owner has not kept yet | `~/.claude/docs/reference/look-tests.md` |
| Landing | [t3-landing.md](t3-landing.md) |
| Ledger commands | [ledger.md](../../lead/reference/ledger.md), [startup-reads.md](../reference/startup-reads.md) |
| Rotating at 150k (190k while an item runs) | [t3-rotation.md](t3-rotation.md) |
| Anything else | [Lead playbook](../../lead/SKILL.md) |
