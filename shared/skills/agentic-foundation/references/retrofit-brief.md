# Retrofit brief, one repo

Fill the `<...>` fields and send this as the builder's prompt. One builder per repo.

```
Make <repo> ready for agentic development. Work only in the worktree
<repo>/.claude/worktrees/foundation, on branch foundation. Read its AGENTS.md
(or CLAUDE.md) first.

Gaps from readiness.py, in fix order:
<paste the GAP lines for this repo>

Rules:
- Write only inside this worktree. Never touch another repo, the main checkout,
  or any file under <FLOWSTATE_HOME>.
- AGENTS.md is the one instruction file; CLAUDE.md holds only the line @AGENTS.md.
  Move content, never duplicate it.
- Lifecycle docs: run
  python ~/.agents/skills/build-right/scripts/scaffold_docs.py <worktree>
  then replace every FILL: line with what the code shows. Interfaces table in
  ARCHITECTURE.md: one row per boundary the code crosses (host, file, process).
- What the code cannot show (vision, scenarios, who the UI is for): write a draft
  marked "Draft, needs Owner" and list it in your report. Never invent intent.
- Tests: follow the testing skill; never skip, loosen or delete a test.
- One simple shell command per call. Do not dispatch other agents.
- Commit on the branch when done. Never land, push or merge.
- Stop anything you started (servers, browsers) before you report.

Done when:
  python ~/.agents/skills/agentic-foundation/scripts/readiness.py <worktree>
shows no GAP lines other than origin, repo-root and clean-main, and
  python ~/.agents/skills/build-right/scripts/scaffold_docs.py <worktree> --check<ui>
exits 0. (<ui> is " --ui" when the audit listed PRODUCT.md or DESIGN.md.)

Report: the commit hash, each document written or changed, and every
"Draft, needs Owner" item as one line with its file.
```
