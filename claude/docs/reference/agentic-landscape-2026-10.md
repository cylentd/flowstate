# Agentic tooling and practice through October 2026

Tool changes through Claude Code 2.1.314 and Codex 0.166.0 that touch this setup, and how strong the strategy evidence is. Check here before re-researching the same ground.

## Claude Code changes that touch this setup

| Version | Change | Effect here |
|---|---|---|
| 2.1.219 | Subagents nest to depth 3 by default. `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` disables it. | Only `claude-conductor` sets it. Ordinary sessions and T3 threads rely on prose. |
| 2.1.295 | `onFailure: "block"` for command and HTTP hooks. | Use on a safety hook. Today's hooks guard cost and shape, so failing open suits them. |
| 2.1.299 | Idle compaction: a 200K+ conversation idle about 54 minutes is compacted. On by default. `"idleCompaction": false` turns it off. | Fires before `fresh-start-guard.py` can see a prompt, so the guard may never trigger on those sessions. Not tested. |
| 2.1.300 | The mod hook `agent.spawn` can rewrite a workflow agent's prompt and model. | A possible tier gate for Workflow agents. |
| 2.1.304 | A mod's `tool.check` can answer `decider: "person"`: only the permission dialog or a host callback can approve. | A possible hard stop for force-push and governed paths. It is a mod, not a settings hook. |
| 2.1.306 | Workflow resume serves completed agents from the journal. | `dispatch` already relies on resume. No action. |
| 2.1.301 | `CLAUDE_CODE_RETRY_WATCHDOG_MAX_USAGE_LIMIT_WAIT_MS` ends unattended retry mode after a usage-limit wait. | Applies only with `CLAUDE_CODE_RETRY_WATCHDOG` on. |
| 2.1.314 | `permissions.blockWritesOutsideWorkingDirectories` for Write, Edit and NotebookEdit. | Does not cover Bash. Memory, plans and `V:` sit outside a repo cwd, so trial it before setting it globally. |

## Codex and T3 Code

**"Codex used a feature that ChatGPT sharing does not support."** This error ended all 4 Codex runs of T3 thread `f99774ef` on 2026-10-30. Its provider log holds one `spawn_agent` line per run. T3 issue #17679 reports the same failure: "Connect with ChatGPT rejects Codex subagents and leaves the chat unable to continue". PR #20270 proposed `agents.enabled=false` and closed unmerged on 2026-10-19, stating "Existing conversations containing unsupported native-agent history are not repaired." So retrying the same thread cannot work; start a new one. The cause is inferred from those sources and the log, not stated by T3.

**Codex config.** `~/.codex/AGENTS.md` is the global instruction file and `~/.codex/hooks.json` holds hooks, per third-party guides; the official config page was not read. A T3 Code pull request (#20270) passes `agents.enabled=false` and keeps both multi-agent feature flags off, read 2026-10-30.

**Local state, 2026-10-30 (rules part superseded the same day).** `~/.codex` had no `AGENTS.md` and no `hooks.json`, so none of the shared instructions or hooks reached Codex sessions. Whether Codex reads `~/.agents/skills` here is untested. (Superseded 2026-11-16, next paragraph.)

**Codex skill locations, read 2026-11-16 from [the official skills page](https://developers.openai.com/codex/skills).** Codex reads user skills from `~/.agents/skills` and repo skills from `.agents/skills` in every folder from the working directory up to the repo root, and follows symlinked skill folders. It does not list `.claude/skills`. So the shared skill set already reaches Codex through the `~/.agents/skills` junction (not yet tested in a session), while a repo's `.claude/skills/` reaches Codex only when `AGENTS.md` names the file to read. A cross-tool project skill goes in the repo's `.agents/skills/`. `~/.codex/skills` held junctions for `handoff` and `wrap-up` that pointed into a removed worktree (`wrap-up-skill`), so they resolved to nothing; deleted 2026-11-16. Only Codex's own `.system` folder is left there. Point a new Codex skill link at `shared/skills`, never at a worktree.

**Local state, 2026-10-30, after Batch 1.** `scripts/codex_rules.py` writes `~/.codex/AGENTS.md` on every land and from `install.ps1`, and sets `features.multi_agent = false`, `agents.enabled = false` and `project_doc_max_bytes = 65536` in `~/.codex/config.toml`. There is still no `hooks.json`, so the shared pre-tool hooks do not run in Codex.

## Standards

- **MCP 2026-07-28** is stateless, with no `initialize` or `Mcp-Session-Id`. This concerns server authors, not a client-only setup.
- **Agent Skills:** one `SKILL.md` works across Claude Code, Codex and Gemini CLI, per blog tests only.
- **AGENTS.md:** Claude Code reads it only where no `CLAUDE.md` exists in that directory or above (2.1.277, see `agent-instruction-files.md`).

## Strategy evidence

| Claim | Strength | Source |
|---|---|---|
| Harness design moves results as much as model choice | Preprints; headline numbers seen only through secondary reports | arXiv 2609.00006, 2609.11987, 2609.20804 |
| Harness-reported token counts mislead across tools | Preprint: its authors corrected a cache-token defect in their own cost telemetry | arXiv 2609.11987 |
| Review, not writing, is the bottleneck | Practitioner opinion | Datadog |
| Skill evals need implicit prompts, negative controls, and each miss added as a case | Vendor guide | OpenAI |
| Summarizing history can cut recall and raise cost | One team: recall 92% to about a third, cost about 2x, from breaking the prompt cache | Louis Bouchard |
| Agents raise developer productivity | Unsettled: reported intervals include zero, no primary study on current agents found | Secondary reports of METR |

## Security

All of this is vendor or secondary reporting. npm campaigns have planted MCP servers in agent configs (SANDWORM_MODE, February 2026) and persisted through SessionStart hooks (Mini Shai-Hulud, April 2026). CVE-2026-30615 is a prompt injection to code execution in Windsurf. A report of 440+ bad packages in the MCP Registry is unconfirmed, from one source.

## Sources and coverage

Verified 2026-10-30 against Claude Code 2.1.314 as installed.

Coverage gap: 2.1.232-258, 2.1.267-276 and 2.1.290-296 were read through a summary, not verbatim. Quotes were capped at 125 characters. Codex 0.166.0 and 0.165.0 release notes were read in part. No T3 Code doc on instruction passing was read.

- [Claude Code changelog](https://raw.githubusercontent.com/anthropics/claude-code/main/CHANGELOG.md)
- [Codex releases](https://github.com/openai/codex/releases)
- [T3 Code](https://github.com/pingdotgg/t3code), [PR #20270](https://github.com/pingdotgg/t3code/pull/20270)
- [MCP 2026-07-28](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [Codex subagents](https://developers.openai.com/codex/subagents.md)
- [Harness or Model?](https://arxiv.org/pdf/2609.11987), [An Empirical Study of Harness Design](https://arxiv.org/pdf/2609.20804), [Harness Engineering source-code study](https://arxiv.org/pdf/2609.00006)
- [Datadog: closing the verification loop](https://www.datadoghq.com/blog/ai/harness-first-agents/)
- [OpenAI: testing agent skills with evals](https://developers.openai.com/blog/eval-skills)
- [Context engineering in 2026](https://www.louisbouchard.ai/context-engineering-2026/)
- [Supply-chain roundup](https://phoenix.security/accelerating-supply-chain-attacks-npm-pypi-vsx-ai-enabled-2026/)
