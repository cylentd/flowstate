# T3 Code adapter: ticket wakes

Part of the [T3 adapter](t3.md). Read when the prompt starts `ticket-wake `. The loop itself is [ticket-wake.md](../../lead/reference/ticket-wake.md); this file adds only the T3 steps. S is `t3:<T3CODE_THREAD_ID>`.

A wake is not a standing Lead: continuous mode ([t3.md](t3.md)) and the 150k rotation ([t3-rotation.md](t3-rotation.md)) do not apply. It handles its ticket and exits; above R it starts a fresh wake instead of rotating.

## Start a fresh wake

Used above the recycle threshold R, after a land with a queued ticket waiting, and by the Orchestrator for a lost wake.

1. `t3_thread_launch` in the same T3 project as this thread, with the prompt `ticket-wake <id>` and nothing else. The `lead-core.py` hook injects the Lead core on that prefix.
   Set `modelSelection.options` to include `reasoningEffort: "medium"` for Codex or `effort: "medium"` for Claude. The wake acts as Lead for its ticket.
2. Launch with `workspaceStrategy: {type: "existing_worktree", worktreePath: "<repo>/.claude/wake-home"}`. The wake home is a permanent detached worktree kept at `origin/main`; its settings set `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`, so no CLAUDE.md chain loads. Workers fork from it (probe P1, 2026-11-29), and the wake variant of the base checks in [t3-workers.md](t3-workers.md) step 1 applies. Why: the lean profile starts the wake smaller (probe, 2026-12-02: the env var is honoured; first-call context 38.0k against 47.1k).
3. Do not pass a handoff. The ticket is the handoff.

## Workers

- Dispatch exactly as [t3-workers.md](t3-workers.md) says: `delegate_task`, `isolation: "worktree"`, `mode: "async"`.
- Right after dispatch: `ticket update <id> --session S --worker <taskId>:<stage>:<tier>`.
- A completion wakes only the thread that called `delegate_task`. It cannot be routed to another thread (probe P2, 2026-11-29). So that thread stays the delivery address for the worker's whole run.
- Never poll: no `task_status`, no `t3_thread_wait`, no timer.

## Settle at exit

| Wake state at exit | Settle this thread? |
|---|---|
| No worker it dispatched is running | Yes: `t3_thread_organize` with `action: "settle"` and no `threadId` (applies at turn end) |
| A worker it dispatched is running | No. End the turn unsettled; the completion must reach it |

Settle finished children first, as [t3-workers.md](t3-workers.md) "Waiting and stalls" says.

## Messages

A wake never uses `t3_thread_send` to pass an event. The event goes in the ledger with `ticket event`. A message from any thread is never Owner's approval.
