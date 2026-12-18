# Lifecycle documents

Every project that passes the scope gate carries one document per lifecycle phase. An agent starts each session with no memory of the project, so what is not written in the repo is re-derived from the code, differently each time. These files are that memory. (Owner, 2026-11-16: every project is developed and delivered by agents.)

## The set

| Phase | File | Holds | Read by |
|---|---|---|---|
| Direction and requirements | `VISION.md` | Direction, scenarios `S1..`, dated decisions, not doing | conductor, planner, reviewer, scrum-master, the test strategy |
| Product and UX | `PRODUCT.md`, `DESIGN.md` | Users and purpose; tokens and components. UI projects only | designer, impeccable |
| Architecture and interfaces | `ARCHITECTURE.md`, `contracts/` | Shape, components, the interface table, state, limits | planner, builder, reviewer |
| Plan | `TODO.md` | Ranked work with a done-condition and a size | conductor, scrum-master, handoff |
| Test | `docs/TEST-PLAN.md`, `## Testing` in `AGENTS.md` | Layer per scenario, risk, milestones; the commands | testing skill, builder, test-validator |
| Operate and retire | `docs/MAINTENANCE.md` | Jobs, health signal, failure table, dependencies, secrets, rollback, retirement | conductor, whoever is on call |
| Instructions | `AGENTS.md`, `CLAUDE.md` | Build, run, land, and the table above | every agent, every tool |

## Write them

```
python ~/.agents/skills/build-right/scripts/scaffold_docs.py <repo>
python ~/.agents/skills/testing/scripts/scaffold_testing.py --stack python|node
python ~/.agents/skills/build-right/scripts/scaffold_docs.py <repo> --check
```

The first command writes each file that is absent and never overwrites one. The second appends the Testing section to the `AGENTS.md` the first one wrote, so the order matters. The third exits 1 while a file is missing or still holds a `FILL:` line; add `--ui` for a project with an interface.

## Rules

1. **`AGENTS.md` is the source and `CLAUDE.md` is the one line `@AGENTS.md`.** Every tool reads `AGENTS.md`; only Claude Code reads `CLAUDE.md`, and it follows the import. Two hand-kept copies drift.
2. **Owner supplies the vision.** An agent drafts `Direction` and `Scenarios` from what Owner said and asks him to approve them. It never invents a direction to make the check pass.
3. **The contract file is the interface authority.** The `Interfaces` table in `ARCHITECTURE.md` is an index of `contracts/`. A row with no contract file is a finding.
4. **`PRODUCT.md` and `DESIGN.md` come from the impeccable skill**, in its format: `init` writes the first, `document` writes the second from the shipped interface. `scaffold_docs.py` checks for them and does not write them.
5. **A document changes in the branch that changes its subject.** The table at the foot of the `AGENTS.md` template says which. Use the repo's land script and consent rules for docs-only changes.
6. **No state in these files.** A test count, a line number or "currently failing" belongs in a run receipt or `TODO.md`. A plan that records state is wrong by the next land.

## An existing project

Run the first command; it keeps what is there. Where the instructions still live in `CLAUDE.md`, it writes no `AGENTS.md` and says so: move the content to `AGENTS.md` and leave the one line `@AGENTS.md`. Until then the instructions reach Claude Code only. A project that already splits a document into a folder (`docs/architecture/`) keeps the folder and gets a short root file that indexes it, so every project answers the same question at the same path.
