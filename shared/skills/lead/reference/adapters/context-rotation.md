# Local conductor context management

From 100k context, the hook tells the Lead to save state to the ledger and vision files every 25k. At 150k, or 190k with a running ledger item, the hook prompts a clear or points a T3 Lead registered with `hello --rotate` to the rotation procedure. Follow the adapter for the launch and transfer steps. [T3 rotation](../../../flowstate/adapters/t3-rotation.md)

A Lead that cannot launch its successor must still tell the Orchestrator before ending the turn: `orchestrator-report` with `--handoff` and a `--next-action` naming the successor launch and handoff path ([mechanism](../../../flowstate/adapters/t3-rotation.md#claude-standing-lead)). Saying "the Orchestrator rotates this Lead" in chat is not a report.

`conductor-read-cap.py` denies a conductor's unranged read of a file over 40 KB, and a Glob into the ledger store (`flowstate.py list --repo K --running` or `brief` answers it).

Trial (Owner, 2026-12-03): a Claude Lead on a key in `FLOWSTATE_COMPACT_FIRST` (default `demo-app`) compacts once before its first rotation: at that line the hook tells it to queue `/compact` to its own thread with `t3_thread_send`, then re-run `takeover` and `list --running` after it. The next line rotates as above, and so does any later line if the compaction never ran.

For the successor launch, use [Flowstate Lead launches](../../../../model-routing.md#flowstate-lead-launches) to select the provider, model and effort.
