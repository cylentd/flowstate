---
name: tidy
description: Keep main pristine across repos — fast-forward clean branches, then find, examine, and commit/land loose work (uncommitted changes, unpushed commits, stale unmerged branches). Use on "/tidy", "clean up my repos", "check git hygiene", "any loose commits?".
---

Scope: an explicit path/repo name if given, otherwise every git repo one level under `~/Github` and `~/Projects` (`Glob` for `*/.git`, dedupe to the parent dir; a link to a repo already listed, such as `~/Github/demo-app`, counts once). Skip anything that isn't a git repo.

## 1. Survey (parallel, mechanical — dispatch sonnet subagents, a handful of repos per agent)

Per repo, collect: current branch, `git status --porcelain` (dirty?), `git fetch` then compare `main`/`master` to `@{u}` (ahead/behind/diverged), `git branch -vv` for other local branches and whether each is merged into main (`git branch --merged main`).

Skip `<repo>/.claude/wake-home`: a permanent detached worktree where ticket-wake Leads run (`claude/lead-settings.md`). It has no branch and is never loose work, so never list, commit, land or remove it.

Return structured findings, not raw command output: repo path, and for each issue one of:
- **clean-behind** — main behind origin, working tree clean → safe to fast-forward
- **dirty-on-main** — uncommitted changes sitting on main/master
- **unpushed-main** — local commits on main ahead of origin
- **loose-branch** — local branch with commits not merged into main (note: still active work-in-progress, or actually done and forgotten)
- **diverged** — main has diverged from origin (needs the user, never auto-merge)

## 2. Report

One table across all repos, worst issues first. This is the point where the reader decides what's worth acting on — keep it scannable, group by issue type, don't narrate each repo.

## 3. Act, per the repo's own git hygiene (from global instructions — do not restate these to the user, just follow them)

For every authorized land, follow `<FLOWSTATE_HOME>/shared/landing.md` and wrap the existing repository command in the shared bounded runner. The survey may identify unrelated cleanup; do not add that work to a landing already in progress.

- **clean-behind**: fast-forward now, no confirmation needed (`git -C <repo> merge --ff-only @{u}`). This is the whole point of "FF" — purely mechanical, nothing to lose.
- **diverged**: report only. Never merge, rebase, or reset here — surface it and stop.
- **dirty-on-main**: never commit straight to main. Read the diff, propose a branch name and commit message, and confirm with the user. Create the branch from current main, commit there and squash if needed. Land through the repo's documented command.
- **unpushed-main**: these are already committed — just confirm before `git push` (repos push only when asked).
- **loose-branch**: read the branch's full diff against main (`git diff main...branch`), summarize what it does and how old/stale it looks. Ask the user per branch (or per batch, if several are obviously the same kind of thing) whether to land it, keep it as-is, or delete it. Never delete a branch without an explicit yes. Squash multi-commit branches before landing (`scripts/land.ps1`, else `git land`), rebasing onto `origin/<base>` first (the squash recipe in the shared instructions says why the order matters).

Batch confirmations: one question covering all dirty-on-main and loose-branch findings across repos beats one round-trip per repo. Fast-forwards need no question at all — just do them and report what moved.

## 4. Close

State what changed (repos fast-forwarded, branches landed, commits made) and what's still waiting on the user (diverged repos, branches they said to keep as-is).
