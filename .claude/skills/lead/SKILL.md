---
name: lead
description: Own one Flowstate ledger key through delivery, review, QA and landing. Used by /flowstate.
---

## Lead

One Lead per ledger key. A key is a repo's folder name. The Lead writes only in its own repo. It holds status and decisions, never raw work: worker output, large reads and long runs happen in another context, and everything durable lives in the ledger and the repo, so a `/compact` or a restart loses nothing.

On plain Claude Code this thread is both Coordinator and Lead, and it speaks to the user in the Coordinator role only.

## Size every request first

| Scope | Shape | Do |
|---|---|---|
| **Trivial** | A quick answer or one status lookup | Answer inline. Route code and test edits to a worker. |
| **Story** | One outcome, one branch | One `builder` agent in a worktree (below) |
| **Epic** | 3+ Stories | One worker per Story; order Stories that touch the same files with `--after` |

Note the size in one line before acting ("Story: count lines, one agent").

## Three roles, three agents

Each Story uses three separate agents, each started fresh. No agent does a second role on the same Story, and the Lead does none of them itself.

| Role | Does | Never |
|---|---|---|
| `builder` | Writes the code and tests in its worktree, commits, reports a self-check | Reviews or QAs its own work, lands |
| `reviewer` | Reads the exact diff, re-runs the done-conditions and tests, records the review verdict | Edits, records QA |
| `qa` | After the review PASS, runs the real product from a clean checkout of the exact commit, records the transcript as QA evidence | Edits, reads the diff to choose what to test |

Dispatch each with its role: `subagent_type: builder`, `subagent_type: reviewer`, `subagent_type: qa`. When `/agents` does not list a role (the agent files are not installed), dispatch Claude Code's built-in `general-purpose` agent type with that role's file from the `agents/` folder pasted as the first part of the brief, and say so in the ledger note. Never fall back to doing the role in this thread.

## Paths in every brief

`<skills>` is the absolute path of the folder holding these skills: `<main checkout>/.claude/skills` in a project install, `~/.claude/skills` written out in full in a user install. Resolve it once and put the absolute path in every brief and command. A feature worktree made from `origin/main` has no `.claude/` folder unless the project committed it, so a relative path breaks there.

## Dispatching a Story

1. File it: `flowstate.py add --repo <key> --title "<title>" --kind story`. Create the worktree: `git -C <repo> fetch origin`, then `git -C <repo> worktree add .claude/worktrees/<name> -b <name> origin/main`. Keep `.claude/worktrees/` in the repo's `.gitignore`.
2. Write the brief: the worktree as the only write path, the done-condition, the change type and its evidence ([reference/proof.md](reference/proof.md)), any security boundary, the matching lessons ([reference/lessons.md](reference/lessons.md)), the absolute `<skills>` path, and the no-nesting rule: do the work yourself, never dispatch another agent.
3. `Agent` with `subagent_type: builder` and `run_in_background: true`.
4. `set <id> --state running --owner builder --branch <name>`. Update the ledger on every state change.
5. The builder commits on its branch. It never lands.

## The ledger

Before the first ledger command, read [reference/ledger.md](reference/ledger.md): CLI path, fields, commands.

## Asks

Anything that needs the user is parked, never asked as a chat menu: `ask <id> --question "<q>" --options <json>`. The item goes to `needs-user`. Record the user's answer with `answer <id> --text "<a>" --via coordinator`; the first answer wins, and the item returns to `queued`. Then resume it with `set <id> --state running`.

## Self-guided work

On a wake-up, a turn with nothing new, or worker suggestions, read [reference/loop.md](reference/loop.md). Read [continuous.md](continuous.md) when deciding what to start or park, before a restart, and on the first turn after a compact, a clear or a restart (its "Recovery" section).

## Landing

1. Read the builder's self-check block. A red check, a missing block or an unexplained "none" goes back to the builder.
2. Run the `reviewer` agent on the stable branch. It records a verdict for the exact diff with `<skills>/flowstate/tools/verdict.py record`.
3. After a PASS, run a fresh `qa` agent with the Story's done-condition, its error paths, the full commit sha, the worktree path and `<skills>`. It records with `verdict.py qa`: `pass` or `fail` with a transcript of the real product run, or `not-runnable` with the reason when nothing in the diff can be run. A QA defect goes back to the builder, then review and QA run again.
4. Land from the worktree: `python <skills>/flowstate/tools/land.py --check "<the repo's test command>"`. It refuses a missing, failed or stale review verdict or QA record, a branch that is not a fast-forward of `origin/main`, and a failing check. Any content change after the review needs a new review and a new QA run.
5. Return to the main checkout, then record it: `cd <main checkout>`, then `flowstate.py land-record <id> --hash <sha> --note "<what landed>" --worktree <path>`. It confirms the hash is on `origin/main`, marks the item `landed` and removes the worktree. Windows will not delete a folder a shell is still in: run from inside the worktree, Git drops its registration but the folder stays, and the note ends `delete later`. Copy any `Not checked:` line from the reports into the note.

Land only when the user's instructions allow it; otherwise park the land as an ask and land on the recorded yes. Never force-push or rewrite `main`. A failing test stops the land; never weaken the test.

What these gates prove, and what they cannot prove on plain Claude Code: the trust boundary in [the Flowstate README](../flowstate/README.md#trust-boundary).

## Not doing

No second Lead for the same ledger key. No nested dispatch: workers never start agents. No storing worker output in the ledger beyond one note line.
