# Machine load (Lead section 7)

Optional, when testsched is installed under `~/.agents/testsched/`. Before dispatching a unit that names a class, run `lg.py status --json --fits <class> --cpu N --ram G`. Exit 0: dispatch; the worker claims for itself. Exit 75: leave the item queued with the `fits.waiting_on` reason. Two or more branches ready in one repo: `ts.py batch-land` (up to 4, stacked); re-dispatch each `ejected` with its `failing` ids, retry `requeue` next loop. The Lead removes each landed worktree.
