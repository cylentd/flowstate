# T3 remote receipts (host adapter)

Host-specific steps for the remote worker flow in [attempt-receipts](../../attempt-receipts.md#remote-worker-linked-host). The trust rules and the import comparison live in that file; this page only names the T3 tools and variables.

- **Import metadata.** From the T3 delegate response and `t3_thread_read` on the worker thread, read the environment, worker thread ID and worktree path. For an `mcp:launch:` worker or a plain `mcp:<uuid>` worker (the delegator is required for both), pass `delegatedFrom.threadId` (the ID string, not the whole `delegatedFrom` object) from `t3_thread_read` as `--delegated-from LEAD_THREAD_ID`. The thread that runs `attempt-remote-assign` must also dispatch the worker. Use T3 metadata for these values.
- **Linked worktree handoff.** If `delegate_task` refuses worktree isolation on the linked environment, the worker calls `t3_worktree_status` and then `t3_worktree_handoff` before checking in. T3 marks the delegate completed at that turn. Read the worker thread itself with `t3_thread_read` for its metadata and final receipt. This handoff behavior was verified on 2026-12-16.
- **Worker thread ID.** The worker's thread ID is the `T3CODE_THREAD_ID` environment variable in the worker session.
- **Settling a launched worker.** A top-level `t3_thread_launch` worker stays unsettled, unlike a `delegate_task` child. Put this in the brief as the worker's last step: after `attempt-remote-deliver` prints its line, call `t3_thread_organize` with `action: "settle"` and its own `T3CODE_THREAD_ID`. Settling applies at turn end, so the printed line still ends the reply.
- **First live run check.** Confirm that `T3CODE_THREAD_ID` equals the delegate's child thread ID before trusting the receipt.
