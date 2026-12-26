# T3 Lead rotation

Part of the [T3 adapter](t3.md). K is this thread's ledger key ([t3-start.md](t3-start.md)).

Registering a Lead with `--rotate` (or launching it via `flowstate.py launch`, which enables `--rotate` by default) opts it into saving a rotation checkpoint in the ledger at the context threshold. A Lead in the compact-once trial compacts the first time ([context rotation](../../lead/reference/adapters/context-rotation.md)).

Owner's standing request covers a Lead rotating at its context threshold, including the new top-level thread a successor needs: launch it without asking. If the launch tool is missing or refuses, save the checkpoint and record a terminal `orchestrator-report` naming the pending launch and handoff path ([Claude standing Lead](#claude-standing-lead)) before ending the turn.

## Orchestrator and EA standing rotation

Owner approved this on 2026-12-26: an Orchestrator or the EA rotates to a fresh thread of its own role without asking. Pass `standing-rotation-2026-12-26` as `--authorized-by` to `launch-ea prepare`, `ea --replace --from-ea` and `rotate-orchestrator transfer`. It authorizes nothing else: replacing a role for any other reason, changing routing settings and exceeding a limit still need Owner.

1. **Due** at 200 host runs in the thread (`runCount`), or when the thread's plan is running low.
2. **Wait for a quiet moment:** the thread being replaced has no delegated run, landing or background command in flight.
3. **Start the successor on the plan with the most quota left** (`flowstate.py route <job>` lists each plan), on a route the role allows.
4. **Hand off** with every open Owner question first (`flowstate.py questions`).
5. **Stay in charge** until the successor confirms it took over.
6. **Tell Owner once,** with the link to the new thread. The thread that launched it does this.

An EA successor also moves the daily 01:39 PT review task to itself: find it with `list_scheduled_tasks`, then call `schedule_task` with only `scheduledTaskId` and `bindToCurrentThread: true`.

## Codex and Antigravity standing Leads

Both Codex and Antigravity (Gemini) standing Leads read live context usage and strong native session identity from T3's local `statev2.sqlite` projection: Codex from the running turn's `tokenUsage`, and Antigravity from the active provider thread's `contextUsage` (with a fail-closed fallback to the unambiguous `brain/<nativeId>/.system_generated/logs/transcript.jsonl` when `contextUsage` is absent). Both use the same 150k idle / 190k running thresholds and fail closed with `context-unverified` when usage or native session identity cannot be verified.

If preparation reports a missing wake task ID, find the existing task in this T3 project. Match the wake title and the thread in `K.thread`. Record the task ID in `K.task` only when there is one match, then retry preparation. If the match is ambiguous, report the missing binding to the Orchestrator.

Make the running items' next action and paths current in the ledger. Run `rotate-lead --repo K prepare`. Continue normally on `below-threshold`, `not-opted-in` or `context-unverified`. Check again at the next checkpoint when T3 cannot verify context usage and native session identity together. A `context-unverified` result with an ID means that checkpoint is still pending and dispatch stays paused: run `prepare` again later. On `rotate`, keep the rotation ID and follow the path selected by the returned request ID. Dispatch stays paused until restore or cancellation.

The live Orchestrator explicitly bound to K can run `rotate-lead --repo K cancel ID` while the checkpoint is pending and before any transfer or restore. The ledger retains the checkpoint with the Orchestrator and time of abandonment. Late transfer and restore requests for that ID are refused. Dispatch can resume under the usual context thresholds, and a later rotation gets a new ID.

On `restore-required`, run `rotation-check` in this thread. It reads the caller from T3 and finds its one pending Lead checkpoint in the ledger. It takes no arguments and changes nothing. Compare the returned thread, scope, ID and action with the startup request. On a mismatch or refusal stop and report it. Never queue another refresh to recover a failed restore.

### Refresh the current thread

1. When prepare returns `send_request_id`, call `t3_thread_send` with your current raw T3 `threadId`, `mode: "queue"`, `freshContext: true` and the returned `send_request_id` as `clientRequestId`. Send the returned `message` unchanged: it tells a session with no memory its role and the restore command. End the current turn after T3 accepts it. If the send receipt is lost, reconcile or retry with the same request ID.

2. T3 labels even self-sends as agent messages. Run the read-only `rotation-check` first. On a verified match run `rotate-lead --repo K restore-in-place ID` in this same turn. Both commands check that this Lead's active run started with a fresh context, a strong new native session and the checkpoint's own request sent by this very thread. Restore repeats the check under lock. On `restored`, read the Lead digest and reconcile returned items, open attempts and next actions before dispatch. On `already-restored`, end the replay turn. On refusal, report the checkpoint and T3 delivery evidence to the live Orchestrator.
3. Keep the registration, work and wake task on the current thread. The wake keeps its enabled or paused state. After 10 completed refreshes on this thread, the next checkpoint selects a successor.

`idle-check` lists unrestored checkpoints after 5 minutes. The scheduled wake distinguishes a finished refresh run that missed restore from an earlier alert about preparation. The bound Orchestrator checks the thread and cancels only if restore cannot happen and the checkpoint has not transferred. For a transferred checkpoint, inspect the successor and its wake binding. Never launch a second successor.

