# T3 Code adapter: wake trigger ([t3-start.md](t3-start.md) step 4)

For a Codex rotation, rebind the existing wake task in place. [Successor startup](t3-successor.md#codex-rotation-id)

Part of the [T3 adapter](t3.md). Only when the user config sets `looks_url` ([Flowstate page adapter](flowstate-page.md)). The page's Send posts to `<store>/wake/K.url` so an idle thread starts a turn. The trigger is bound to the thread that made it, so skip this step only when `<store>/wake/K.thread` holds this thread's `T3CODE_THREAD_ID`. Otherwise delete the old task, make a new one and overwrite all three files. A legacy handoff successor's `digest` prints `wake-task: TASK_ID` (read from `K.task`): call `delete_scheduled_task` with that ID. Only when `digest` prints no `wake-task` line, `delete_scheduled_task` any task `list_scheduled_tasks` shows titled `look page answers: K` (its output is large). Call `schedule_task` with:
- `title: "look page answers: K"`
- `schedule: {type: "webhook", dedupe: {coalesceWindowSeconds: 60}}` (no `coalesceKey`: T3 rejects a literal one with "Expected filter", verified 2026-12-03)
- `bindToCurrentThread: true`
- the prompt "Answers arrived from the look page. Act on them now: the Flowstate page adapter, 'Answered on the page', for K."

Write the returned `webhookUrl` as the only line of `K.url`, and `T3CODE_THREAD_ID` as the only line of `K.thread`, and the returned `scheduledTaskId` as the only line of `K.task` (an ID, not a secret). `K.url` holds a token: never print it in a reply, a note or a commit. No `webhookUrl` (T3 remote access off): say so once through the Orchestrator and carry on.
