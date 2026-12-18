---
name: Claude Code ecosystem snapshot
description: Quick-lookup mental map of Claude Code primitives (skills, subagents, commands, memory, MCP, settings, CLI flags) with frontmatter schemas, key rules, and gotchas. Use before touching any .claude/ config.
type: reference
lastVerified: 2026-07-20
sourceDocs: ~/Github/claude-code-best-practice/best-practice/
sourceFreshness: docs last updated Mar 2 – Apr 11, 2026 (v2.1.97–v2.1.101)
originSessionId: 913f449c-b9d1-4688-9a38-b29294dbbb06
modified: 2026-07-20T23:27:38.049Z
---
# Claude Code ecosystem — quick lookup

**Last verified 2026-07-20 — stale, re-verify before relying.** Superseded in part: subagent facts are in `claude-subagents-2026-10.md` (2026-10-07), AGENTS.md reading in `agent-instruction-files.md` (2026-10-05). Moved here from the home memory pool on 2026-10-28.

Re-verify against `~/Github/claude-code-best-practice/best-practice/` if today is >60 days after `lastVerified`.

## Skills

**Path:** `~/.claude/skills/<name>/SKILL.md` (user) or `.claude/skills/<name>/SKILL.md` (project)

| Field | Type | Notes |
|-------|------|-------|
| `name` | string | Defaults to dir name; also the `/slash-cmd` |
| `description` | string | Drives auto-discovery |
| `argument-hint` | string | Autocomplete hint |
| `disable-model-invocation` | bool | Prevents auto-invocation (user can still call) |
| `user-invocable` | bool | `false` = background-only (preload via agent `skills:`) |
| `allowed-tools` | string | Tools bypass permission prompts |
| `model` | string | Override model |
| `effort` | string | `low`/`medium`/`high`/`max` |
| `context` | string | `fork` → isolated subagent context |
| `agent` | string | Subagent type when `context: fork` |
| `paths` | str/list | Glob patterns; auto-loads when matching files in context |
| `hooks` | object | PreToolUse / PostToolUse / Stop |
| `shell` | string | `bash` (default) or `powershell` (env `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`) |

**Official skills:** `simplify`, `batch`, `debug`, `loop`, `claude-api`

**Gotchas:** `paths` globs match files Claude *reads*, not the whole codebase. `disable-model-invocation` doesn't block `/skill-name`.

## Subagents

**Path:** `.claude/agents/<name>.md`

| Field | Type | Notes |
|-------|------|-------|
| `name` | string | Lowercase + hyphens, unique |
| `description` | string | Add `"PROACTIVELY"` for auto-invocation |
| `tools` | str/list | Allowlist. Omit = inherit all. Supports `Agent(agent_type)` |
| `disallowedTools` | str/list | Deny list |
| `model` | string | `haiku`/`sonnet`/`opus`/`inherit`/full ID (default `inherit`) |
| `permissionMode` | string | `default`/`acceptEdits`/`auto`/`dontAsk`/`bypassPermissions`/`plan` |
| `maxTurns` | int | Cap agentic turns |
| `skills` | list | Names to preload (full content injected) |
| `mcpServers` | list | Server names or inline `{name: config}` |
| `hooks` | object | All 15 event types supported |
| `memory` | string | Scope: `user`/`project`/`local` |
| `background` | bool | Always runs as background task |
| `effort` | string | Opus 4.6 only |
| `isolation` | string | `"worktree"` = temp git worktree, auto-cleaned if no changes |
| `initialPrompt` | string | Auto-submitted first turn when main-session agent |
| `color` | string | `red`/`blue`/`green`/`yellow`/`purple`/`orange`/`pink`/`cyan` |

**Official agents:** `general-purpose`, `Explore` (fast read-only), `Plan`, `statusline-setup`, `claude-code-guide`

**Key rules:**
- **Subagents cannot invoke other subagents via bash.** Use `Agent(subagent_type="name", description="...", prompt="...")`. `Task` is a deprecated alias.
- `bypassPermissions` mode requires explicit user consent.
- Env vars do NOT expand in inline `mcpServers` configs inside agent frontmatter.

## Commands

**Path:** `.claude/commands/<name>.md`

Frontmatter schema is **nearly identical to skills**. Difference is conceptual: command = workflow entry point, skill = reusable tool. Both are `/slash-cmd` invokable.

