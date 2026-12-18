# Ledger reads at startup

- Run `digest --repo K --session <session-token>` first. A non-zero exit means stop and tell the Orchestrator; only the adapter's pre-registration check expects one.
- Check each running item's one checkout path (from the digest, else its note or handoff) for commits, and read its note. Reconcile finished workers once, reading reports by the row's receipt pointer. For live workers, wait for the forwarded completion. Never redispatch just because ownership moved.
- At startup run `list --repo K --running`. It shows running, blocked and needs-decision items, or one line if none. A note over 160 collapsed characters adds a pointer to `--open --json`. `--running` and `--json` cannot be combined.
- Run `brief --repo K` for queued work and recent landings.
- Run `list --repo K --open --json` only when a full note is required. Use `takeover --repo K` for the handoff and `questions` for full asks.
- `who` and `who --json` show current registrations. Add `--all` when you need stale keys.
- `attempt-report JOB` previews delivered reports alongside attempt outcomes and usage totals. Add `--full` to read the complete stored report.
