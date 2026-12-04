# Board format, version 1

`TODO.md` is valid when `python -m app.board validate --project <dir>` exits 0. Decided 2026-11-01 by the AF-7 build. The project owner may veto any line.

## The managed section

Each planning file holds one managed section. Everything outside it is human content, which [the board commands](operations.md) never rewrite.

```text
<!-- board:start v1 -->
| ID | Column | Type | Priority | Owner | Depends on | Item |
|---|---|---|---|---|---|---|
| DEMO-1 | Ready | task | P1 | | | Publish the tide table |
<!-- board:end -->
```

- **Markers:** exactly one `<!-- board:start v1 -->` and one `<!-- board:end -->`, each alone on its line, start first.
- **Contents:** one header row, one separator row, then data rows. No blank lines, no other text.
- **Cells:** a literal `|` inside a cell is written `\|`. Spaces around a cell are ignored. An empty cell means no value. Every row opens and ends with an unescaped `|`.
- **Encoding:** UTF-8. One leading BOM is dropped. CRLF and LF both parse.
- **A row with the wrong cell count** is an error naming its line.

## `TODO.md` columns

Columns appear in this order. Those marked optional may be left out as a whole column. Any other column is an error, so a hand-kept percentage or a second status cannot enter the board.

| Column | Required | Value |
|---|---|---|
| ID | Yes | `<PREFIX>-<n>`, such as `AF-12`. One prefix per project. `PREFIX` is uppercase letters and digits, starting with a letter. `n` has no leading zero |
| Column | Yes | Backlog, Ready, In Progress, Review, Blocked, Done, Cancelled |
| Type | Yes | `task` or `bug` |
| Priority | Yes | P0, P1, P2 or P3. P0 is most urgent |
| Owner | Yes | Free text, may be empty |
| Depends on | Yes | Item IDs, comma separated, may be empty |
| Parent | Optional | One item ID. Links a subtask to its parent |
| Sprint | Optional | One `SPRINT-<n>` |
| Milestone | Optional | One `MS-<n>` |
| Resume | Optional | Ready, In Progress or Review. The stage a Blocked item returns to |
| Reason | Optional | Why it is Blocked, or the recorded outcome of a Cancelled item |
| Item | Yes | Title. Always the last column |

The prefixes `PHASE`, `MS` and `SPRINT` are reserved, so an item cannot use them.

## Other planning tables

Each file is optional. A reference to a missing file is an error.

| File | Columns, all required, in order |
|---|---|
| `ROADMAP.md` | ID (`PHASE-<n>`), Phase, Goal, Scope |
| `MILESTONES.md` | ID (`MS-<n>`), Phase, Outcome, Acceptance evidence, Approver, Depends on, Decision |
| `SPRINTS.md` | ID (`SPRINT-<n>`), Goal, Window, Capacity, WIP limit, Closed |

- **Row order** in `ROADMAP.md` is phase order.
- **`MILESTONES.md`:** Phase holds one phase ID. Depends on holds milestone IDs. Decision is empty or `accepted YYYY-MM-DD`. Outcome, Acceptance evidence and Approver are required. Milestone dependencies must not form a cycle, and a milestone cannot depend on itself.
- **`SPRINTS.md`:** Goal is required. Window and Capacity are free text and may be empty, because a timebox is optional. WIP limit is empty or a positive integer of at most 6 digits. Closed is empty or `YYYY-MM-DD`.

## `PROJECT.md`

Required. Outside any table it holds exactly one line `**Profile:** <name>`, where the name is `software`, `web`, `game`, `art` or `research`.

## Item detail files

`work/items/<ID>.md` is optional for a task. The file name is the item's ID. The file holds `## ` sections. HTML comments are removed before sections are read, so a heading inside a comment is not a section, and an unclosed comment runs to the end of the file. A section counts as empty when only whitespace remains, so an unfilled template fails.

Sections checked: `Acceptance criteria`, `Write boundary`, `Evidence`. For a bug also `Expected`, `Actual`, `Environment`, `Reproduction`, `Impact` and `Severity`. `Severity` starts with S1, S2, S3 or S4, S1 worst. Severity is impact and Priority is scheduling, so neither replaces the other.

## Link checks

A token with the project's item prefix, `PHASE-<n>`, `MS-<n>` or `SPRINT-<n>` must resolve. This covers the Reason cell, every cell of the other planning tables, the prose of `ROADMAP.md`, `MILESTONES.md` and `SPRINTS.md`, and detail files. A token with any other prefix is ignored, because `UTF-8` looks like an ID.

`duplicate of` in a Reason cell, any case, is stricter: an ID must follow, and it must name another item on this board, whatever its prefix or case.

Dependency and parent links must not form a cycle, and an item cannot depend on itself.

## Code fences

Text inside a code fence is an example, so link, live-field and task-list checks skip it. Fences follow CommonMark:

- **Opening:** up to 3 spaces of indent, then 3 or more backticks or tildes. A backtick fence's info text cannot hold a backtick, so `` ```x``` note `` is inline code, not a fence.
- **Closing:** the same character, at least as long as the opening, up to 3 spaces of indent, and nothing after it but whitespace.
- **Unclosed:** an error naming the file and the opening line, because it would hide the rest of the file from every check.
- **Limits:** write every fence at the top level, with at most 3 spaces of indent. A fence nested in a list item or blockquote is not recognised, so its contents are read as prose and can raise a false finding, and its closing line can raise a false unclosed-fence error. HTML blocks are not modelled either: a fence inside a comment still counts as a fence, and hand-built HTML can hide text from these checks.
