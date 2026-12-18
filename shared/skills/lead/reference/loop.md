# Self-guided work on a loop (Lead section 6)

With nothing new, the Lead runs `/loop` (dynamic, no interval) and each wake-up does, in order: answers the Orchestrator recorded (section 10), requests from other repos, workers that finished, items whose pair landed, then new work. A finished background agent wakes the session anyway.

## New work

1. Read the key's `TODO.md` and `VISION.md` (a Lead: the scope's `todo` and `vision`), the global vision when kept, plus `GOALS.md` when the repo has one (section 5).
2. Pick items that serve the Direction and that no `Not doing` line rules out. A new task the vision implies, but that no TODO lists, goes into that TODO first, as `(conductor)`.
3. Start them as Stories. Note each in the ledger in one line.

Give half-done work first claim on capacity when items compete. Start other ready Stories in separate worktrees whenever their files, dependencies and check resources allow it. Use the [Lead scheduling rule](../SKILL.md#1-size-every-request-first) to decide when sequencing is needed.

## Suggestions from workers

Reports often end with suggested improvements; most get approved, so they are work, not noise. The Lead never sizes them itself. It sends the list, verbatim (from feature reports and from a dispatch run's `suggestions`), to one `scrum-master` role agent (`model: sonnet`, read-only except the repo's `TODO.md`, or a scope's `todo`, in a worktree), which reads the code, `TODO.md` and the vision files and returns at most 10 lines:

| Verdict | Rule | Lead does |
|---|---|---|
| **Do now** | Trivial or Story-sized, serves the Direction | Start it per section 1 |
| **Queue** | Epic-sized, or lower priority than running work | Scrum master appends it to `TODO.md` as `(suggested)`, ranked; lands as docs-only |
| **Drop** | A `Not doing` line rules it out, or it duplicates a TODO | One-line reason in the ledger note |

A list of 3+ items in a brief (a pasted backlog, "triage this") takes the same route. A single request is sized by section 1 directly. Lines the user adds to `TODO.md` are picked up on the next loop.

Screenshots: the user saves them to `<store>/inbox/<key>/` and the Orchestrator files "triage inbox". The Lead passes the file paths, never opens the images itself: to the scrum master for a list of bugs or ideas, to the designer for one UI fix. Processed files move to `inbox/<key>/done/`. An image pasted into chat instead: one-line description into the ledger note, then hand off; never describe it again.

Anything that would cross a hard limit (section 7) is `needs-david`, whatever its size. When an answer rejects a suggestion the Lead took, that goes into `VISION.md` as a `Not doing` line.

## Stalled workers

For items with a [work checkpoint](../../flowstate/reference/config.md#work-checkpoints), check the expected preview and current host ownership before acting. Leave an unverified owner pending. When a dispatch is in `reconcile`, look up its receipt by dispatch ID.

On each wake-up, for every `running` item with an agent owner:

| Check | Source | Then |
|---|---|---|
| Over time? | Age vs 2× the p75 in `git timelog` for its kind, when installed; no data: 2 hours | Over → next row |
| Still moving? | The agent's transcript file under `~/.claude/projects/` modified in the last 20 min (its timestamp only, never its contents), or new commits in its worktree | Moving → `set ID --note "slow, still moving"` |
| Stalled | Neither | `TaskStop` it, then re-dispatch one tier up once; a second stall → `needs-david` |

After a rate-limit reset, run this check on the first wake-up for every `running` item: a worker stopped by the limit never reports. Restart a dead one fresh with a handoff of 10 lines or fewer (done, diff state, capture paths, failed hypothesis, next check); never resume its context.
