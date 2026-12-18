# Flowstate levels

Goal → Epic → Story → Acceptance criterion (AC) → Test. A Story is **Built** when it lands. An Epic **Works** when its check passes in the promised environment and the Lead records a receipt.

| Level | What it answers | Where it lives |
|---|---|---|
| Goal | What does the user want, and how will we know it works? | `GOALS.md`: the user's exact words, outcome, target environment and approved reference. Not a ledger item. |
| Epic | Which chunk of the Goal can we verify on its own? | Ledger parent linked to the Goal; the check lives in the `TODO.md` design block. |
| Story | What can one worker land on one branch in about an hour? | Ledger child of the Epic; the technical design and ACs live in the `TODO.md` design block. |
| Acceptance criterion | What does done mean for this Story? | A line in the Story's design, named `AC-<story>.<n>` and linked from the ledger. |
| Test | What check proves the criterion? | A test whose name carries the AC ID. Not a ledger item. |

## Write the checks before dispatch

The Orchestrator writes the Goal's success condition. The Lead writes each Epic check and Story AC before dispatch. Split a Story that needs more than three ACs.

| Check | Write it as |
|---|---|
| User-visible behaviour, Epic Works check or bug repro | One line: **Given** the starting state and environment, **When** the action happens, **Then** the observable result. No Gherkin files or Cucumber. |
| Docs, refactor, config, performance threshold or policy limit | One plain line. |

## Record Built and Works separately

Once all required Stories land, the Epic is awaiting verification. The Lead runs the Epic check against the promised environment, then records its result, environment, revision or deployment, and receipt. A local journey cannot prove a public phone flow works. A failed check keeps the Epic open. Dropping a required Story needs an explicit scope decision. The Orchestrator closes the Goal only when every Epic Works.

## Ledger commands

`fs` stands for `python <skills>/flowstate/scripts/flowstate.py`. These examples use Epic `101` and Stories `102` and `103`. Brackets mark optional arguments.

```text
fs add --repo app --title "Publish checkout" --kind epic --goal G3
fs add --repo app --title "Add retry" --kind story --parent 101 --after 102
fs set 103 --kind story --parent 101 --after 102
fs tree 101 [--all]
fs verify 101 --receipt REF [--env E] [--rev R] [--fail]
fs brief --repo app --by-epic [--all]
```

| Command | What it records or shows |
|---|---|
| `add` / `set` | Use `--parent` for the Epic and repeat `--after` for prerequisites, including Stories that touch the same files. Legacy `--pair` still works for one prerequisite. New parent and prerequisite links reject missing IDs and cycles. Old items without a kind read as tasks; no parents are inferred. `--gate play` marks a play gate (`--gate none` clears it): `set <id> --state running` is refused for any item whose direct `--after` list, or whose parent's, holds a play gate that is not landed. `tree` and `brief --by-epic` show `gate: play (open)` or `(passed)`. |
| `tree` | Shows the item, its children, dependencies and checks. Use `--all` to include closed items. |
| `verify` | Requires a receipt and all required Stories landed. Record the environment and revision or deployment with `--env` and `--rev`. A pass marks the Epic landed; `--fail` records a failure without closing it. |
| `brief --by-epic` | Groups by Goal. Each Epic gets a line with Stories Built/required, Works state (environment and revision), blocker and next ask. Clips rows at 200 characters, caps output at 10 lines and 2 KiB, and counts overflow. Use `--all` to include closed items. |

Use `--design-ref` and `--acceptance-ref` to point to `TODO.md`, and `--receipt-ref` for an existing receipt pointer. Keep live status, dependencies, decisions and receipt pointers in the ledger. Store captures, test output and transcripts outside ledger notes.
