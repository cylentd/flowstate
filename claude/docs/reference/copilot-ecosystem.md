**Superseded 2026-10-02:** Owner no longer uses Copilot. Kept as a dated snapshot.

# GitHub Copilot ecosystem snapshot (verified 2026-09-01)

Re-verify before citing if today is more than 60 days after the date above. This space ships weekly.

## Surfaces

- **Copilot CLI**: GA since 2026-02-25. Config root `~/.copilot` (override with `COPILOT_HOME`). Installed on Owner's PC? No, not on PATH as of 2026-09-01.
- **Copilot app** (desktop, Win/Mac/Linux): technical preview since Build 2026 (2026-06-02). Installed on Owner's PC at `AppData/Local/Programs/GitHub Copilot`. Each agent session runs in its own git worktree. Docs say skills and MCP servers configured for Copilot CLI are automatically available in the app. Whether it also honors `~/.copilot/copilot-instructions.md` and `~/.copilot/hooks` is not documented; assume yes (same runtime) but confirm in-app.
- **Copilot SDK**: GA in Node/TS, Python, Go, .NET, Rust, Java. Same runtime as the app.
- **Models in CLI/app**: Claude (Haiku 4.5, Sonnet 4.5–5, Opus 4.5–5, Fable 5), GPT-5.x incl. Codex, Gemini 3.x, Grok, Kimi, MAI. `/model` switches mid-session; auto model selection since 2026-04-17; BYOK and local models since 2026-04-07.

## Primitive map (Claude Code ↔ Copilot)

| Claude Code | Copilot | Notes |
|---|---|---|
| `~/.claude/CLAUDE.md` (user) | `~/.copilot/copilot-instructions.md` + `~/.copilot/instructions/**/*.instructions.md` | Copilot does NOT read `~/.claude/CLAUDE.md`. Claude Code does not read `~/.copilot/*`. Bridge with a Claude `@` import. |
| repo `CLAUDE.md` / `.claude/CLAUDE.md` | read natively by Copilot CLI, alongside `AGENTS.md`, `GEMINI.md`, `.github/copilot-instructions.md` | All found files are combined; no precedence order, avoid conflicts. Extra dirs via `COPILOT_CUSTOM_INSTRUCTIONS_DIRS`. |
| `.claude/rules/*.md` | `.github/instructions/*.instructions.md` with `applyTo:` glob, optional `excludeAgent:` | |
| `~/.claude/skills/` | `~/.copilot/skills/` or `~/.agents/skills/` (personal); `.github/skills/`, `.claude/skills/`, `.agents/skills/` (repo) | Copilot reads repo `.claude/skills` but NOT `~/.claude/skills`. Owner's fix: junction `~/.agents/skills` → `~/.claude/skills`. SKILL.md needs `name` (lowercase-hyphen) + `description`. Skills GA in code review 2026-07-29. |
| `.claude/agents/*.md` | `~/.copilot/agents/*.agent.md` (user), `.github/agents/*.agent.md` (repo), org `.github-private/agents/` | Home-dir agent wins on name clash. Invoke by filename. |
| `.claude/commands/*.md` | `.github/prompts/*.prompt.md` | |
| `settings.json` hooks | `~/.copilot/hooks/*.json` (user), `.github/hooks/*.json` (repo) | Events: sessionStart, sessionEnd, userPromptSubmitted, userPromptTransformed, preToolUse, postToolUse, postToolUseFailure, preCompact, agentStop, subagentStart, subagentStop, errorOccurred, permissionRequest, notification. Format `{"version":1,"hooks":{"preToolUse":[{"type":"command","bash":"…","powershell":"…","matcher":"regex","timeoutSec":N}]}}`. Input JSON: `sessionId, timestamp, cwd, toolName, toolArgs`. Output: `permissionDecision` allow/deny/ask, `permissionDecisionReason`, `modifiedArgs`. Command hooks are **fail-closed on error**. Run on CLI and cloud agent. |
| MCP servers | `~/.copilot/mcp-config.json` (user), repo/IDE `mcp.json` | Both support MCP. |
| plugins/marketplaces | Copilot plugins bundle skills+agents+hooks+MCP; `~/.copilot/installed-plugins/` | |

