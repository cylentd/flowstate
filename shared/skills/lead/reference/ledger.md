# The ledger (Lead section 3)

Run `python <skills>/flowstate/scripts/flowstate.py <command>` or the installed `conductor-ledger.py` alias. See [levels](../../flowstate/reference/levels.md) for Epic and Story commands. `store-path` prints the path set by [config](../../flowstate/reference/config.md).

Leads file scope items under their own scope key. Use `move ID --repo KEY` to correct the key on one item.

| Field | Meaning |
|---|---|
| `id` | Short integer, assigned on `add` |
| `repo` | The ledger key: the repo's folder name (the session's `Repo path:` context line gives its full path), or a scope key from the repo's `flowstate.json` (section 11) |
| `title` | One short line in the user's words. Asks allow up to 80 characters. |
| `state` | `queued` · `running` · `blocked` · `needs-david` (waiting on the user; schema name kept) · `landed` · `dropped` |
| `owner` | Agent name, `bash:<pid>`, `job:<name>`, or `conductor` |
| `branch` | Branch name, or empty |
| `started`, `updated` | ISO 8601 UTC, set by the script |
| `note` | The latest fact. For an ask, write one plain-language `Why:` line and one `Cost:` line. Keep file:line references, attempt IDs and raw percentages in `Evidence:` or the report. The looks page shows Why then Cost. See the [ask format](asks.md#ask) for play links. |
| `priority`, `goal` | Optional: 1 first to 3 last, and the goal it serves |
| `from` | Key that asked for this item (`po` for the Orchestrator); else empty |
| `pair` | Id of the item in the other repo this one must land after (producer first), or empty |

Commands: `add --repo R --title T [--state S] [--owner O] [--branch B] [--from F] [--pair ID] [--priority 1|2|3] [--goal G] [--once]` prints the new id (`--once` returns an open item with the same key, goal and title) · `set ID [--state S] [--note N] [--owner O] [--branch B] [--pair ID] [--priority 1|2|3] [--goal G]` · `brief [--repo R]` prints at most 25 lines · `hello --repo R --session NAME [--path REPO_FOLDER]` records this key's live Lead session (a scope key needs `--path`) · `ask`, `answer`, `questions` hold asks (section 10).

- `list [--open] [--repo R]` shows notes on one line, up to 160 characters each. Add `--json` for full notes and item fields.
- `who [--json]` shows current Lead registrations. Add `--all` to include stale registrations.
- `attempt-report JOB` shows attempt outcomes, times, report excerpts and usage totals. Add `--full` for the complete stored receipts. See the [receipt commands](../attempt-receipts.md).

Leads share state through the ledger. Put durable facts there so they survive compaction. For long or unattended work, keep a decision receipt and handoff per the user's `budget_doc` when set. Summarize progress in the ledger note.
