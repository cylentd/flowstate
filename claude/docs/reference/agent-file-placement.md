# Where an agent fact goes (Owner, 2026-12-02)

Put each fact where it costs least to load and still arrives when the agent acts on it.

| Kind | Loads | Use it for | Not for |
|---|---|---|---|
| `CLAUDE.md` / `AGENTS.md` | Every turn of every session in that folder | A rule the agent needs at the moment of acting, anywhere in the repo | Reference tables, command lists, history |
| Rule file (`.claude/rules/*.md`, `paths:` frontmatter) | When the session reads a file matching `paths:` | A rule tied to a file type or folder (tests, UI, scripts) | A rule that must hold before any file is read |
| Skill (`SKILL.md`) | Name and description every session; body only when triggered or invoked | A procedure the agent runs end to end | A one-line rule; facts read every turn |
| Docs (`docs/`, `claude/docs/reference/`) | Only when opened | Reference, explanations, history, long command tables | Anything the agent must obey without being told to look |
| Hook | Never loaded; runs on the tool call | A rule that must hold every time | Judgment calls |
| Memory | Index every turn; a file when recalled | A durable preference or a 1-2 line pointer | State, tables, procedures (`memory-gate.py` refuses them) |
| Scratchpad | Never | A throwaway script or note for one session | Anything another session needs |
| Runbook | Lives in docs; a skill runs it | Steps a person or agent follows by hand | Steps a script can do: write the script |

## Choosing

1. Must it hold every time, with no judgment? Hook.
2. Is it a procedure? Skill. A skill a session never runs gets `skillOverrides: name-only` in that session's settings.
3. Is it tied to a path? Rule file, plus a one-line pointer in `AGENTS.md`, because Codex does not read `.claude/rules/`.
4. Needed before any file is read, in every session? `CLAUDE.md` or `AGENTS.md`.
5. Otherwise: docs, with a pointer from whichever file the agent reads first for that task.

## Cost

- Instruction files and the skill list are paid on every turn; cache reads were 73% of a week's usage (2026-10-09).
- Example: the demo-app `AGENTS.md` trim (2026-12-02) moved 7.4 KB of command tables and UI workflow into two rule files and `docs/architecture/LANDING.md`.
- Rule file behaviour as verified 2026-10-05: `agent-instruction-files.md`.
