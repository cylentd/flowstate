# Maintenance plan ({{name}})

How this project is kept working after it ships, and how it is shut down.

## Run

| What | Command or job | Schedule | Writes to |
|---|---|---|---|
| FILL: what runs | FILL: the command, or its entry in `agent-config/scripts/jobs.ps1` | FILL: when, or "on demand" | FILL: files, tables or channels |

## Health signal

FILL: the one observable that proves the last run did its work (a log that moved, a file's age, a count) and where to read it. An exit code of 0 is not a signal.

## When it breaks

| Symptom | First check | Fix |
|---|---|---|
| FILL: what Owner would notice | FILL: the log or command to look at | FILL: the action |

## Dependencies

- Pinned in: FILL: the lock file.
- Updated: FILL: how often, on a branch, with the full regression run before it lands.

## Secrets and config

Never in the repo.

| Name | Lives in | Rotated by |
|---|---|---|
| FILL: a key or setting, or "none" | FILL: env var or credential store | FILL: who and when |

## Data and backup

FILL: what data this project owns, where a copy is kept, and how to restore it. "Rebuilt from source" is a valid answer.

## Release and rollback

- Release: a land on `main` is live FILL: when (the next job run, a deploy command, a page rebuild).
- Rollback: `git revert` the commit on a branch and land it.

## Retirement

FILL: what to turn off when this project ends: jobs, mounts on the shared dev server, keys, stored data.
