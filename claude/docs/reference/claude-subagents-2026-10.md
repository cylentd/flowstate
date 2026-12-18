# Claude Code subagents and orchestration (verified 2026-10-07)

Source: code.claude.com/docs/en/{sub-agents,agent-teams,cross-session-messaging,agents,agent-view,workflows,hooks,model-config}; anthropic.com/engineering posts named below. Docs pages carry version tags, not dates. Supersedes the subagent parts of `claude-code-best-practice/best-practice/claude-subagents.md`, which lacks `fable`, `omitClaudeMd`, `experimental.cacheTtl`, permissionMode `manual`, and wrongly says Explore runs on haiku (it runs on the main model).

## Agent definition frontmatter

name, description, model (`sonnet|opus|haiku|fable|inherit|<full id>`), tools (`Agent(x,y)` allowlist only for a `--agent` main session), disallowedTools, permissionMode (`default|acceptEdits|auto|dontAsk|plan|manual`), effort (`low..max`, incl. `xhigh`), maxTurns, skills (full preload), mcpServers, hooks (ignored in plugin agents), memory (`user|project|local`), isolation (`worktree`), background, color, initialPrompt, omitClaudeMd (v2.1.271+), experimental.cacheTtl (`5m|1h`, v2.1.248+).

Model precedence: per-call param > frontmatter > `CLAUDE_CODE_SUBAGENT_MODEL` > session (`..._FORCE=1` overrides all).

## Limits and controls

| Thing | Value |
|---|---|
| Nesting | Allowed since v2.1.219, default depth 3 |
| Disable nesting | `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` (set by `claude-conductor`) |
| Concurrent subagents | 20 (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`) |
| Wall-clock timeout | None documented (unverified); `maxTurns` is the cap |
| Background result | Completion notification on a later turn; `/tasks`; stop with `TaskStop` |
| Mid-run correction | `SendMessage` to the agent id/name |
| Transcript | `~/.claude/projects/<proj>/<session>/subagents/agent-<id>.jsonl` (mtime = liveness) |

## Built-ins and when Anthropic recommends them

| Built-in | For |
|---|---|
| Subagents | Side tasks that would flood context |
| Agent teams (experimental) | Peers that must talk; no nesting, no worktree isolation |
| Workflow tool / `/batch` | A script holds the plan; dozens to hundreds of agents; resumable |
| Agent view (`claude --bg`, `claude agents --json`, research preview) | Background sessions with states working/blocked/done/failed |
| Cross-session `SendMessage` / `ListAgents` (Windows v2.1.234) | Peer sessions; `notify_when_idle` (v2.1.236) for one idle notice; receiver needs `crossSessionInbound: accept` when permission modes differ |

## Guidance

- Orchestrator Opus + Sonnet workers beat a single agent by 90.2%; multi-agent costs ~15x tokens and fits coding with shared context poorly (research-system post, 2025-06-13).
- A separate skeptical evaluator beats self-review; each harness piece encodes a model weakness, so prune it as models improve (harness post, 2026-03-24).
- Opus 5.5 at medium effort ≈ Opus 5 at high; max effort tends to overthink (model-config).
- Anti-patterns: many agents for easy tasks, duplicated work, two agents on one file, a lead that implements instead of waiting; subagents cannot `AskUserQuestion`.
