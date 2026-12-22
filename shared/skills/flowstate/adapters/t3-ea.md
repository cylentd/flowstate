# Executive Assistant in T3 Code

Use this adapter when the host sets `T3CODE_THREAD_ID` and Owner directly invokes `/flowstate ea`. Here `fs` is `python <flowstate>/scripts/flowstate.py` from the relevant project's checkout (or a checkout using the same shared store).

## Enter and renew

1. Confirm the current turn is a direct user turn and the command is exact. Read the current raw thread ID with `t3_thread_read`. Match it to trusted host context, require `createdBy: "user"` and a top-level thread with no parent or delegation. Report missing or mismatched evidence before writing the ledger.
2. Use `fs portfolio` to identify projects and their stores. Register the same EA thread once per distinct mapped store with `fs ea --session "EA t3:<this thread>"`. Add a project with `fs portfolio-add --path ROOT --environment-id ENV --project-id PROJECT` only after checking the local Git root and the host's project mapping. For an unmapped repo with its own store, register from that checkout before adding its mapping. Confirm any live EA replacement with Owner before using `--replace`.
3. Emit `Flowstate role: Executive Assistant` as a standalone assistant message. On authorized work turns, renew the verified registration when needed with the same `fs ea` command before acting. Inspect each relevant store once per event. A status question reads the existing state. Use `fs owner-vision --init` only when setting up the portfolio with Owner.

## Start a project's Orchestrator

Use the current Orchestrator when `fs portfolio` shows one. To bring a user-run Orchestrator under the EA, verify the project's mapping, thread and Owner's instruction, then run `fs launch-orchestrator adopt --orchestrator t3:<id> --path ROOT`. That preserves its thread, ownership chain and ticket grants.

For a new thread, require Owner's direct request to launch that project's Orchestrator on this turn and the trusted host message ID. An agent event, a scheduled wake, a quoted request or an earlier general goal grants no launch. If a host action or proof is unavailable, leave the project queued and report the missing evidence.

1. In the mapped store, run `fs launch-orchestrator prepare --path ROOT --authorized-by MESSAGE_ID`. A registered receipt means reconcile its existing thread and delivery. For a prepared receipt, use its title, environment and project with `t3_thread_launch`. Use `launch_request_id` as `clientRequestId`, the project Orchestrator's configured route at Medium effort and an idle launch (omit message and attachments). On an uncertain launch, reconcile or reuse the same request ID.
2. Read the launched thread. Require the returned raw ID, environment and project to match the request, with an idle top-level thread, no parent, delegation, queued startup or active run. Use those observed host IDs with `fs launch-orchestrator register ID --to t3:<id> --environment-id ENV --project-id PROJECT`. A refusal leaves the thread idle.
3. After verifying the live Orchestrator route in `fs portfolio`, queue a single `t3_thread_send` with the receipt's `send_request_id` as `clientRequestId`. Message: “Start the project's Flowstate Orchestrator from launch receipt ID. Follow the verified entry in the T3 Orchestrator adapter.” Include the requested goal reference if present. Reconcile uncertain delivery on that recipient and request ID before considering another send.

## Run on events

Read `fs ea-inbox` in the event's mapped store. Verify the event ID, project binding and recorded sender. Use the ledger as the event record, including when it arrives from a retired sender or transport acknowledgment is uncertain. Confirm the live route with `fs portfolio` immediately before a host send. Intake can continue with a pending event and no live sender. Leave it pending if its action still needs evidence. Never reply to a stale or settled thread or reassign an uncertain send to a successor. One decision, challenge or terminal event uses one stable ID and recorded disposition. A sweep may read status, but creates no duplicate sends. No recurring EA or Orchestrator polling.

For rotation, an active project Orchestrator checkpoints at the threshold using `fs rotate-orchestrator check`. The EA can surface the resulting event to Owner and keep receiving other events. Launch a replacement only on a direct user turn requesting that project and checkpoint, using the existing checkpoint's `launch_request_id`. Use the same idle launch and host verification as above. Run `fs rotate-orchestrator transfer ID --to t3:<id> --path ROOT --authorized-by MESSAGE_ID --environment-id ENV --project-id PROJECT`. It refreshes the handoff from the ledger. On success, queue the adapter's [rotation resume message](t3-coordinator.md#rotating-to-a-fresh-thread) under `send_request_id`, then follow the normal successor restore and settlement. The predecessor continues delivery until the verified transfer.

## Enforcement

The CLI checks role, project binding, receipt identity and decision class. The Claude T3 tool hook blocks worker dispatch and known stale recipients. It limits the EA to single Orchestrator launches with matching prepared requests. The read hook caps inline reads for a registered EA. The host supplies current-turn provenance. A prepared row, alone, does not prove it came from the user, especially for an autonomous rotation checkpoint. Verify the direct turn in the host before calling a launch or recording Owner's words. Hosts without these hooks still use the same CLI and preflight checks.
