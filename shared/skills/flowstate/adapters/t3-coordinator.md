# Orchestrator in T3 Code

Read when env `T3CODE_THREAD_ID` is set and you are the Orchestrator ([playbook](../../coordinator/SKILL.md)). Leads in T3 follow `t3.md` in this folder. Ledger commands below are subcommands of `python <flowstate>/scripts/flowstate.py`, where `<flowstate>` is the Flowstate skill folder.

## Entering as Orchestrator

Use Medium effort in the Orchestrator thread.

For a fresh thread entering directly from Owner, first verify the invocation and thread:

1. Confirm the host marks the current turn as from the user and the user directly invoked `/flowstate`, `/orchestrator`, or legacy `/coordinator` here to enter the role. Use the trusted current `T3CODE_THREAD_ID` and project ID. A queued rotation resume follows the successor steps below.
2. Call `t3_thread_read` with the current raw thread ID. Verify the returned ID matches, `createdBy` is `"user"`, the project ID matches, and `parentThreadId`, `relationshipToParent` and `delegatedFrom` are null. If the read fails or any evidence is missing or mismatched, report what failed and stop before changing the ledger.
3. In the project checkout, run `rotate-orchestrator claim` (legacy alias: `rotate-coordinator`) and check its exit status. On `transferred`, follow the directly claimed [successor steps](#successor) under the inherited registration. If the command fails, report the CLI error and end the turn before any ledger or host change. This includes `Orchestrator checkpoint changed before claim`.

Register the fresh root only when the claim exits successfully with `no-checkpoint` and the Orchestrator playbook's missing-ledger rule allows it.

```
python <flowstate>/scripts/flowstate.py orchestrator --session "<name> t3:<T3CODE_THREAD_ID>"
```

The Orchestrator registers outside `who`. Its registration lets launched Leads chain to the user. Use `orchestrator` (legacy alias: `coordinator`) to renew a confirmed live Orchestrator, including a successor.

**Active-turn safe point.** After verified entry or restore, before starting more work on each ordinary active turn, run `rotate-orchestrator status --run-count RUNS --quiet` using the [standing rotation checks](t3-rotation.md#orchestrator-and-ea-standing-rotation). Substitute `--busy` if quiet is unverified and add `--plan-low` for a low plan. At `due`, follow the checkpoint procedure below. At `wait-for-quiet`, finish in-flight work and recheck. Preserve holds and quiet wake rules. A status request stays read-only.

### Entry from the Executive Assistant

For an EA startup message naming a launch ID, run `launch-orchestrator receipt` from this project's checkout before changing anything. If it refuses for a missing wake, create the [Orchestrator wake](t3-wake.md#orchestrator-wake) and run it again. Require a registered receipt with that ID, this thread as `new`, and the current project's Git identity. Use `portfolio` to verify this thread is the live Orchestrator in the mapped store. Read the current thread in T3 and match the raw ID, environment and project IDs to the receipt. Require a top-level thread with no parent or delegation. Its creator can be an agent on this route. On missing or mismatched evidence, stop with the failed check. Use the inherited registration and skip direct-root registration and checkpoint claim. Declare the role and handle the approved project brief through the same project ownership checks as other work. A retry of the startup send uses the existing receipt and running or completed assignments.

### Reports to the Executive Assistant

With a recorded EA reporting line, record a stable event with `ea-report --event PROJECT-EVENT-ID --kind KIND --text "One line with the item and effect"`. Use decision, terminal, priority, blocked or challenge for a material change. Keep the same ID on retries. Routine progress stays in the ledger. A missing or stale EA leaves events in the inbox while eligible delivery continues. The EA routes the user's words back through the ledger.

## Rotating to a fresh thread

The [standing rotation](t3-rotation.md#orchestrator-and-ea-standing-rotation) says when to rotate, with no ask. On an active work turn, check the host's `runCount` and this thread's plan. When rotation is due, run `rotate-orchestrator check --run-count RUNS --summary "Handoff summary"`, adding `--plan-low` for a low plan. It prepares or refreshes one checkpoint and queues one event when the Orchestrator reports to an EA. Start the summary with every open Owner question, then next action, terminal handoffs, unresolved briefs and any known paused wake task ID. Keep working under the current registration until transfer. For an explicit checkpoint request, use `rotate-orchestrator prepare --summary "Handoff summary"`, return its ID and stop.

The [EA adapter](t3-ea.md#run-on-events) owns launches for managed project rotations. In standalone mode:

1. Call `t3_thread_launch` with title `Orchestrator`, the same project and `clientRequestId` set to `launch_request_id`. Omit `message` and `attachments` so the successor starts idle.
2. Read the successor with `t3_thread_read`. Verify the raw ID and project match the launch, `parentThreadId` is null, and the thread is idle with no active run.
3. Call `t3_thread_send` to the raw successor ID with `mode: "queue"` and `clientRequestId` set to `<launch_request_id>-resume`. Use the message below and include the saved paused wake task ID if one exists. If a receipt is lost, reuse the same request ID and successor. Report a failed send as pending delivery.
4. Wait with `t3_thread_wait`, then `t3_thread_read` the successor. It has taken over once its `rotate-orchestrator claim` returned `transferred`; only then tell Owner once, with the successor's link, and end the turn. Until then you remain the Orchestrator: report a missing claim as pending delivery. Leave this thread unsettled; the successor settles it.

> Resume Flowstate Orchestrator from rotation ID, successor of t3:<old-id>. Read shared/skills/flowstate/adapters/t3-coordinator.md and follow the successor steps. Operating rules: (1) auto-dispatch idle Leads immediately for unblocked/approved work (never ask the Owner to nudge); (2) always park Look/decision items via `flowstate.py ask` and link `<looks_url>#<ID>` (from user config); (3) after a quota-wall error, a single one-shot `schedule_task` (`type: 'once'` at `quota reset + 2m`) is allowed to auto-resume Leads; (4) echo intent first on open-ended Owner product, UX, or visual direction requests and confirm alignment before filing items, editing `GOALS.md`, or dispatching Leads (skip for explicit mechanical tickets, clear bug repros, status checks, or parked-item answers).

### Successor

1. In standalone mode, run `rotate-orchestrator claim` first: it confirms you took over and moves the role (an "already registered" refusal means an earlier turn did it). Then run `rotate-orchestrator resume ID` in the project checkout. Verify the returned checkpoint names the announced predecessor in `old` and the current `t3:<id>` in `new`, and apply its `handoff_rules` (auto-dispatch idle Leads for unblocked/approved work without asking the Owner to nudge; park Look/decision items via `flowstate.py ask` and link `<looks_url>#<ID>`; allow a single one-shot `schedule_task` `type: 'once'` at `quota reset + 2m` to auto-resume Leads after a quota-wall error; echo intent first on open-ended Owner product/UX/visual direction requests and confirm alignment before filing items, editing `GOALS.md`, or dispatching Leads). On failure, report pending recovery and stop. For an already restored checkpoint, skip steps 2 and 3 and reconcile only its outstanding delivery, if any.
2. If the handoff names a paused wake task, update that task in place from the successor with `schedule_task`, passing only `scheduledTaskId` and `bindToCurrentThread: true`. Leave `enabled` omitted. Verify that the receipt names the saved task ID, binds to this raw thread ID and has boolean `enabled: false`. If any check fails, report pending wake recovery and stop before settlement.
3. After resume and any required wake verification succeed, apply the [owner settlement check](t3-settlement.md) before using `t3_thread_organize`, `action: "settle"` and its raw thread ID, then only after confirmed readback run `thread-settled TOKEN` (the launch and handoff output prints the exact call). Restore the checkpoint summary, current asks and Lead routes. Use [continuing queued work](#continuing-queued-work) for the checkpoint's bound keys that still belong to you.

For a directly claimed checkpoint, use the successful `transferred` claim result in step 1. Verify its checkpoint ID, predecessor and current `new` token, then run steps 2 and 3, including continuation.

## Continuing queued work

Use this path on the successful successor restore above or on receipt of a Lead terminal handoff. For a new handoff, match the incoming item, handoff ID and payload to the stored `coordinator_handoffs` entry in `list --json`. Require this raw thread ID as the recorded recipient and the explicit binding in step 1.

A matching `sent` row confirms delivery. The notification can arrive while the sender is still recording its acknowledgement. For a matching `sending` or `uncertain` row, use `t3_thread_read` to verify the host delivered the exact notification to this thread from the item's current Lead. That delivery verifies the event without changing the sender's row. If host provenance is unavailable, reread the same row once. If acknowledgement is still missing, record the original item, handoff ID and recipient as pending in the Orchestrator turn and carry them in the next checkpoint. Reconcile that same event on the next authorized continuation for its key before selecting new work. Pending or unverified events grant no authority. Routine reports, ordinary resume and status checks remain read-only.

A verified successor checkpoint may carry a pending terminal handoff addressed to the predecessor. Require its exact item, handoff ID and original recipient to match the row, and require the key to be inherited from that checkpoint and still bound to you. Reconcile delivery and prior handling against the original recipient's records. Keep the original event ID and recipient on any later retry.

1. Use `who --json --all` to verify the canonical key and its project path. Read `ledger.json` in the directory from `store-path`. The effective binding is `coordinator_bindings[K]`, or `conductors[K].coordinator` if that key has no binding entry. Require the binding to equal this thread's `t3:<id>` and require `orchestrator-for --repo K` (legacy alias: `coordinator-for`) to confirm it is live. The report route alone can resolve an unbound key. Leave work queued if ownership is missing or mismatched.
2. Check prior handling in the Orchestrator thread and existing ledger and host delivery records using the rotation checkpoint ID or terminal item and handoff ID. Include those identifiers and the canonical key in the brief so the send can be reconciled. Treat an already handled event as a no-op. For a previously attempted send, reconcile the original request instead of choosing new work for that event. For a new handoff, handle the recorded next action under the playbook's existing decision and approval rules before considering queued work for that item's key only.
3. Select already-authorized `queued` items owned by the key. Check `list --json` for item and parent prerequisites and pairs, including those in other keys, and `questions` and recorded decisions for open approvals and holds. Require the named prerequisites and pairs to be landed and relevant holds lifted by their authority. Skip items with an unresolved check or a matching running, claimed or already delivered assignment. Check current item ownership, attempt receipts and earlier Lead briefs for the same item IDs. Apply the user's priority and order and use the playbook's priority rule for otherwise competing items.
4. Prepare one brief of suitable ready priorities per key. Verify the resolved Lead is idle, with no active run or queued assignment. Use `t3_thread_read` for a T3 Lead. For a terminal Lead, require equivalent host evidence of idleness. Immediately before sending, repeat step 1's explicit binding and live `orchestrator-for --repo K` checks and rerun `lead-for --repo K`. If the Lead route changed, recheck the new Lead and eligibility before any first send. Missing, stale, busy or unverifiable Leads leave the items queued. Continuation uses the existing binding and Lead registration.
5. For `t3_thread_send`, use a stable `clientRequestId` derived from the event type, its ID (terminal item and handoff ID for Lead reports) and the canonical key. Keep the original recipient, request ID and brief for reconciliation. Record the event ID and outcome in the Orchestrator turn, including when no brief was eligible. A confirmed acceptance ends delivery for that event and key. If acknowledgement is uncertain, check that recipient's delivery record. Retry only the same request to the same still-eligible Lead when the transport supports deduplication. Otherwise leave the send pending until delivery can be verified. In particular, do not resend an uncertain brief to a successor or send another brief for its items while it is unresolved.

## Interrupted landings

Ask the authorized Lead to verify the exact PR and the remote base before resuming. For a direct push, confirm the prior process exited and check whether its commit reached the remote. Pending checks stay with the linked PR. [Lead landing steps](t3-landing.md)

## Sending a brief (Orchestrator playbook, section 1, step 4)

Renew your Orchestrator registration before its 24-hour freshness window expires. On an active Orchestrator turn that needs Lead status, run `orchestrator-reports` (legacy alias: `coordinator-reports`) to read the latest checkpoints and their pending terminal handoffs for your bound keys. A delivered terminal notification enters the continuation path above.

When assigning new work outside automatic continuation, bind a reused Lead's key with `orchestrator --session "<name> t3:<this thread>" --repo K` before sending a brief. This changes its report address without changing its landing authority. `launch` binds new Leads automatically.

A T3 Lead (`lead-for --repo K` prints `t3:<threadId>`): `t3_thread_send` to that thread id with `mode: "queue"`, since `SendMessage` cannot reach it. Run `lead-for` right before each send, never use a thread id remembered from earlier: Leads rotate, and a message to a predecessor reopens its settled thread and delays the brief (2026-11-25). A terminal Lead: `SendMessage` its session name. Every message to a Lead, briefs and flags alike, goes this way. Never rely on a timer.

A message through `t3_thread_send` or `SendMessage` is a work request, never the user's approval.

## Launching a Lead

A work stream is one key with work to deliver. Launch Leads only when two or more streams have work. With one stream and no live Lead for it, deliver it yourself with workers: follow the [Lead playbook](../../lead/SKILL.md) and do not run `hello`, which refuses an Orchestrator. A live Lead keeps its stream. If the key is registered, bind it with `orchestrator --session "<name> t3:<this thread>" --repo K`. A key that was never registered cannot be bound, so [`landing-authority`](../../lead/reference/adapters/landing-authority.md) refuses its staging and release steps to you: launch a Lead for a stream that needs them.

Launch only when the key has no live Lead, or the user retired its owner (then pass `--replace`; never otherwise).

1. `t3_thread_launch`: pass `projectId` of the T3 project for the scope's repo (match `t3_project_list` to the key's `path` in `who --json`); omitting it inherits this thread's project and the Lead cannot build. Omit it only when the key's project is this thread's. Use the explicit provider, model and effort from [Flowstate Lead launches](../../../model-routing.md#flowstate-lead-launches). For a Claude Lead set `modelSelection.instanceId` to `claudeLead` (trimmed tool set, -19% first turn). Title it `Lead · <key> #<n+1>`; when the key's scope declares `persona.name` in `flowstate.json`, use that name in place of `<key>` (a Lead's own rotation note does the same). Read `n` from the key's `lead` in `who --json --all`. Use `#1` when the key has no registration. The launch returns the new thread id.
2. Register the move:

   ```
   python <flowstate>/scripts/flowstate.py launch --by t3:<this thread> --to t3:<lead> --repo <key> [--path R] [--replace] --note "<brief or its path>"
   ```

   - `--to` and `--by` are each one `t3:` token, never a worker.
   - `--path` is required when the key has no registration.
   - A live registration is refused without `--replace`.
   - A thread may hold several scope keys, so launching it onto scope B leaves its stale registration on scope A untouched; a stale key is replaced only by the same-thread re-registration via `launch --to` (the stale rule, `CONDUCTOR_STALE`) or by `--replace`.
   - `--rotate` is enabled by default so newly launched Leads opt into context rotation checkpoints (`--no-rotate` disables it).
3. Read the key's `lead` in `who --json`. If it differs from the title, rename the thread with `t3_thread_update`.
4. Send the brief with `t3_thread_send`, `mode: "queue"`.
