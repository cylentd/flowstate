# Reference libraries (moved out of claude/CLAUDE.md on 2026-12-02 to cut per-session startup tokens)

For Claude Code best-practice questions (skills, subagents, hooks, commands, memory, settings, MCP, power-ups), **search these before training knowledge or web search**:

- `~/Github/claude-code-best-practice/` — best practices, tips, reports.
  - `best-practice/` — `claude-skills.md`, `claude-subagents.md`, `claude-commands.md`, `claude-memory.md`, `claude-mcp.md`, `claude-settings.md`, `claude-power-ups.md`, `claude-cli-startup-flags.md`
  - `tips/` — Boris Cherny and Thariq tips (dated filenames; prefer newest)
  - `reports/` — deeper dives (agent memory, tool use, rate limits, mono-repos)
- `~/Github/anthropic-skills/` — Anthropic's official skill source. Copy a folder into `<FLOWSTATE_HOME>/shared/skills/` to install (Claude Code sees it through the junction).
- `~/Github/awesome-claude-skills/` — community skill directory and SKILL.md examples.
- `~/.claude/docs/reference/` — dated ecosystem snapshots (Claude Code; the Copilot one is superseded). Memory files point here.
- `~/.agents/references/domains/index.md` — curated open-source library and GitHub reference shelves across nine domains (architecture, TDD, test strategy, UI/UX design, game dev, statistical models, security, DB/cloud, performance; portable Agent Framework module). Check the matching shelf before picking a third-party package or writing from scratch.

Before writing or editing a skill, subagent, or command, read the matching doc in `claude-code-best-practice/best-practice/`.

Before adding any agent fact, choose its kind (instruction file, rule file, skill, docs, hook, memory) with `agent-file-placement.md` in this folder.
