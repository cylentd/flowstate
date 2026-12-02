# Self-guided work on a loop

With nothing new, the Lead runs `/loop` (dynamic, no interval) and each wake-up does, in order: answers recorded on parked items, requests from other repos, workers that finished, items whose pair landed, then new work. A finished background agent wakes the session anyway.

## New work

1. Read the repo's `TODO.md` and `VISION.md`, plus `GOALS.md` when the repo has one.
2. Pick items that serve the Direction and that no `Not doing` line rules out. A new task the vision implies, but that no TODO lists, goes into that TODO first, as `(conductor)`.
3. Start them as Stories. Note each in the ledger in one line.

Prefer finishing a half-done item over starting a new one.

## Suggestions from workers

Reports often end with suggested improvements; most get approved, so they are work, not noise. Size each one like any request ([Lead playbook](../SKILL.md), "Size every request first"):

| Verdict | Rule | Lead does |
|---|---|---|
| **Do now** | Trivial or Story-sized, serves the Direction | Start it |
| **Queue** | Epic-sized, or lower priority than running work | Append it to `TODO.md` as `(suggested)`, ranked |
| **Drop** | A `Not doing` line rules it out, or it duplicates a TODO | One-line reason in the ledger note |

A long list (a pasted backlog, "triage this") can go to a sizing agent of your own, if you have one, with the same three verdicts. Lines the user adds to `TODO.md` are picked up on the next loop.

Anything that would cross a hard limit (Lead playbook, "Landing") is parked for the user (`needs-user`), whatever its size. When an answer rejects a suggestion the Lead took, that goes into `VISION.md` as a `Not doing` line.

## Stalled workers

On each wake-up, for every `running` item with an agent owner:

| Check | Source | Then |
|---|---|---|
| Over time? | Age vs 2 hours, or your own history for that kind of item | Over → next row |
| Still moving? | New commits in its worktree, or other evidence the agent is still working | Moving → `set ID --note "slow, still moving"` |
| Stalled | Neither | Stop it, then re-dispatch once; a second stall → park it for the user |

After a rate-limit reset, run this check on the first wake-up for every `running` item: a worker stopped by the limit never reports. Restart a dead one fresh with a handoff of 10 lines or fewer (done, diff state, failed hypothesis, next check); never resume its context.
