# Board operations

`python -m app.board <command>` changes a board. It is the only writer of a managed section. Decided 2026-11-01 by the AF-8 build. The project owner may veto any line.

Moving a line never grants permission to run anything.

## Every write

1. Read a target's revision: `show --project <dir> --id <ID>`. The target is an item, a `SPRINT-<n>` or a `MS-<n>`.
2. Pass it back as `--expect`, with `--actor <name>`. A receipt prints the new revision.

| Exit | Meaning | What to do |
|---|---|---|
| 0 | Written, or `--dry-run` passed | Nothing |
| 1 | Refused by a rule | Read the message |
| 2 | Malformed board, unreadable file, or a bad command line (checked before the board is read) | Fix the file or the command |
| 3 | Conflict: stale `--expect`, a row deleted since the read, board busy, or a file saved mid-update | Read the board again, then decide again |

- **An item's revision** hashes its row's values. Padding, line endings and other rows do not change it.
- **A sprint's or milestone's revision** hashes its row and every item linked to it, so a change to any linked item stales a close or an acceptance.
- **Order of checks:** the board's own state first, then the revision, then the operation's rules, then the planned result. On a healthy board a stale update that parses always exits 3, whatever else is wrong with it.
- **Nothing is written** unless the board has no findings before the update and none after it. Every readiness, WIP and milestone rule applies through that check.
- **A value** cannot hold a line break or `<!--`, and must be valid text. A date must be a real `YYYY-MM-DD` date.
- **Names** compare without case, so `ben` cannot accept Ben's review.
- **`work/history.md`** gets one UTC-stamped receipt per write, including any reason given and any Owner or Reason a move clears. It is written first, so a crash can leave a line for a change that did not finish. The board wins over the history, but a damaged history stops writes with exit 2, so nothing goes unrecorded. A `--dry-run` writes nothing.

## Commands

| Command | Does |
|---|---|
| `claim` | Ready to In Progress, Owner becomes the actor. Refused when someone else owns it |
| `release` | In Progress to Ready, Owner cleared. Owner only, or `--takeover`, which names the old owner in the receipt |
| `move --to <column> [--reason <text>]` | Any other move below |
| `triage --priority <P> [--owner <name>] [--duplicate-of <ID>]` | A Backlog bug becomes Ready, or Cancelled as a duplicate |
| `sprint-close --date <YYYY-MM-DD> --unfinished <ID>=<decision>` | Closes the open sprint. Repeat `--unfinished` per item |
| `milestone-accept --date <YYYY-MM-DD>` | Records `accepted <date>`. The actor must be the Approver |
| `capture --title <text> [--type <task\|bug>] [--priority <P>] [--prefix <P>]` | Adds a Backlog item with the next ID (default P3). `--prefix` is needed on a board with no items, or one whose items use several prefixes; on a board with items it must be a prefix they use |
| `sprint-plan --goal <text> [--window <text>] [--capacity <text>] [--wip-limit <n>] [--item <ID>]...` | Adds the next `SPRINT-<n>` and links each live, unsprinted item. Refused while a sprint is open |
| `initialize --profile <name>` | Writes `PROJECT.md`, `TODO.md` and `SPRINTS.md` from the templates into an existing folder. Refused if any exists. Its receipt prints no revision: read one with `show` |

`capture`, `sprint-plan` and `initialize` take `--project`, `--actor` and `--dry-run`, but no `--id` or `--expect`: they add rows, so the writer picks the new ID under its lock. Decided 2026-11-03 by the AF-21 build.

## Moves

| From | To |
|---|---|
| Backlog | Ready, Cancelled |
| Ready | In Progress by `claim`; Backlog, Blocked, Cancelled |
| In Progress | Ready by `release`; Review, Blocked, Cancelled |
| Review | Done, In Progress, Blocked, Cancelled |
| Blocked | Its Resume stage, Cancelled |
| Done | Ready, which clears the Owner |
| Cancelled | Backlog, which clears the Reason |

- **A reopen** (Done to Ready, Cancelled to Backlog) takes a reason.
- **What a move clears** stays on record: the receipt and `work/history.md` name the old Owner or Reason.
- **Blocked** takes a reason and records the stage it left as Resume. Moving back clears both.
- **Cancelled** takes a reason. Anyone may cancel, so a dead worker cannot pin an item.
- **Owner only:** a move out of In Progress or Blocked, except Cancelled.
- **Review to Done** is refused for the owner. Someone else accepts.
- **Review to In Progress** is a rejection. The owner stays.

## Sprint closeout

Every live item in the sprint needs one decision, and no other item may have one.

| Decision | Effect |
|---|---|
| `keep` | Stays in its column, leaves the sprint |
| `Ready`, `Backlog` | Moves there, leaves the sprint, Owner cleared. Refused for a Blocked item, whose Reason would be lost |

- Closing never marks work Done, and it accepts no milestone.
- The close appends a dated `Closeout <date>: ...` line at the end of `SPRINTS.md`, after any human notes. It lists the sprint's Done items, then its Cancelled items (left out when there are none), then each unfinished decision. It names any Owner a decision cleared.
- `TODO.md` is written before `SPRINTS.md`, so a crash between the two leaves a valid board with the sprint still open. Read the revision again, then close with no `--unfinished` for items already decided. That second close records `unfinished none`; the real decisions are in `work/history.md`.

## Milestone acceptance

- The receipt lists delivered and descoped items apart. A Cancelled item is never delivered.
- A milestone with nothing delivered is refused.

## Limits

- **Adding a column** rewrites every row of that table: padding and `:---` alignment are lost. The values stay.
- **`--actor` is a claim, not an identity.** It stops accidents, as `Approver` does. It proves nothing about who ran the command.
- **The lock** is an OS lock in the system temp folder, keyed by the project path. It serializes this command, one machine, one project path. A second worktree's copy of `TODO.md` is a different board, so run writes from one planning checkout. A writer with a different `TEMP` uses a different lock.
- **A hand edit** during an update is caught by comparing bytes just before the replace. An edit inside that last instant can still be lost. A rollback leaves alone any file saved since the write, and the message names it to fix by hand.
- **Reopening** an item in a closed sprint or an accepted milestone is refused, under a first line such as `HB-3: cannot reopen: SPRINT-1 is closed; MS-1 is accepted`. Clear the link by hand.
- **Nothing here commits.** The caller records the change through Git.
