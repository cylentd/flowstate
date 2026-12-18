# Codex additions

`scripts/codex_rules.py` builds `~/.codex/AGENTS.md` from `shared/instructions.md` and this file. Edit the sources because the next land regenerates the joined file.

- Before working with agent files (skills, subagents, commands, hooks, settings, permissions or instructions) or answering Claude Code best-practice questions, read `~/.claude/rules/agent-files.md`.

## Codex delegation

Native subagents are disabled on this machine. Never call `spawn_agent`. In T3 use `delegate_task` when an allowed route is available; otherwise do bounded work inline or report an unavailable required review.

## The hooks named above do not run here

Every pre-tool hook in the shared rules is Claude Code's, so the one-command shell rule, the memory rules and the subagent rules hold only if you follow them. The Git pre-commit hook refuses a commit on `main`. The pre-push hook checks for rewinds and runs the landing guard for repositories that ship `scripts/land.py` or `scripts/land.ps1`.
