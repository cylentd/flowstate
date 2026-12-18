# Agent instruction files: AGENTS.md vs CLAUDE.md (verified 2026-09-04)

Source: https://code.claude.com/docs/en/memory (fetched 2026-09-04, re-verified 2026-12-04). Re-verify after 60 days.

Update 2026-10-02: Copilot is no longer a target of this repo. The Copilot lines below are historical.

## Native AGENTS.md (verified 2026-10-05, supersedes the first fact below)

Sources: https://code.claude.com/docs/en/memory ("AGENTS.md"), CHANGELOG v2.1.277 (2026-09-18) and v2.1.281.

- Claude Code reads `AGENTS.md` natively, but only where no `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` exists in the working dir or any dir above it. Default setting `/config` > Project instructions = `claude-md-or-agents-md`.
- `~/.claude/CLAUDE.md`, managed CLAUDE.md and `.claude/rules/` do not count for that check.
- `claude-md-and-agents-md` loads both: each dir's CLAUDE.md, then its AGENTS.md. Other values: `claude-md`, `managed-only`.
- `@AGENTS.md` inside CLAUDE.md still works and never double-loads.
- Root-and-above AGENTS.md loads at start; nested ones load lazily when a file in a subdir without its own CLAUDE.md is read.
- No user-level `~/.claude/AGENTS.md`. Not loaded from `--add-dir` dirs. Does not fire `InstructionsLoaded` hooks.
- `.claude/rules/*.md` with `paths:` glob list is still current; `~/.claude/rules/` is user-level.
- Re-verified 2026-12-04 against the same page: all of the above still holds. New: the setting lives in `~/.claude/settings.json` under `pluginConfigs` > `cc-plugin-agents-md@builtin` > `options.instructionFiles` (plugin ID was `agents-md@builtin` before v2.1.285); project and local settings files are ignored for it.
- Consequence here (checked 2026-12-04): `~/Projects/CLAUDE.md` sits above every project, so under the default value no repo `AGENTS.md` under `~/Projects` loads natively; flowstate's root `AGENTS.md` was absent from a session started in the repo. `claude-md-and-agents-md` loads both.

## Facts

- SUPERSEDED 2026-10-05: ~~Claude Code reads `CLAUDE.md` only. It does NOT read `AGENTS.md`.~~
- Official bridge: a `CLAUDE.md` containing `@AGENTS.md` (plus optional Claude-only lines below). Symlink also works but needs admin/Developer Mode on Windows, so use the import.
- `@` imports load at launch (no context saving), max depth 4, skipped inside backticks/code fences.
- Copilot CLI reads `CLAUDE.md`, `AGENTS.md`, and `.github/copilot-instructions.md` natively and concatenates all found files (see copilot-ecosystem.md). A one-line `@AGENTS.md` shim is harmless to Copilot.
- Target under 200 lines per file. Files over 4 MiB are skipped. `/doctor` (v2.1.206+) proposes trims of derivable content.
- `/import` (v2.1.213+) one-time copies AGENTS.md, MCP, commands, subagents, skills from another agent's config.
- `CLAUDE_CODE_NEW_INIT=1` makes `/init` read AGENTS.md, Cursor, Windsurf, Cline, Devin rules.
- CLAUDE.md is context, not enforcement. Hooks are the enforcement layer.
- Project-root CLAUDE.md survives `/compact` (re-read from disk). Nested ones and path-scoped rules reload lazily.
- `.claude/rules/*.md` with `paths:` frontmatter = path-scoped rules. Copilot equivalent is `.github/instructions/*.instructions.md` with `applyTo:`. Not portable.
- `~/.claude/rules/` = user-level rules, loaded before project rules.

## Portability matrix (2026-09)

| Primitive | Vendor-neutral? | Recommendation |
|---|---|---|
| Repo instructions | `AGENTS.md` read by Copilot, Codex, Cursor, Gemini; Claude needs `@AGENTS.md` shim | AGENTS.md is the source; CLAUDE.md is one line |
| Skills (`.claude/skills/`, `.agents/skills/`) | Read by both Claude Code and Copilot | Put procedures and domain knowledge here |
| Hooks | Different formats per vendor, same script logic | Keep one script, two adapters |
| Subagents | `.claude/agents/*.md` vs `.github/agents/*.agent.md` | Not portable; mirror by hand if needed |
| Commands | `.claude/commands/` vs `.github/prompts/` | Not portable; prefer skills |
| Path-scoped rules | `.claude/rules/` vs `.github/instructions/` | SUPERSEDED 2026-12-02: ~~Not portable; avoid unless needed~~. Use for path-tied rules, with a one-line pointer in `AGENTS.md` for Codex (`agent-file-placement.md`) |