**Gotchas:** `/review` deprecated (use `code-review` plugin). `/plan` requires manual `/execute` or branch to continue. `/ultraplan` is research preview (Team+ only).

## Memory (CLAUDE.md)

**Paths:** `CLAUDE.md` (anywhere), `CLAUDE.local.md` (git-ignored), `~/.claude/CLAUDE.md` (global), `~/.claude/auto-memory/`

**No frontmatter.**

**Loading rules:**
1. **Ancestors** (up-tree from CWD to root): loaded at startup
2. **Descendants** (subdirs): lazy-loaded when Claude reads files there
3. **Siblings**: never loaded

Example — in `/monorepo/frontend/`:
- `/monorepo/CLAUDE.md` ✓ (ancestor, startup)
- `/monorepo/frontend/CLAUDE.md` ✓ (current, startup)
- `/monorepo/backend/CLAUDE.md` ✗ (sibling)

**Gotchas:**
- **Truncated after ~200 lines.** Keep files short.
- Subdirectory context unavailable until first file read there.
- `.local.md` → add to `.gitignore`.

## MCP

**Paths:** `.mcp.json` (project, team-shared), `~/.claude.json` (user, under `mcpServers`), agent frontmatter `mcpServers:` (subagent-scoped)

**Schema:**
```json
{
  "mcpServers": {
    "stdio-server": { "command": "npx", "args": ["-y", "@org/pkg"] },
    "http-server":  { "type": "http", "url": "https://x/mcp?token=${TOKEN}" }
  }
}
```

**Approval settings (`.claude/settings.json`):** `enableAllProjectMcpServers`, `enabledMcpjsonServers`, `disabledMcpjsonServers`.

**Permission syntax:** `mcp__<server>__<tool>` — supports wildcards (`mcp__*`, `mcp__context7__*`).

**Precedence:** Subagent > Project > User.

**Gotchas:**
- Over-loading (15+ servers) bloats context. Target 4–5 active.
- Env vars expand in `.mcp.json` and `~/.claude.json` but **NOT** in inline subagent frontmatter.

## Settings

**Hierarchy (high → low):**
1. Managed: `managed-settings.json`, `managed-settings.d/*.json`
2. CLI args
3. `.claude/settings.local.json` (git-ignored)
4. `.claude/settings.json` (shared)
5. `~/.claude/settings.json` (user global)

**Array settings (permissions, MCP servers) concatenate across scopes — they don't replace.**

**Core fields:**

| Key | Default | Notes |
|-----|---------|-------|
| `model` | `"default"` | Alias or full ID |
| `agent` | — | Default agent for main session |
| `cleanupPeriodDays` | `30` | Auto-delete inactive sessions |
| `autoUpdatesChannel` | `"latest"` | Or `"stable"` |
| `alwaysThinkingEnabled` | `false` | Enable extended thinking by default |
| `plansDirectory` | `~/.claude/plans` | `/plan` output location |
| `effortLevel` | — | Persist `low`/`medium`/`high` |
| `showThinkingSummaries` | `false` | Show thinking in interactive |

**Permissions block:** `allow`, `ask`, `deny`, `additionalDirectories`, `defaultMode`, `disableBypassPermissionsMode`. Tool syntax: `Bash(npm run *)`, `Read(//abs)`, `Edit(~/path)`, `WebFetch(domain:example.com)`, `Agent(name)`, `Skill(name)`, `mcp__server__tool`.

**Path prefixes:** `//` = absolute, `~/` = home, `/` = project-relative, `./` or none = relative.

**Sandbox:** `sandbox.enabled`, `autoAllowBashIfSandboxed`, `excludedCommands`, `filesystem.allowWrite/denyWrite`, `network.allowedDomains`.

**Key env vars:** `MAX_THINKING_TOKENS`, `CLAUDE_CODE_SHELL`, `CLAUDE_CODE_ENABLE_TASKS`, `CLAUDE_CODE_SIMPLE` (bash+edit only), `CLAUDE_BASH_NO_LOGIN`.

**Gotchas:**
- `permissions.deny` cannot be overridden by `allow`.
- `//` prefix = filesystem root, not project root.
- Don't commit secrets to `.claude/settings.json` (shared).
- Sandbox `allowWrite` uses `./` or `~/`, unlike Read/Edit path syntax.

