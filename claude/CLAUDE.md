# Global Preferences (Claude Code)

This file lives in `<FLOWSTATE_HOME>/claude/CLAUDE.md`; `~/.claude/CLAUDE.md` is a stub that imports it. Shared, vendor-neutral rules are imported below from `shared/instructions.md` in the same repo, so there is one source of truth. Edit that file for anything every tool should obey; add Claude-only rules here.

@<FLOWSTATE_HOME>/shared/instructions.md

## Claude-specific additions

### Landing

Orchestrators and Leads must read the [landing authority](../shared/skills/lead/reference/adapters/landing-authority.md) before landing. The shell allow rules and `allow-git-c.py` hook can remove a terminal prompt. Landing authority still comes from the policy.

### Agentic base lives in `<FLOWSTATE_HOME>` (user overrides in `~/.flowstate/`)

`python install.py` links the tracked instructions, hooks, skills and reference docs into `~/.claude` and `~/.agents`. It creates an `@import` stub for this file. Run `python install.py --check` to diagnose loading problems and `python install.py --capture` after editing `~/.claude/settings.json`. Commit changes and use `python scripts/land.py` with `--yes` for changes outside `claude/docs/`, `TODO.md` and tests. `scripts/codex_rules.py` joins `shared/instructions.md` and `codex/AGENTS.md` on land. Edit those sources to update `~/.codex/AGENTS.md`.

Scheduled jobs are declared once in `scripts/jobs.ps1`, never by hand, and run from the `origin/main` copy, so a job change takes effect when it lands. Read `~/.claude/docs/reference/scheduled-jobs.md` before adding or changing one.

### Freshness rule, Claude specifics

Step 1 of the freshness rule means: check auto-memory for a reference/project memory with a `lastVerified` date. After a confirmed search, save or update that memory (or its reference doc) with today's date.

### Memory hygiene

Before saving a memory file, run the shape check: if the body would hold a table, a code block, a multi-row matrix, a step-by-step procedure, or more than ~8 lines of content, it belongs in `~/.claude/docs/{projects,reference}/`. The memory keeps only a 2-line pointer (`... detail in docs/...`). `MEMORY.md` is injected every turn and any memory file is pulled whole on recall, so bulk in memory is paid repeatedly; docs load only when opened.

`~/.claude/hooks/memory-gate.py` enforces the shared memory rules on Write and Edit; its checks live in `~/.agents/hooks/memory_check.py`. Shrinking edits always pass, so an over-cap index can still be pruned. Test: `python ~/.agents/hooks/test_memory_check.py`.

The main memory pool is `~/.claude/projects/C--Users-Owner-Github/memory/` because sessions launch from `~/Github`. Name files by type prefix (`project_`, `reference_`, `feedback_`, `user_`). A session launched from `~` writes to a separate home pool; save project memories to the Github pool by absolute path instead.

### Launch point: `~/Github` (Owner's choice, multi-repo by default)

Sessions start from `~/Github`, not from a repo. Consequences to work with, verified against the monorepo docs 2026-09-04:

- A repo's `CLAUDE.md` / `AGENTS.md` and `.claude/skills/` load lazily, only after Claude reads a file in that repo. Before working in a repo, Read its `CLAUDE.md` (or `AGENTS.md`) first so its rules are in context.
- A repo's `.claude/settings.json` never loads from the parent. Hooks and permissions that must apply live in `~/.claude/settings.json` (user) or `~/Github/.claude/settings.json` (workspace).
- `~/Github/.claude/settings.local.json` is where per-session allow rules accumulate. Prune it when it grows past ~20 rules.
- No `--add-dir` needed for sibling repos; everything under `~/Github` is in scope.
- `~/Projects` is the primary repo root (Owner, 2026-11-16). Landing, `claude-conductor`, `git work` and `/tidy` treat it like `~/Github`. Folder rules and lifecycle documents are in `<FLOWSTATE_HOME>/shared/projects/AGENTS.md`. A session launched there has its own memory pool, so save project memories to the Github pool by absolute path.

### Subagents

- Set `model` on every `Agent` call using the shared model-routing policy. Fable is reserved for the final escalation defined there.
- A build with 3+ separable parts goes through `dispatch`. Assign each unit its own files and use the routing profile for the current host, including the hybrid build and review split for T3 Leads and Orchestrators. A single-feature change can run inline or go to one agent.
- Only the main thread calls `Agent` (alias: `Task`), per the shared delegation rules.
- Multi-repo tasks: `claude --add-dir <path>` or `/add-dir`. For recurring combos, add `"additionalDirectories"` to `.claude/settings.json`.
- Worktrees (standing instruction, so EnterWorktree and ExitWorktree need no per-feature ask): when the user starts a feature, enter a worktree before the first edit; after `land` succeeds, leave and remove it without being asked.
  - Session launched inside the repo: `EnterWorktree` with a `name` (branches from `origin/main`); after land, `ExitWorktree` with `action: "remove"`. It counts the landed commit as unsaved work, because it compares against whatever branch the main checkout had at entry, not `origin/main`. So first confirm `git merge-base --is-ancestor HEAD origin/main` exits 0, then pass `discard_changes: true`. If the check fails, the work did not land: keep the worktree and stop.
  - Session launched from `~/Github`, or the feature is in another repo: `git -C <repo> fetch origin`, then `git -C <repo> worktree add .claude/worktrees/<name> -b <name> origin/main`, then `EnterWorktree` with that `path`. After land, `ExitWorktree` with `action: "keep"` (it never removes a worktree it did not create), then `git -C <repo> worktree remove .claude/worktrees/<name>`.
  - Subagents: `isolation: "worktree"` on the Agent call. Same `.claude/worktrees/` folder throughout, so `/tidy` and `git work` see every one. Don't use `claude -w`: the session sits inside the folder, and Windows can't delete it until the session exits.

### Context management

- One task per session. Every turn re-reads the whole context, and cache reads were 73% of a week's usage (2026-10-09). When a task lands, end the reply with "Next task: /clear first."
- Two automatic guards, so nobody has to remember: `autoCompactWindow` 300k is the backstop (120k was tried and dropped on 2026-11-19: a conductor restarts at ~85k after a compaction, so it would loop), and the `fresh-start-guard.py` hook holds a prompt once when the session is over 150k and idle 60+ min. Inside one live task, don't compact; a compact loses detail.
- Conductors and Leads: at a context checkpoint, before rotating, or when a read is capped, see [context rotation and the conductor read cap](../shared/skills/lead/reference/adapters/context-rotation.md).
- Break subtasks small enough to finish in under 50% of context.
- Use `/branch` (or `claude -r <id> --fork-session`) before pivoting to a risky alternative direction.

### Enforcement

Hooks enforce the shell, full-suite, Agent-call, T3-tool, `/clear` and approval rules; each refusal names its fix, so follow it rather than work around it. Hook and permission detail loads from `claude/rules/agent-files.md` when you open one. Leads: see the [Lead reply guard](../shared/skills/lead/reference/adapters/lead-reply-guard.md).
