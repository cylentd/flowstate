# T3 remote receipts (host adapter)

Host-specific steps for the remote worker flow in [attempt-receipts](../../attempt-receipts.md#remote-worker-linked-host). The trust rules and the import comparison live in that file; this page only names the T3 tools and variables.

- **Import metadata.** From the T3 delegate response and `t3_thread_read` on the worker thread, read the environment, worker thread ID and worktree path. For an `mcp:launch:` worker or a plain `mcp:<uuid>` worker (the delegator is required for both), pass `delegatedFrom.threadId` (the ID string, not the whole `delegatedFrom` object) from `t3_thread_read` as `--delegated-from LEAD_THREAD_ID`. The thread that runs `attempt-start --remote-environment` (or `attempt-remote-assign`) must also dispatch the worker. Use T3 metadata for these values.
- **Linked worktree handoff.** If `delegate_task` refuses worktree isolation on the linked environment, the worker calls `t3_worktree_status` and then `t3_worktree_handoff` before checking in. T3 marks the delegate completed at that turn. Read the worker thread itself with `t3_thread_read` for its metadata and final receipt. This handoff behavior was verified on 2026-12-16.
- **Worker thread ID.** The worker's thread ID is the `T3CODE_THREAD_ID` environment variable in the worker session.
- **Settling a launched worker.** Tell the worker to leave its thread open and end its reply with the line from `attempt-remote-deliver`. After importing the receipt, the owner follows [T3 settlement](../../../flowstate/adapters/t3-settlement.md).
- **First live run check.** Confirm that `T3CODE_THREAD_ID` equals the delegate's child thread ID before trusting the receipt.
