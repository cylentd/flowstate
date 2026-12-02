# Continuous mode

Work on real events: worker completions, recorded answers and incoming requests. When nothing is runnable, end the turn without scheduling a timer.

## Never end a turn idle

Before ending a turn, one of these holds:

- A worker is running. Its completion wakes this thread.
- The board has nothing left that can go without the user. Note that in the ledger in one line.

Otherwise start the next item ([loop](reference/loop.md), "New work"), then end the turn.

- An item that needs the user is parked: `ask` with a) b) c) options. Then move on to the next item.
- Never end a turn on a menu, "reply 1/2/3" or "reply X". Under "go with your recommendation", start the work. "Next: #N, unless something else ranks first" is a menu too: start #N.

## Restarting a Lead

**Plain Claude Code** (no way to launch a thread): when context runs high, make every ledger note current, record "clear needed" in the ledger, and ask the user to clear. After the clear, read `brief --repo <key>`, then follow "Recovery" below before acting.

## Recovery

After a compact, a clear, a restart or a takeover, the ledger and the verdict store are the truth; this thread's memory of them is not.

| Situation | Do, in order | Never |
|---|---|---|
| **Taking over items** another Lead or an earlier context owned | Read the ledger note of each item now yours. An item whose note says review blocked or failed goes back to review | Land or accept an item on the strength of another item's "ready" |
| **A retry** the user allowed | Run that one stage once more, as the user stated it. If it fails again, record the failure in the ledger and park it for the user | Rerun stages already accepted, retry twice, or switch model or provider without being asked |
| **Resuming** after a failed independent verdict | Restore the unresolved finding to the ledger note, get correction evidence from a builder, then a fresh independent review (and QA) of the corrected branch | Accept the work, or skip the review, because the finding is no longer in context |

`verdict.py check` and `land.py --dry-run` show the recorded review and QA state for the current HEAD.

**A host that can launch threads** rotates to a successor instead. The old thread moves the key; the successor never takes it on its own launch message. Session tokens use the host's form; the CLI accepts `t3:<thread id>` and reads the calling thread from `T3CODE_THREAD_ID`.

**Old thread:**

1. **Handoff.** Write at most 15 lines to the ledger: the Coordinator id from `coordinator-for --repo K` (or `coordinator: none`), running items, parked items, the next 3 items, open decisions. Make every ledger note current first.
2. **Successor.** Launch a thread in the same project titled "Lead · <scope> #<n+1>", where n is this thread's `lead` in `who --json`. Message: `/lead <scope>`, then "successor of <old session id>; read handoff <ref>".
3. **Move the key.** `flowstate.py handoff --from <old> --to <new> --note <ref>`, each exactly one session token. This is the old thread's consent; it refuses a `--to` that is already registered. A thread holding several keys runs it once per key with `--scope <key>`.
4. **Settle.** End with one line naming the successor. After that, forward any late worker completion or question to the key's current owner (`who --json`) and do no other work.

**Successor, first turn:** it proceeds only if `who --json` lists its own session as K's live registration with `predecessor` set and `chain <its token>` exits 0. Otherwise it stops and notes the failed chain in the ledger. Then it:

1. Runs `takeover --repo K`: it checks the chain and prints the Coordinator, the handoff, open asks, running items and the brief in at most 25 lines.
2. Lists the running items for K (`list --repo K --running`) and checks each worktree for commits and each ledger note. Reconcile already-finished workers once; never redispatch merely because ownership moved.

`chain` accepts only a root the user marked with `hello --root` (or a registered Coordinator), and never a worker thread. A thread can mark only its own registration a root. The CLI enforces both only when the host sets `T3CODE_THREAD_ID` ([trust boundary](../flowstate/README.md#trust-boundary)).
