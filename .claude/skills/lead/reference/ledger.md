# The ledger

`python <skills>/flowstate/scripts/flowstate.py <command>`, where `<skills>` is the folder holding the Flowstate skills. `store-path` prints where the ledger lives; [the Flowstate README](../../flowstate/README.md) says how to set it.

| Field | Meaning |
|---|---|
| `id` | Short integer, assigned on `add` |
| `repo` | The ledger key: the repo's folder name |
| `title` | One line, what the user would call it |
| `state` | `queued` · `running` · `blocked` · `needs-user` (waiting on the user) · `landed` · `dropped` |
| `owner` | Agent name, `bash:<pid>`, `job:<name>`, or `conductor` |
| `branch` | Branch name, or empty |
| `started`, `updated` | ISO 8601 UTC, set by the script |
| `note` | The latest fact (blocker, test count, land hash); on a parked item, one point per line, each opened by `Why:`, `Evidence:`, `Risk:` or `Cost:` |
| `priority`, `goal` | Optional: 1 first to 3 last, and the goal it serves |
| `from` | Key that asked for this item; else empty |
| `pair` | Id of the item in the other repo this one must land after (producer first), or empty |

Commands: `add --repo R --title T [--state S] [--owner O] [--branch B] [--from F] [--pair ID] [--priority 1|2|3] [--goal G] [--kind story] [--once]` prints the new id (`--once` returns an open item with the same key, goal and title) · `set ID [--state S] [--note N] [--owner O] [--branch B] [--pair ID] [--priority 1|2|3] [--goal G]` · `list [--open] [--repo R] [--json | --running]` · `brief [--repo R]` prints at most 25 lines · `hello --repo R --session NAME [--path REPO_FOLDER] [--root]` records this key's live Lead session · `who` lists them · `ask`, `answer`, `questions` hold asks · `land-record ID --hash H --note N [--worktree PATH]` records a land and removes that worktree; run it from the main checkout.

Legacy spellings still work on input: `--state needs-david` means `needs-user`, and `hello --david` is `hello --root`. A ledger an older release created keeps storing `needs-david` and `david`, so the older CLI can still read it; only a ledger this CLI creates stores the neutral names ([schema names](../../flowstate/README.md#schema-names)).

Under a host that sets `T3CODE_THREAD_ID`, a delegated worker (a thread id starting `thread:delegated-task:`) may run only read commands on the real ledger; a write exits 5 unless `FLOWSTATE_DIR` points at a private store, and it can never mark a root. Plain Claude Code sets no thread id, so there these are instructions to workers, not checks ([trust boundary](../../flowstate/README.md#trust-boundary)).

One ledger serves every Lead, so each one reads the others' state without a message. Write to the ledger, never to chat memory: a fact only in this conversation is gone after the next compact. The ledger note stays a summary, not a log.
