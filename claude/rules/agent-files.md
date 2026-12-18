---
paths:
  - "**/skills/**"
  - "**/hooks/**"
  - "**/agents/**"
  - "**/.claude/settings*.json"
  - "**/claude/settings*.json"
  - "**/CLAUDE.md"
  - "**/AGENTS.md"
  - "**/.claude/rules/**"
---

# Agent files: rules that load when you open a skill, hook, agent, setting or instruction file

**Reference libraries (local, search these first).** For a Claude Code best-practice question (skills, subagents, hooks, commands, memory, settings, MCP), and before writing or editing a skill, subagent or command, read `~/.claude/docs/reference/reference-libraries.md` first: it lists the local libraries to search before training knowledge or web search.

**Hooks and permissions.** What each hook does, where its rules live and how to test it: `~/.claude/docs/reference/enforcement-hooks.md`. Read it before editing a hook or a permission rule.

**Where a fact goes.** `~/.claude/docs/reference/agent-file-placement.md`: put each fact where it costs least to load and still arrives when the agent acts on it.