## CLI startup flags

**Usage:** `claude [flags] [initial-prompt]`

**Session:** `--continue`/`-c`, `--resume`/`-r`, `--fork-session`, `--session-id`, `--remote`, `--teleport`

**Model:** `--model <name>`, `--betas <list>`

**Permissions:** `--dangerously-skip-permissions`, `--permission-mode <mode>`, `--allowedTools`, `--disallowedTools`, `--tools`

**Output:** `--print`/`-p`, `--output-format <text|json|stream-json>`, `--json-schema`, `--verbose`

**System prompt:** `--system-prompt` (replace), `--append-system-prompt` (append)

**Agent/MCP:** `--agent <name>`, `--agents <json>`, `--mcp-config <path|json>`, `--strict-mcp-config`, `--plugin-dir <path>`

**Dirs:** `--add-dir <path>`, `--worktree`/`-w`

**Budget (print mode):** `--max-budget-usd`, `--max-turns`

**Init/maint:** `--init`, `--init-only`, `--maintenance`

**Other:** `--debug <cats>`, `--settings <path|json>`, `--setting-sources <list>`, `--disable-slash-commands`

**Subcommands:** `agents`, `auth`, `doctor`, `install`, `mcp`, `plugin`, `remote-control`, `setup-token`, `update`/`upgrade`

**Shell env vars (pre-launch):** `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`, `CLAUDE_CODE_TMPDIR`, `DISABLE_AUTOUPDATER`, `CLAUDE_CODE_EFFORT_LEVEL`, `USE_BUILTIN_RIPGREP=0` (Alpine), `CCR_FORCE_BUNDLE=1` (for `--remote`)

## Power-ups

`/powerup` — 10 interactive lessons with animated demos. Introduced v2.1.90. No config/frontmatter.

## Scheduling (verified 2026-07-20 against code.claude.com/docs/en/scheduled-tasks)

**Three options, not two** — the local/cloud split is the thing to get right:

| | Cloud (Routines) | Desktop scheduled task | `/loop` |
|---|---|---|---|
| Runs on | Anthropic cloud | your machine | your machine |
| Needs machine on | no | yes | yes |
| Needs open session | no | no | **yes** |
| Survives restart | yes | yes | only via `--resume`, if unexpired |
| Local file access | **no (fresh clone)** | **yes** | yes |
| Min interval | 1 hour | 1 minute | 1 minute |

- `/loop [interval] [prompt]` — session-scoped; **recurring tasks auto-expire 7 days**; max 50 tasks/session; `Esc` stops a waiting loop. Omit interval → Claude self-paces (1 min–1 hr) via `ScheduleWakeup`; omit prompt → built-in maintenance prompt, overridable with `.claude/loop.md` or `~/.claude/loop.md`.
- Tools: `CronCreate` / `CronList` / `CronDelete`, standard 5-field cron, local timezone. **Jitter**: recurring fires up to 30 min late (offset derived from task ID) — avoid `:00`/`:30` if timing matters.
- Disable entirely with `CLAUDE_CODE_DISABLE_CRON=1`.
- Routines shipped ~April 2026, research preview.

**Choosing:** for a deterministic local script (not an agent task), prefer the OS scheduler — `schtasks` on Windows. Involving Claude adds tokens and nondeterminism for zero benefit. Reach for Desktop scheduled tasks only when you want Claude to *reason about* the result. See [[project-seat-scout]].

## Cross-cutting rules

1. **Subagent invocation:** Always `Agent(subagent_type=..., description=..., prompt=...)`, never via bash.
2. **Memory lazy-loading:** Subdirectory CLAUDE.md needs a file-read in that dir to activate.
3. **Settings arrays concatenate** across scopes (permissions, MCP servers).
4. **Permission order:** Deny > Ask > Allow; first match wins.
5. **Skill vs command:** Same frontmatter, different convention (skill = tool, command = workflow entry).
6. **Context isolation:** `context: fork` works in both skills and commands.

## What to re-check first when refreshing

1. New official skills/agents added to defaults
2. Frontmatter field additions (fast-moving — new fields appear often)
3. New CLI flags and subcommands
4. MCP transport additions (stdio/http today; websocket/other?)
5. Settings additions around sandboxing and managed configs
