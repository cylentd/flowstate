# T3 Code adapter: wake trigger ([t3-start.md](t3-start.md) step 4)

For a Codex rotation, rebind the existing wake task in place. [Successor startup](t3-successor.md#codex-rotation-id)

Part of the [T3 adapter](t3.md). Only when the user config sets `looks_url` ([Flowstate page adapter](flowstate-page.md)). The page's Send posts to `<store>/wake/K.url` so an idle thread starts a turn. The trigger is bound to the thread that made it, so skip this step only when `<store>/wake/K.thread` holds this thread's `T3CODE_THREAD_ID`. Otherwise delete the old task, make a new one and overwrite all three files. A legacy handoff successor's `digest` prints `wake-task: TASK_ID` (read from `K.task`): call `delete_scheduled_task` with that ID. Only when `digest` prints no `wake-task` line, `delete_scheduled_task` any task `list_scheduled_tasks` shows titled `look page answers: K` (its output is large). Call `schedule_task` with:
- `title: "look page answers: K"`
- `schedule: {type: "webhook", dedupe: {coalesceWindowSeconds: 60}}` (no `coalesceKey`: T3 rejects a literal one with "Expected filter", verified 2026-12-03)
- `bindToCurrentThread: true`
- the prompt "Answers arrived from the look page. Act on them now: the Flowstate page adapter, 'Answered on the page', for K."

Write the returned `webhookUrl` as the only line of `K.url`, and `T3CODE_THREAD_ID` as the only line of `K.thread`, and the returned `scheduledTaskId` as the only line of `K.task` (an ID, not a secret). `K.url` holds a token: never print it in a reply, a note or a commit. No `webhookUrl` (T3 remote access off): say so once through the Orchestrator and carry on.

## Orchestrator wake

An Orchestrator needs its own trigger, or a page answer reaches it only when the page server has a T3 CLI. K is `orchestrator-<T3CODE_THREAD_ID>`, with every character other than letters, digits, `_`, `.` and `-` replaced by `-`; `orchestrator --session` and an Orchestrator transfer print it in their `wake not bound` line. Follow the steps above with the prompt "Answers arrived from the look page. Run `questions` and `answers --since` your last sweep, then nudge each Lead that has not acted." A successor deletes the predecessor's task from its own `K.task`.

A usable binding is all three files: this thread in `K.thread`, a relay URL in `K.url`, a task ID in `K.task`. Without it `rotate-lead restore` and `launch-orchestrator receipt` fail; create the trigger and rerun. Pass `--without-wake` only when T3 returned no `webhookUrl`.

A `wake not bound` line from `launch-orchestrator register`, `hello`, `handoff`, `launch` or a transfer names a thread that has no trigger yet: that thread creates one.
