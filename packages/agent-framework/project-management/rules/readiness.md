# Readiness and completion rules

The validator checks a board at rest. It does not know the previous state, so transitions, claims and reopening live in [operations.md](operations.md). Moving a line never grants permission to run anything. Decided 2026-11-01 by the AF-7 build.

## Column rules

Every row in `TODO.md` is checked. A task with no detail file in Ready, In Progress, Review, Blocked or Done gets a note, not an error, so a small project needs no ceremony. A bug in any of those columns needs a detail file with all bug sections.

| Column | Must hold | If a detail file exists |
|---|---|---|
| Backlog | Nothing more | No section is required |
| Ready | Dependencies that resolve | Acceptance criteria |
| In Progress | Owner. Every dependency Done | Acceptance criteria, Write boundary |
| Review | Owner. Every dependency Done | Acceptance criteria, Write boundary, Evidence |
| Done | Every dependency Done. No live subtask | Acceptance criteria, Write boundary, Evidence |
| Blocked | Resume and Reason | The sections of its Resume stage |
| Cancelled | Reason | No section is required |

- **Resume and Reason** are errors on any other row where they do not apply: Resume outside Blocked, Reason outside Blocked and Cancelled.
- **A Cancelled dependency is unmet.** Someone decides what replaces it.
- **A live item** is one in Backlog, Ready, In Progress, Review or Blocked.
- **A duplicate bug** is Cancelled with Reason `duplicate of <ID>`, where the ID is another item on this board. The report stays.

## Sprints

- At most one sprint is open, meaning Closed is empty. That keeps one visible goal.
- A live item cannot sit in a closed sprint. It returns to the open sprint, or to no sprint, by a decision.
- The count of In Progress items in a sprint cannot exceed its WIP limit. No limit is set unless the project owner approves one.
- An item needs no sprint and no milestone.

## Milestones

- `accepted` needs every item linked to that milestone Done or Cancelled, and every milestone it depends on accepted. With no linked items it is an error.
- Progress is derived, never typed: Done, Cancelled and live counts per milestone. A Cancelled item is descoped, so it never counts as delivered.
- Closing a sprint accepts nothing.

## What a pass does not prove

- That evidence was accepted. The validator sees a filled section, not its quality.
- That a task with no detail file is ready. It reports those IDs as notes.
- That an approver really decided. The `accepted` line is text, like any other cell.

## Evidence by profile

The profile comes from `PROJECT.md`. A person or reviewer applies this table. The validator checks only that the profile is known.

| Profile | Evidence for Review and Done |
|---|---|
| `software` | Unit, contract or integration checks, review, approved integration |
| `web` | The software checks plus browser behavior, accessibility, visual evidence |
| `game` | Deterministic checks where they apply, playtest notes, performance measurements |
| `art` | Brief or reference acceptance, consistency, rights, dimensions, export checks |
| `research` | Dated sources, stated uncertainty, findings, an actionable decision |
