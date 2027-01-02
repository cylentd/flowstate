# ~/Projects

Every project in this folder is designed, built, tested, shipped and maintained by agents. Owner steers each one through its conductor. (Owner, 2026-11-16.)

The global rules apply here unchanged. `~/Projects/AGENTS.md` and `~/Projects/CLAUDE.md` point to this file. Run `python install.py` from the Flowstate checkout to create them and `python install.py --check` to verify them.

## What lives here

| Kind | Rule |
|---|---|
| A project | A git repo directly under `~/Projects`, with an origin, a conductor, and the lifecycle documents below |
| A worktree | `<repo>/.claude/worktrees/<name>`, branched from `origin/main`. Not a sibling `<repo>-worktrees` folder: the land approval, `git work` and `/tidy` only see the first form |
| `_inbox`, `_scratch`, `data` | Not projects. Drop zones and loose files; nothing there is source |
| A third-party clone | Reference only. None of this file applies to it |

A project's folder name is its conductor key, so it must not match a folder under `~/Github`. A link there to the same repo (`~/Github/demo-app`) is fine: it is one repo with two paths.

## Before working in a project

Read its `AGENTS.md` first; a repo's instructions load only after a file in it is read. Then the documents that file lists.

## Lifecycle

| Phase | Document | Who does it | Gate |
|---|---|---|---|
| Direction and requirements | `VISION.md` | Owner decides; the conductor records | Owner approves the scenarios |
| Product and UX | `PRODUCT.md`, `DESIGN.md` | `designer` with the impeccable skill | `/web-design-guidelines` |
| Architecture and interfaces | `ARCHITECTURE.md`, `contracts/` | `planner`, with build-right | A contract test per boundary |
| Plan | `TODO.md` | The conductor and `scrum-master` | Every item has a done-condition and a size |
| Build | Code, test first | `builder` units through dispatch | `test-validator` before the code |
| Verify | `docs/TEST-PLAN.md`, `## Testing` | The testing skill and `reviewer` | A recorded verdict on the exact diff |
| Ship | The repo's land script (`python scripts/land.py` in Flowstate) | The conductor | The land gate; never a bare merge or push |
| Operate and retire | `docs/MAINTENANCE.md` | The conductor on its loop | The health signal named in that file |

A new game is a look test until Owner says "keep it". Set it up as below, with the gates above. Its rounds then follow `~/.claude/docs/reference/look-tests.md` instead, and the gates return at "keep it". High-risk work keeps every gate from the start.

What each document holds, and its template: `~/.agents/skills/build-right/references/lifecycle.md`.

## Start a project

1. Create `~/Projects/<name>`, `git init -b main`, and add its origin.
2. Run `/build-right`: the scope gate, the shape, the tree and the seven day-one files.
3. Write the documents and the test lanes:

   ```
   python ~/.agents/skills/build-right/scripts/scaffold_docs.py <repo>
   python ~/.agents/skills/testing/scripts/scaffold_testing.py --stack python|node
   ```
4. Ask Owner for the direction and the scenarios. Fill every `FILL:` line; `scaffold_docs.py <repo> --check` exits 0 when none is left.
5. Start its conductor: `claude-conductor <name>`, or `/lead` in a T3 Code thread on that project.

## Bring an existing project up to the set

Use the `agentic-foundation` skill. Its `readiness.py <repo-or-folder>` lists gaps in documents, tests, landing and Git setup in fix order. Make the fixes on a branch. Use the repository's documented land script and consent rules. Draft `ARCHITECTURE.md` from the code; never draft a direction Owner has not given.
