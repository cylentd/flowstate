# Reference index: agentic config, tools and live facts

Purpose: every dated reference doc in this folder, plus the short live facts that used to sit in memory. Check a row's date before relying on it; past 60 days, re-verify (freshness rule).

Last verified: 2026-10-29 (memory restructure). Rows keep the date of the fact, not of this move.

## Docs in this folder

| Doc | Covers | Verified |
| --- | --- | --- |
| `agentic-landscape-2026-10.md` | Claude Code and Codex changes through 2.1.314 and 0.166.0, the Codex "ChatGPT sharing" error, strategy evidence graded by strength. | 2026-10-30 |
| `claude-models-2026-10.md` | Claude lineup, prices, Owner's tier trials. Prices change: confirm with the claude-api skill before quoting. | 2026-10-07 |
| `claude-subagents-2026-10.md` | Nesting since v2.1.219 (default depth 3); `claude-conductor` sets `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`. | 2026-10-07 |
| `agent-instruction-files.md` | Claude Code reads AGENTS.md (v2.1.277) only where no CLAUDE.md exists in that dir or above; an `@AGENTS.md` shim still works. | 2026-10-05 |
| `stacked-branches.md` | Use `git rebase --update-refs` for local stacks; GitHub stacked PRs skip land-time rebuilds. | 2026-09-10 |
| `modern-css-motion.md` | Native CSS motion notes; check before reaching for a JS library. | see doc |
| `~/.agents/references/domains/index.md` | Curated library and GitHub repo shelves across nine engineering domains (promoted to portable Agent Framework). | 2026-12-03 |
| `espn-site-api.md` | ESPN site API shapes. | see doc |
| `disk-cleanup.md` | Freeing disk space: save a small project timeline to Google Drive, then clear old captures; worktree, temp and cache rules. | 2026-12-23 |
| `look-tests.md` | A prototype Owner is still judging. New games until "keep it": what waits, the play gate, the catch-up work (not yet run). Flagged look changes: spec table, geometry by test, taste by slider (run once, 2026-11-16). | 2027-01-01 |
| `ui-taste.md` | Owner's UI rules and taste observations. | 2026-10-29 |
| `claude-code-ecosystem.md` | Claude Code primitives map. **Stale**: re-verify before relying. | 2026-07-20 |
| `copilot-ecosystem.md` | Copilot primitives and the dual-support bridge. **Superseded**. | 2026-09-01 |

## Live facts (moved from memory 2026-10-29)

- **Discord launch.** Superseded 2026-12-03: the Discord agent link (`claude-discord`, `discord-link`) is retired. Discord stays only for job notification webhooks.
- **Skill trigger evals.** Run them with a scratch script plus `--disallowedTools` and `--max-turns 3`, never skill-creator's `run_eval.py`: it breaks on Windows and headless `claude -p` edits repos. Procedure: `shared/skills/testing/references/skill-trigger-evals.md`. (2026-09-10)
- **`context: fork` skills** run in a fresh subagent that gets `$ARGUMENTS` and the global CLAUDE.md rules but no history. Put `$ARGUMENTS` in the body and choose a model under the shared routing policy. Copilot has no fork. (2026-09-10)
- **Grill skill.** `shared/skills/grilling` is the only one; `grill-me` was removed 2026-09-10. Skip any `grill-me` folder in the skill libraries.
- **Cylent Labs.** Umbrella publisher; each product keeps its own name. example.org is on Cloudflare (registrar, DNS, email routing); Vercel records are DNS only (grey cloud; the proxy breaks Vercel certs). New services sign up as `<service>@example.org`; new projects go on `<name>.example.org`. Vercel Hobby is non-commercial only. Registered personal, no LLC yet. (2026-10-03)
- **Anima licence.** CircleStone Labs Non-Commercial License (Anima base, turbo, waiANIMA, LLLite) restricts the weights only: images may ship commercially. Not allowed: embedding weights, runtime generation, paid generation services. Commercial weights: tdrussell@circlestone.ai. Don't re-flag the art as unshippable. waiANIMA Civitai permissions unverified. (2026-10-02)

## REA MCP with Ghidra (verified 2026-10-29)

- `rea-agents@6.7.0`, user-scope MCP, uses Ghidra 12.1.4 at `~/tools/ghidra_12.1.4_PUBLIC` with Temurin JDK 21 (winget `EclipseAdoptium.Temurin.21.JDK`). REA rejects Ghidra 12.2; it wants 12.1.x.
- `GHIDRA_INSTALL_DIR` and `JAVA_HOME` live in the MCP entry, not the user env.
- Re-register from Bash with `MSYS_NO_PATHCONV=1 claude mcp add rea -s user -e ... -- cmd.exe /d /c npx -y rea-agents@6.7.0 mcp`. Git Bash otherwise mangles `/d /c`; PowerShell 5.1 eats `--` and inner JSON quotes.
- Check with `npx -y rea-agents@6.7.0 doctor`.
- `JAVA_HOME` names a versioned folder (now `C:\Program Files\Eclipse Adoptium\jdk-21.0.13.9-hotspot`), so a JDK update or reinstall breaks it with `runtime_missing`. Fix: re-register with the new folder name.
- Superseded: "broken late 2026-10-29". Fixed the same day: JDK 21.0.13.9 installed and REA re-registered. Not yet tested with a Ghidra open.
