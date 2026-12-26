# T3 Code adapter: rotation successor, first turn

Part of the [T3 adapter](t3.md). The predecessor or its bound live Orchestrator has already transferred the key for a Codex rotation. The predecessor runs the legacy Claude handoff. Read the key K from the startup message and verify the registration through the digest. [T3 rotation](t3-rotation.md)

Read the [successor card](successor-card.md) first. It replaces the Lead playbook, `t3-workers.md` and `model-routing.md` at startup, and names each full file to open when its step comes up.

Run `digest --repo K --session t3:<id>` first, alongside `ListAgents`. Proceed only if `digest` exits 0 and its `registration:` line names this `t3:<id>` with `predecessor` set. On a non-zero exit, stop and tell the Orchestrator (the user for a user-started thread).

## Codex or Antigravity rotation ID

Before binding anything, run `rotation-check` without arguments. Require `verified`, action `restore`, this thread, and the same scope, checkpoint ID, predecessor and wake task as the handoff. Report any mismatch to the Orchestrator and stop. A Claude handoff has no rotation ID and uses the separate steps below.

1. If the transfer named a wake task, update that exact task with `schedule_task`, passing only `scheduledTaskId` and `bindToCurrentThread: true`. This preserves the enabled state and webhook URL. Run `rotate-lead --repo K bind ID --task TASK --bound-thread THREAD` with its receipt fields. If the receipt names a different task or thread, report the failure and leave the checkpoint pending.
2. Run `rotate-lead --repo K restore ID`. If it refuses for a missing wake, create the [wake trigger](t3-wake.md) and run it again. On `restored`, reconcile the returned item IDs, open attempt IDs and next actions with the digest before continuing. Reuse the existing attempts. On `already-restored`, end this replay turn. If the first restore result was lost, inspect the ledger and existing attempts before the Orchestrator authorizes any retry of the work.
3. Keep the existing wake task even if it is paused. Skip the wake creation and deletion procedure below for this rotation.

## Claude handoff

1. Read the registered handoff (use the launch reference for an inline handoff) and the rules listed in the digest. Check each running item's one checkout path and [reconcile inherited work](../reference/startup-reads.md).
2. Run `hello --repo K --session "<name> t3:<id>"` with `t3:<id>` from the digest's `registration:` line and `<name>` from the first line of `ListAgents` ("This session is <name>", no spaces). The merge keeps `rotate`, `path`, `predecessor` and the root mark.
3. Rebind the wake trigger if user config sets `looks_url` ([t3-wake.md](t3-wake.md)). Delete the old task by the ID on the digest's `wake-task:` line with `delete_scheduled_task`. Call `list_scheduled_tasks` only when the digest has no such line.

Keep Orchestrator IDs out of handoffs. Follow [the T3 reporting rules](t3.md) for routine reports and actionable messages. Continue as Lead and rerun `chain` before each land ([t3-landing.md](t3-landing.md)).

Every turn rereads the whole context. Make independent calls in parallel. Use brief, report and checkout paths from the digest or the handoff's running-item lines. Never search the disk for them.

Audit (2026-12-03). Startup before the digest took a median of 24 turns, about a fifth of a Lead session.
