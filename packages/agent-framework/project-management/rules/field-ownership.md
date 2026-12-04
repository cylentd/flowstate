# Field ownership

Every current fact has one home. A second copy is an error when a check can see it. Decided 2026-11-01 by the AF-7 build.

| File | Owns | Never holds |
|---|---|---|
| `TODO.md` | Item ID, column, type, priority, owner, dependencies, parent, sprint, milestone, blocked resume stage, blocked reason, cancelled outcome, title | Acceptance criteria, bug detail |
| `ROADMAP.md` | Phase order, goal, scope. Names milestone IDs in prose | Milestone parent links, acceptance text, task status |
| `MILESTONES.md` | Milestone outcome, parent phase, acceptance evidence, approver, acceptance decision | Percentages, task status |
| `SPRINTS.md` | Sprint goal, timebox, capacity, WIP limit, closing date, closeout notes | Membership, which `TODO.md` holds |
| `work/items/<ID>.md` | Acceptance criteria, write boundary, evidence links, technical notes, bug detail, severity | Status, owner, priority, sprint, milestone |
| `PROJECT.md` | Intent, scope, profile, commands | Work status |

## What the validator refuses

| Duplicate | Check |
|---|---|
| A status or percentage column | Unknown columns are refused in every managed table |
| Sprint membership in `SPRINTS.md` | Same check, and an item ID in a Window or Capacity cell is refused. A dated closeout snapshot is prose and stays allowed |
| Milestone parent in `ROADMAP.md` | Same check. Only `MILESTONES.md` has a Phase column |
| Live fields in a detail file | A line opening with `Status:`, `Column:`, `Priority:`, `Owner:`, `Assignee:`, `Sprint:` or `Milestone:`, any case, outside a code fence. Leading list, task box, quote, heading and emphasis markers are ignored, so `**Status:** Done`, `- Owner: Ana`, `- [ ] Owner: Ana`, `> Status: Done` and `### Status: Done` all count. Emphasis (`*`, `**`, `_`, `__`) must close, after the name or right after the colon: `_owner: str` stays allowed, while `__status__: Done` is bold and counts in any case. Write a Python name such as `__status__` in a code span. YAML front matter is caught the same way. A table row whose first cell is one of those names also counts. So does a heading that is exactly one of those names, with optional quote and emphasis: `## Status`, `> ## Status`, `## **Status**`, or `Status` over a `---` or `===` line. `## Status of the harbor` stays allowed |
| A task list outside `TODO.md` | A `-`, `*`, `+` or numbered `[ ]`, `[x]` or `[X]` line naming an item ID, also inside a blockquote (`> - [ ] HB-1`), in `ROADMAP.md`, `MILESTONES.md`, `SPRINTS.md` or a detail file, outside a code fence |

## Limits

- Prose that restates a status in a sentence is not detected. Only the shapes above are.
- A generated JSON, HTML or Grove view is a read model. None exists yet.