## Owner's dual-support layout (set up 2026-09-01, revised 2026-09-05)

Source of truth: git repo `<FLOWSTATE_HOME>` (see its README). `install.ps1` links it into the tool dirs; `-Check` verifies, `-Capture` snapshots settings.json and statusline.py.

- `shared/instructions.md` — vendor-neutral global rules. `@imported` by `claude/CLAUDE.md`; copied to `~/.copilot/copilot-instructions.md` by the PostToolUse hook `claude/hooks/sync-copilot-instructions.py` (Copilot has no `@import`; symlinks need admin on Windows; a hard link broke on the first Edit-tool write, confirmed 2026-09-05).
- `claude/CLAUDE.md` — Claude-only extras. `~/.claude/CLAUDE.md` is a stub whose only content is `@<FLOWSTATE_HOME>/claude/CLAUDE.md` (stub avoids the Cowork rule that skips a linked CLAUDE.md).
- `shared/hooks/compound_check.py` + test — shared detection logic, junction `~/.agents/hooks`. Adapters: `claude/hooks/block-compound-bash.py` (junction `~/.claude/hooks`) and `copilot/hooks/block-compound-bash.{py,json}` (junction `~/.copilot/hooks`). Backslash-escaped operators (`find -exec {} \;`) pass.
- `shared/skills/` — one skill set, junctions `~/.claude/skills` and `~/.agents/skills`. `~/.copilot/skills/` was removed 2026-09-04.
- `shared/scripts/` — wrapper scripts when a pipe or redirect is genuinely needed, junction `~/.agents/scripts`.
- `claude/docs/reference/` — these snapshots, junction `~/.claude/docs`.
- Launch point is `~/Github` (multi-repo sessions by choice). Auto-memory pool: `~/.claude/projects/C--Users-Owner-Github/memory/`. Repo CLAUDE.md/skills load lazily on first file read; repo `.claude/settings.json` never loads from the parent (verified against the monorepo docs 2026-09-04). Per-session allow rules land in `~/Github/.claude/settings.local.json`.
- Generic read-only allow rules live in `~/.claude/settings.json` `permissions.allow`. `~/.claude/settings.local.json` was deleted 2026-09-04 (backup in `~/.claude/backups/`); it was the project-local file for cwd = home and collected one-off paths.

## What to re-check first when refreshing

1. Whether the Copilot app documents reading `~/.copilot/copilot-instructions.md` and hooks.
2. Exact `toolName` / `toolArgs` shape for the shell tool in Copilot hooks (adapter currently guesses `toolArgs.command`).
3. Whether Copilot starts reading `~/.claude/skills` or `~/.claude/CLAUDE.md` directly (would make the junction and import unnecessary).
4. Frontmatter drift on `.agent.md` / `.instructions.md`.

## Sources

- https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions
- https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference
- https://docs.github.com/en/copilot/reference/hooks-reference
- https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills
- https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli
- https://docs.github.com/en/copilot/how-tos/github-copilot-app/customize-github-copilot-app
- https://docs.github.com/en/copilot/reference/customization-cheat-sheet
- https://github.blog/news-insights/product-news/github-copilot-app-the-agent-native-desktop-experience/
- https://github.blog/changelog/2026-02-25-github-copilot-cli-is-now-generally-available/
- https://github.blog/changelog/2026-04-17-github-copilot-cli-now-supports-copilot-auto-model-selection/
- https://github.blog/changelog/2026-04-07-copilot-cli-now-supports-byok-and-local-models/
- https://github.blog/changelog/2026-07-29-copilot-code-review-agent-skills-and-mcp-now-generally-available/
