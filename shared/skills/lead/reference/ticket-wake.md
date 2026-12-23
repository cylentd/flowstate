# Ticket wake loop

A ticket wake reads one ticket, handles every event on it, writes it back and exits. A ticket is a ledger item that `ticket open` filed, with acceptance criteria, a next step, workers, a lease and an inbox. Spec: plan #798, Part 4. In T3, the host steps are in [t3-tickets.md](../../flowstate/adapters/t3-tickets.md).

Commands below are `python <flowstate>/scripts/flowstate.py ticket <command>`. S is this session's ledger token, `t3:<thread id>`; tickets are T3-only, and any other token is refused with exit 2.

## Start

The prompt is `ticket-wake <id>`. Run:

```
ticket wake <id> --session S
```

| Exit | Meaning | Do |
|---|---|---|
| 0 | You hold the lease. It prints the ticket (≤25 lines) | Go to the loop |
| 4 | Another session holds a live lease | End the turn. Any `--task` event you passed is queued for the holder |
| 2 | Not a ticket, the ticket is closed, or S is not a `t3:` token | One ledger note, end the turn |

The lease lasts 10 minutes. Every `update`, `ack` and `wake` renews it. A long step (a review, a land) writes `update` before it starts.

## Loop

Handle each finished worker and each inbox event, oldest first:

1. Act on it with the [Lead playbook](../SKILL.md): review the branch, send a failed review back, run QA, land, or dispatch the next unit.
2. Mark it processed: `ticket ack <id> --session S --task <task>`. A task id already acked is a no-op, so a repeat completion is harmless.
3. Record progress in one write:

```
ticket update <id> --session S --next "<one line>" --done <n> --worker <task>:<stage>:<tier>
```

`--done` and `--worker` repeat. Add a worker the moment you dispatch it, so its completion is read from the ledger, never from a message.

## Land

Before a land, check authority:

```
ticket authority <id> --session S --landing
```

Exit 0 confirms a live lease held by S under a live root for the authorized landing scope. On another exit, do not merge: file the missing authority as a defect and stop.

Follow the [T3 landing steps](../../flowstate/adapters/t3-landing.md). If the wake resumes under a new lease, check authority again before acting on the PR. Once the remote object is verified, run `flowstate.py set <id> --state landed`, record the branch and commit, and remove the finished worktree.

## Batching rule (recycle threshold R)

R = 80k context.

A thread that holds the lease handles the next event in place while its context is below R. Above R, it hands the event to a fresh wake and exits.

- Two events inside one lease are always drained by one wake. `ticket release` refuses while events wait, so the holder cannot leave one behind.
- No exact context reading: count calls. A wake started at 42k and 50k (2026-12-01, 2026-12-02, before the wake home); the target is 30k, to be measured. It grows about 1.4k per call.
- Calls to R = (80k − start) ÷ 1.4k: 27 from a 42k start, 36 from 30k. Until wake-home starts are measured, a thread past 27 calls hands off.

R comes from R = F + P ÷ (r × k): a fresh start costs 23-33k price units, so recycling wins below about 71-91k. A wake averages 6.2 calls (n = 5 Leads, 2026-11-29), under the 7-call break-even for a fresh start.

## When a worker finishes

The completion wakes the thread that dispatched it. That thread:

- **Below R:** `ticket wake <id> --session S --task <task> --note "<one line>"`. Exit 0: handle it in place. Exit 4: the event is queued for the holder; end the turn.
- **At or above R:** `ticket event <id> --task <task> --note "<one line>"`, then start a fresh `ticket-wake <id>` and end the turn.

## Exit

1. Every finished worker and inbox event is acked.
2. `--next` holds the next step in one line.
3. `ticket release <id> --session S`. A refusal names the events still waiting: handle them first.
4. A wake with a running worker still releases, then ends its turn. It stays the completion address, so the host must not close it.
5. End the turn with the ticket id and one line of state.

A lost wake (the lease ran out with events waiting) shows in `ticket stale`. The Orchestrator relaunches it.

## Edge cases

- **A landed ticket.** The lease holder can still `update` or `ack` it. That is harmless: it does not reopen the ticket or land anything. `wake`, `event` and `authority` refuse a closed ticket (`require_open` in `ticket.py`, so `authority` exits non-zero and grants no landing authority once the ticket has landed or been dropped).
- **`ticket open` files a new item** with the next free id. It never takes over an existing item. A Lead turns no item into a ticket. Only a registered Orchestrator, or the user's own top-level `hello --david` thread, opens a ticket, and it passes its own token as `--root`; the caller must equal `--root`.
- **Not your lease.** `ack`, `update`, `release` and `authority` exit 2 when S is not the holder. Never retry them under another token.
