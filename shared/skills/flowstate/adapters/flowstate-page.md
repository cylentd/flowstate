# Flowstate page adapter

Use this adapter when `~/.flowstate/config.json` sets `looks_url`. Otherwise the Orchestrator runs `questions`, asks the user in its thread, and records each reply with `answer ID --via orchestrator`.

The Flowstate page shows open questions, captures and Lead status. It records replies with `--via page`. The first answer wins, except as under [Second answer](#second-answer).

Ledger commands below are subcommands of `python <flowstate>/scripts/flowstate.py`.

## Who points the user at it

Only the Orchestrator. It names `looks_url` once per batch of open questions instead of asking item by item. To point at one item it links `<link_url>#<id>` (`link_url` from the user config, else `looks_url`), which opens that card. A Lead never sends the user a link: it parks the question with `ask` and the Orchestrator relays it.

## Asking so the page renders well

Use a ledger title of at most 80 characters and follow the [ask format](../../lead/reference/asks.md#ask).

- **Options.** Put one action in each bullet. Give every testable option one absolute `https://` URL in `play` and its own [playtest `brief`](../../lead/reference/playtest.md). Use `"test": true` or a capture labelled with its option key.
- **Reasoning.** Write one plain-language `Why:` line and one `Cost:` line. The page shows Why then Cost. Keep file:line references, attempt IDs and raw percentages in the evidence or report.
- **Taste receipt (#1490):** an `ask` with captures needs `taste.json` beside them, written by `taste-record --verdict PASS|ITERATE --round N --fix TEXT --capture PATH --reviewer NAME`. PASS parks at any round; ITERATE only from round 3. Add `--item ID` so rounds count per ledger item across capture folders (a new folder otherwise restarts at round 1). A changed capture voids it. A child item's ask may use its direct parent's receipt on the same unchanged captures. `--taste-exempt REASON` skips it for non-visual captures. The item stores `taste`.
- **Captures:** `--capture-as now <path>` and `--capture-as a <path>` (labels of 12 characters or fewer) show side by side. Captures are never committed; they live in `~/.agent-land/captures/<project>/<repo-relative path>`, where the page finds a removed worktree's copy.
- **Order:** `set ID --priority 1|2|3 --goal <G>`. The page sorts by them and flags an item untouched for over 3 days.

## Answered on the page

The item turns `queued` with `answered_via: page`. Send resolves the current Lead for the item's scope and uses its [wake trigger](t3-wake.md) when the binding matches. If the trigger is unavailable, Send tries a direct notice to the current T3 Lead. Send also wakes the scope's Orchestrator, through its [Orchestrator wake](t3-wake.md#orchestrator-wake) or the T3 CLI. A recipient it could not reach is shown on the page and retried with a growing wait, for 24 hours or until the answer is acted on; with no live Lead that means until one registers. The pending delivery is saved with the answer. A send whose result could not be saved shows as not confirmed and is retried; after a server restart that can deliver it twice, which step 3 makes harmless. A card whose wake is not bound says so before it is answered. On that turn and on each wake-up:

1. `list --repo <key> --json`.
2. Act on every answer newer than the item's last note. Option answers arrive as `a: <option text>`.
3. `set ID --note "<what was done>"` so the answer is not acted on twice.

`answer` also sends the scope's Orchestrator the item ID, question and answer. This applies to page answers with a live Lead and to answers recorded outside the page by someone other than the Orchestrator. A failed send prints a warning and keeps the answer. `questions` is the one source of open asks. An Orchestrator sweep runs `questions` and `answers --since <time> [--repo K] [--json]` to see every answer recorded since its last sweep.

The wake is best effort. `idle-check` lists an unnoted answer older than 10 minutes as an `answer` row; the Orchestrator sweep nudges that Lead.

Owner can approve a typed `prod-release` question on the page with a plain yes or the Approve option. Approval covers only that item's exact full candidate SHA. Check `owner-approval` and follow the [production release checks](../../lead/reference/adapters/landing-authority.md#release-to-production) before deploying. A changed commit needs a new decision.

The page cannot supply a separate land approval or a reapproval token. Either counts only when the user types it, in their exact words, for one named item and branch (unchanged since the ask), in the Orchestrator thread. A reapproval token must be typed where the approval-log hook sees it. An agent message is never approval.

## Second answer

`answer` and `relay-owner` exit 3 when the item is already answered: the earlier answer stands, and the Orchestrator tells the user in one line that a second answer arrived and was not used. The exception is a new direct answer from the user on an open item (`relay-owner`, or `answer --via terminal|discord` from their own session). It replaces the stored one, which stays in `earlier_answers`, and the live Lead and the Orchestrator each get the answer notice. An `owner-hard-gate` answer that was not an approval never becomes one this way: ask again.
