# T3 Code adapter: workers, waiting and parking

Part of the [T3 adapter](t3.md). R is the repo and K the ledger key ([t3-start.md](t3-start.md)).

## Feature workers (replaces Lead section 2)

For every T3 worker, including read-only workers, follow [attempt receipts](../../lead/attempt-receipts.md) before dispatch and before accepting the report.

If `attempt-start` reports that Lead rotation is due, follow [Codex standing Lead rotation](t3-rotation.md#codex-standing-lead) before dispatch. The successor checks the inherited work before starting an attempt.

1. **Base.** Anchor isolated worktree dispatch on `origin/main` (falling back to local `main`/`master` only when no `origin` remote exists) instead of requiring a clean literal `main` branch on the Lead checkout. Before each dispatch, run `python <flowstate>/scripts/preflight.py --dispatch --repo <checkout> --isolation worktree --fetch` (where `<flowstate>` is the installed Flowstate skill folder, e.g. `~/.agents/skills/flowstate`; omit `--fetch` if `git -C <checkout> fetch origin` just ran; pass `--worktree <path>` when validating an existing target worktree, or `--isolation shared` for non-isolated dispatch into a shared checkout).
   - Lead worktrees, non-`main` branches, detached HEADs, and dirty uncommitted files in the Lead checkout do not block isolated worktree dispatch as long as `HEAD` matches the resolved `origin/main` commit (or local fallback when no remote exists).
   - Fail closed (`needs-david`, dispatch nothing) if `origin/main` (or fallback base) cannot be resolved, if Lead checkout `HEAD` is behind or diverged from the resolved base (fast-forward/reset `HEAD` to `origin/main`, or pass `--base-ref` if intentionally anchoring elsewhere), if a target isolated worktree is invalid/dirty or matches the Lead checkout, or if non-isolated `--isolation shared` dispatch targets a dirty checkout.
   - The user may land on main from elsewhere. Never replace or revert main; on a conflict main wins. Rebase the branch first and tell the worker to.
   - A ticket wake in the wake home (`<repo>/.claude/wake-home`) still keeps the wake home clean and detached at `origin/main` (`git -C <wake home> checkout --detach origin/main` after fetch).
2. **Dispatch.** `delegate_task` with:
   - Set `isolation: "worktree"`, `mode: "async"` and a `title`. Pair `role: "design"` with `attempt-start --kind design` for visual design and visual builds, including look tests. Use `role: "implementation"` for nonvisual builds.
   - **Choose the machine.** Send each worker to the least-loaded machine with room, this one included. The pool is `worker_environments` in the user config ([config](../reference/config.md)).
     1. Call `t3_environment_read` for every machine in the pool (`flowstate.py worker-hosts` lists the IDs) and save the results as one JSON array.
     2. Run `python <flowstate>/scripts/flowstate.py select-worker-host --reads-json <file> [--os <os>] [--role <role>] [--tag <tag>] --json`. It counts each machine's open attempts in the ledger. It skips a machine that is full, busy, short of memory, under pressure or missing from the file.
     3. Follow `target`. For `remote`, run `attempt-start` with `--remote-environment` set to `selected`, then dispatch there with `target.environmentId`. For `local`, start and dispatch on this machine. For `queue`, no machine has room; `worker-hosts` with the same flags says why. A reading shows one moment, so read once more. If the answer is still `queue`, leave the item queued until a worker finishes.

     For a nonvisual build or a review, add `--cloud-eligible build` or `--cloud-eligible review --builder <provider>`. It answers `cloud` whenever the cloud's limits allow, even with room on a machine. For a build, ask this first, and take `route build` only when the answer is not `cloud`. The exception: while the `claude-credits` plan is ok and first for `route build`, a build takes a machine that is under 50% CPU. A refused cloud gives the machine answer, with the reason in `cloud`. A cloud brief uses repository-relative paths (`cloud-create` refuses `~/.claude`, `~/.agents` and drive paths). Run the tests that the report lists as not runnable in the cloud on the PC before landing. On `cloud`, run `attempt-start --provider claude --remote-environment cloud`, then `cloud-create ATTEMPT --brief <file> [--builder <provider>]` and send the printed body with `RemoteTrigger` action `create`; disable the trigger unless the response shows `mcp_connections []`. Run `cloud-wait ATTEMPT` as a background command, then `cloud-record ATTEMPT` and close the attempt as usual (a failed or unwanted run is closed too, which frees its place among the 8).

     Pass `--os` or `--tag` for work that only one machine can do, such as an iOS simulator run or a job for this machine's GPU. Final landings stay on this machine. Leads dispatch directly via `delegate_task` (`target.environmentId`) without relaying through the Orchestrator, and name the selected `environmentId` in every brief. Run timing or frame-rate comparisons of main and a candidate on the same machine, off a host whose GPU another job holds.
   - Run `flowstate.py routing-status` before choosing a worker, including on wakes and retries. In `reserve`, follow the [reserve routes and receipt rules](../reference/config.md#worker-routing). In `normal`, apply the user config's `routing_doc` or the [shared hybrid routing table](../../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators).
   - Before the first `delegate_task` in this thread, call `orchestrator_capabilities` with `search` for the routed model. Reuse the result for later dispatches. Call again only after an error or a provider change. Set `target.providerInstanceId` and `target.model` explicitly. Set `reasoningEffort: "medium"` for Codex or `effort: "medium"` for Claude in `target.options` when supported. Follow the [routing policy](../../../model-routing.md) for any change in effort. Include the ambiguity-stop rule in Codex briefs. Use `delegate_task` for cross-provider dispatch. Check the active mode before using any fallback.
3. **Task text.** It is the worker's only context:
   - "Follow `~/.claude/agents/<builder|designer>.md` as your instructions."
   - Include the done condition, matching `VISION.md` lines, and the rules and gates the reviewer will apply. Require the [builder self-check](../../lead/SKILL.md#2-dispatching-a-story) in a report under 15 lines.
   - Include a 4-line `Impact & Test Plan:` block for build/design briefs (`attempt-start --brief` warns if omitted):
     1. Files to touch
     2. Expected land lane / full-suite fallback risk (e.g. shared paths like `scripts/run_suites.py` or `scripts/impact.json`)
     3. Lowest test layer per behavior (unit / contract / integration — keep full `run_suites.py` for land)
     4. Explicit skip/deferral (what stays out of worker runs)
   - For a job that runs an iOS simulator: "Run each simulator check through `~/.agents/skills/testing/scripts/sim_check.py`; exit 75 means another simulator is up, so wait and run it again. With the T3 device tools, check `device_list` first, wait while any simulator is booted, and shut down the one you booted when done."
   - For a reserve Luna build, copy the saved brief's `Small build:` line into the task. Use the implementation role and the same self-check and independent review as for other builds.
   - For normal-mode Opus in the `implementation` role, copy the [hard-slice rationale and independent review plan](../../../model-routing.md#opus-hard-slices) from the saved attempt brief into the task text. The Lead owns the independent review of the authored diff.
   - "First name your branch: `git switch -c <name>` if `git branch --show-current` prints nothing (a worker forked from the detached wake home), else `git branch -m <name>`. The report's first line is your branch and `git rev-parse --show-toplevel`."
   - The test cadence (Lead section 2, step 2) and, for a unit sized over 40 tool calls, a line `Tool budget: N` alone on its line (trailing text makes the hook ignore it) (at most 200). The `tool-budget` hook warns a delegated worker at N calls (default 40) and allows only commit tools at 2N. Split a unit at its limit.
   - "Last step: save your report to a file and run `python <flowstate>/scripts/flowstate.py attempt-deliver ATTEMPT_ID --checkout CHECKOUT_PATH --report REPORT_FILE` (the checkout `attempt-check` verified; one delivery per attempt), so the live Lead gets it even if this thread's Lead has rotated."
   - A brief with a `Worker attempt:` line also carries the exact `attempt-check` command as the worker's first call (`--assigned-checkout` for an isolated worktree), or the attempt cannot close as accepted. For a local worker, paste `worker_check` from the `attempt-start --compact` receipt. For an isolated worktree, tell the worker to replace `WORKTREE_PATH` with the path the host assigned and keep the single quotes. Write the local command by hand when the receipt has no `worker_check` or that path contains an apostrophe. A remote worker's first call is `attempt-remote-check` ([remote worker](../../lead/attempt-receipts.md#remote-worker-linked-host)).
   - For a Codex worker, write every script path absolute, never `~/` or `$HOME/`: its PowerShell passes them to python unexpanded.
   - The no-nesting rule. Never the text `/lead`.
4. **Ledger.** `add` the item before dispatch. Write the brief and run `attempt-start` in one turn. A successful build or design worker's check assigns the linked running item to that worker when `T3CODE_THREAD_ID` is set. In that case, skip the Lead's owner `set`. Batch writes and parallelize independent reads. Record the branch and checkout path on report.

T3 puts the checkout at `~/.t3/worktrees/<T3 project>/t3-<hex>`. Never create a worker's checkout in the shell.

**Builds** (Lead section 1's Build row) follow `dispatch` using the current session's permitted tools. Keep dependent units in the same tree. For work that finishes this turn, use native `Agent` only if it supports the routed provider and model and the session allows it. Set `run_in_background: false` there. Use a fresh Medium reviewer across provider families in normal mode or a fresh Medium Astra reviewer in reserve.

Before starting that reviewer, apply the [Lead self-check and evidence precheck](../../lead/SKILL.md#7-landing) to the exact candidate.

## Delegated taste-reviewer

Non-Claude Leads (Codex, Gemini) run `taste-reviewer` via `delegate_task` with `role: "review"`, `target: {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5", "options": {"effort": "medium"}}`, `Role: taste-reviewer` on its own line in `task`, and instructions to follow `~/.claude/agents/taste-reviewer.md` and run `taste-record`. Claude Leads run the native `taste-reviewer` agent.

Run the reviewer on the machine that holds the item's ledger. Its permit and receipt are per machine (`~/.flowstate/taste-ledger.jsonl`), so one recorded on a remote worker host does not count. For a look built on a remote host, first copy the captures into one folder on the ledger's machine. Delegate without `environmentId`, pass those paths, the round and `--item ID`, then run `ask` with the same captures.

## Waiting and stalls (replaces Lead section 6's stall check)

On a requested stall check, use [work checkpoint status](../reference/config.md#work-checkpoints) for the item and confirm current ownership in T3. Treat a running child as evidence for the item it owns. Leave a checkpoint pending when ownership is unverified.

**Settle finished child threads.** On worker completion and after each land:
1. `t3_thread_list` with `settled: false`, `includeSubagents: true`, `limit: 100`.
2. `t3_thread_organize` with `action: "settle"` on every thread whose `parentThreadId` is this thread and whose status is `idle`, `completed`, `interrupted`, `failed` or `cancelled`, once its result is in the ledger note.

That covers `delegate_task` workers and native `Agent` reviews and brief checks alike. A finished child is never messaged again (re-checks are a new `delegate_task`), so nothing is lost. Never settle a `running` or `waiting` child. (2026-11-21: 700 finished threads had piled up unsettled.)

Never poll a delegated task: no `task_status` loop, no timer. T3 wakes this thread when a worker finishes. `/loop` wake-ups handle requests from other repos and new work only. A stall check runs only when the Orchestrator asks: new commits in the worker's checkout mean it is moving; otherwise `task_cancel <taskId>`, then re-dispatch one tier up once; a second stall is `needs-david`.

**After a usage-limit message or reset**, reconcile `running` items owned by `task:` once without the normal stall redispatch:
- Leave live workers alone.
- For a worker confirmed stopped, record the interrupted stage, checkout and saved evidence.
- On a confirmed worker limit under the hybrid profile, run `attempt-fallback`. Exit 0 authorizes a fresh attempt on the printed target. The command reads the active mode. Follow the [receipt rules](../../lead/attempt-receipts.md) for refusals.
- If no fallback runs, report the queued stage and leave it ineligible for automatic pickup.

**On any other failed Codex attempt** (HTTP 400 included), run `attempt-fallback` too: on exit 0 dispatch the printed target with a new attempt ID, without asking.

A reset alone does not authorize retry. On approval, restart only the named stage under the orchestration budget with a short handoff from the saved work; do not resume the old context.

## Parking a decision

Use the [ask format](../../lead/reference/asks.md#ask). Cap the title at 80 characters. Write one plain-language `Why:` line and one `Cost:` line. Put file:line references, attempt IDs and raw percentages in the evidence or report. Give each testable option one absolute `https://` URL in `play` and its own [playtest `brief`](../../lead/reference/playtest.md). Pass absolute capture paths with `--capture-as` so the page finds stored copies after worktree removal. Set `--priority` and `--goal`. The Lead nudges the Orchestrator ([index](t3.md), "Who talks to the user").
