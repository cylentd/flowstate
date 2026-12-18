---
name: agentic-foundation
description: Make an existing repo, or a whole root folder of repos, ready for agents to develop and deliver it. Audits each repo read-only for the lifecycle documents, AGENTS.md as the single instruction file, test config, a land script, auto-approved landing and a clean main, then fixes the gaps in a set order, one worktree and one builder per repo. Also adds a new repo root folder to land approval, the conductor, git work and tidy.
when_to_use: '"Is this repo ready for agents", "retrofit these projects", "set this folder up for agentic development", "add ~/X as a repo root", "audit ~/Projects", a repo cloned or moved in from elsewhere, a project that has drifted from the lifecycle set. Not for a brand-new project (build-right scaffolds it), writing tests (testing), or running the repo afterwards (conductor).'
argument-hint: <repo-or-root-folder>
---

A repo is ready when an agent can read what to build, test it, and land it without asking anyone how. This skill finds what stops that and fixes it. It owns no rules of its own: the document set belongs to build-right, the folder rules to `<FLOWSTATE_HOME>/shared/projects/AGENTS.md`, landing to the repository's land script.

## 1. Scope

| Given | Mode |
|---|---|
| A folder with `.git` | One repo |
| A folder of repos (`~/Projects`, `~/Github`) | Root: folder checks, then every repo under it, links skipped |
| A folder that is not yet a repo root | Section 6 first, then root mode |

## 2. Audit

```
python ~/.agents/skills/agentic-foundation/scripts/readiness.py <path>
```

Read-only. Exit 1 on any gap. `info` lines are not gaps. A clone of another account's repo (origin owner is not agent-config's owner) gets one `info` line: the folder rules exempt third-party clones. `--skip <name>` leaves out a repo of Owner's that is out of scope, such as an archive. Run it again after each fix wave; done means exit 0, or every remaining gap is one of Owner's in section 5.

## 3. Fix order

Fix top to bottom: each row assumes the rows above it.

| Gap | Fix | Who | Owner's yes |
|---|---|---|---|
| `root-instructions`, `repo-root` | Section 6 | Main thread | Yes: it changes what lands unasked |
| `stray-worktrees` | Report it. After Owner's yes, `git -C <repo> worktree move <path> <repo>/.claude/worktrees/<name>` for each one; tidy and `git work` cannot see the sibling folder | Main thread | Yes |
| `clean-main` | Report it; the work may belong to a live session or conductor | Owner or the repo's conductor | Yes, for any commit or discard |
| `origin` | Create the GitHub repo, `git remote add origin` | Main thread | Yes: it publishes |
| `agents-md` | Move CLAUDE.md content into AGENTS.md; CLAUDE.md keeps `@AGENTS.md` | Builder | No |
| `lifecycle-docs` | `build-right/scripts/scaffold_docs.py <repo>`, then fill every `FILL:` from the code | Builder | No |
| `testing-config`, `testing-section` | testing skill, `scaffold_testing.py` | Builder | No |
| `land-script` | build-right section 7, item 6 | Builder | No |

A builder fills documents from what the code shows. What the code cannot show is a draft, marked `Draft, needs Owner` in the document and listed in section 5.

## 4. Retrofit several repos

1. Audit the root; drop repos Owner names as out of scope with `--skip`.
2. Per repo: `git -C <repo> fetch origin`, then `git -C <repo> worktree add .claude/worktrees/foundation -b foundation origin/main`.
3. Dispatch one `builder` per repo, in parallel, sonnet, with the brief in `references/retrofit-brief.md`. Repos share no files, so no ownership split is needed.
4. One `reviewer` per branch, then re-run the audit on each worktree.
5. Land through the repo's documented runner. Flowstate uses `python scripts/land.py`. Apply repository consent rules and use `--yes` (or `-Yes` on a PowerShell wrapper) only for an authorized land.

## 5. What only Owner supplies

Agents draft these and never mark them final:

- **Vision**: the direction and the "not doing" list in VISION.md.
- **Scenarios**: approval of each drafted `S<n>` line.
- **UI identity**: who the product is for and how it should feel, in PRODUCT.md.
- **Conflicts**: two documents that disagree on what the product is.

Ask once, all together, as one decision list. Each item states the options and a pick.

## 6. Add a repo root folder

A new root needs every tool that walks repos to see it. The worked example is agent-config commit `57f57fe` (adding `~/Projects`):

1. `shared/hooks/git_c_check.py` `REPO_ROOTS`: auto-approves existing PowerShell land wrappers there. Test: `test_git_c_check_roots.py`.
2. `claude/hooks/conductor-context.py` and `bin/claude-conductor.cmd`: a bare repo name resolves under the new root.
3. `scripts/work.ps1` `$Root` default: `git work` lists its branches.
4. `python install.py` writes the root `CLAUDE.md` and `AGENTS.md` stubs pointing at its folder rules.
5. The conductor and tidy skills, and `claude/CLAUDE.md`, name the root.

These files govern agents, so every commit needs an `Agent-Files: <what changed, why>` trailer to land without Owner's yes.

## 7. Skills per project

A repo-specific procedure that agents got wrong twice becomes a project skill. Put it in `<repo>/.agents/skills/<name>/`, which Codex reads (official docs, read 2026-11-16; `claude/docs/reference/agentic-landscape-2026-10.md`), and add `<repo>/.claude/skills/<name>` as a link, or one line in AGENTS.md pointing at the folder. A procedure two repos share belongs in `<FLOWSTATE_HOME>/shared/skills/` instead.

## Non-goals

A new project from nothing (build-right). Writing or fixing tests (testing). Running the repo day to day (conductor). Rewriting the code's structure (build-right `audit.py`).