After restore or cancellation, check for actual work. A message receipt, heartbeat or cleared checkpoint proves none. After 5 minutes with outstanding work, `rotation-progress` asks the Orchestrator to verify a new attempt, an owned item start or action, or report the blocker. Reconcile any work done outside the ledger before dispatching. For a managed Orchestrator transfer, the EA checks a missing settlement acknowledgement after the same grace period. The EA's own successor uses [verified EA entry](t3-ea.md), with the predecessor remaining in charge until registration.

### Transfer to a successor

1. When prepare returns `launch_request_id`, launch an idle top-level thread in this project. Pass `launch_request_id` as `clientRequestId`, omit the message and attachments, and inherit the runtime mode. Reuse the launch request ID if the receipt is lost. [Lead model route](../../../model-routing.md#flowstate-lead-launches)
2. After the launch, the predecessor or the live Orchestrator explicitly bound to K runs `rotate-lead --repo K transfer ID --to t3:<successor-id>`. This moves the predecessor's registration, items and ticket leases. Either caller can send the queued startup message below using the returned `send_request_id` as `clientRequestId`. Include the returned wake task ID if present. The successor rebinds that same task and preserves its paused state. If a receipt is lost, retry with the same successor and send request ID. On refusal, report the rotation ID and failure to the current Orchestrator.
3. After T3 accepts the send, settle the predecessor using `t3_thread_organize` with `action: "settle"`. When the Orchestrator completes the transfer, pass the predecessor's raw T3 `threadId` without the `t3:` prefix. When the predecessor completes the transfer, omit `threadId` to settle at turn end. Then run `thread-settled TOKEN` for the predecessor; the launch, handoff and transfer output prints the exact settle call, and `idle-check` flags the thread until you do. Follow the late-delivery rule below for future messages.

> Run `flowstate.py rotation-check` first. On a verified match for Lead K, rotation ID, action restore and predecessor t3:<old-id>, follow adapters/t3-successor.md. On refusal report the mismatch and stop.

## Claude standing Lead

**When you cannot launch the successor** (the launch tool is missing or refuses, so step 2 below is unavailable), ending the turn with "the Orchestrator rotates this Lead" tells nobody: the scope sits idle until someone notices. Before ending the turn, write the handoff (step 1) and record a terminal report: `orchestrator-report ID --text "Result" --handoff RUN --next-action "Launch the successor with handoff <path>"`. The command queues it to the live Orchestrator and keeps it in the ledger. The `lead_reply.py` guard accepts rotation wording only after that report, or a recorded successor transfer, exists, and blocks the reply otherwise.

**Old thread:**

1. **Handoff.** Write at most 15 lines to the ledger: running items, parked items, the next 3 items, open decisions. Each running item is one line: `#ID`, attempt id, `checkout=`, `brief=`, `report=` (quote spaces). The successor reads those paths instead of searching the disk for them. Make every ledger note current first. Delivered worker reports need no copy: `digest` points to them.
2. **Successor.** `t3_thread_launch` in the same project, with this thread’s runtime mode. Select the provider, model and effort using [Flowstate Lead launches](../../../model-routing.md#flowstate-lead-launches). Title it "Lead · <scope> #<n+1>", where n is this thread's `lead` in `who --json --all`. Never title it "Conductor". A Lead the user starts by hand registers with a fresh `hello`, which restarts the scope at #1. Message: `Resume Flowstate Lead <scope>, successor of t3:<old id>; read handoff <ref>. Read adapters/t3-successor.md.` Do not start it with `/lead`, which loads the whole playbook. The result gives its thread id.
3. **Move the key.** `handoff --from t3:<old> --to t3:<new> --note <ref>`. This is the old thread's consent; it refuses a `--to` that is already registered. It prints `lead <m>`, the successor's number; if m differs from the title's, rename the successor with `t3_thread_update`. A thread holding several keys rotates every one: steps 1 to 3 once per key, each to its own successor, with `--scope <key>`.
4. **Stop the heartbeat and settle.** Retire any legacy interval timer for this scope and its aliases as in [t3-start.md](t3-start.md) step 5. Call `t3_thread_organize` with `action: "settle"` and no `threadId` (it applies at turn end), then end with one line linking the successor. Nothing else settles an old thread. Run `thread-settled TOKEN` for this thread after the call; the handoff output prints the exact settle call. It also prints each `unacted answer:` line for the scope (an answer no one has acted on); copy those lines into the handoff note so the successor acts on them first. `launch --replace` prints the same lines.
5. **After that,** if a worker finishes in the old thread, resolve its scope from its task ID and read the current owner with `lead-for --repo <scope>`. Forward the completion (scope, task ID, result reference) with `t3_thread_send` to that owner before re-settling. Do not start work here. If routing or delivery fails, report the undelivered event rather than settling silently. The owner checks its ledger for that task ID before acting; an already processed completion is a no-op. Forward late briefs and questions to the current owner with a pointer back. Ignore empty wakes and re-settle; do no other work.

   Every turn here re-reads the whole old context, so a forward takes two turns: `lead-for`, then `t3_thread_send` and `t3_thread_organize` settle as parallel calls, with no reply text. If `lead-for` fails, reply with the undelivered event and do not settle. If the send fails, the settle has not yet applied (it takes effect at turn end), so reply with the undelivered event in that same turn.

The successor's first turn is [t3-successor.md](t3-successor.md).

A session with no T3 tools (a CLI Lead) has no scheduled tasks or thread launch: it ends with "Next task: /clear first" at the guard's threshold.
