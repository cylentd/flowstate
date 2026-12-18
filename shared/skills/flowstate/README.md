# Flowstate

**Flowstate** turns one goal into delivered, reviewed, landed work and reports one status.
You talk to one **Orchestrator**. It splits the goal into outcomes. A **Lead** owns each outcome
from implementation through independent review and landing, and workers do the editing.
A ledger on disk records every item, question and answer, so a restarted thread picks up
where the last one stopped.

On plain Claude Code the Orchestrator acts as the only Lead and parallelism comes from workers.
A host adapter (below) can launch separate Lead threads.

## Install

Needs Python 3 and a Claude Code config folder.

```
python install.py
```

Run it from this folder. It does three things, and prints each one:

| Step | Result |
|---|---|
| Copy the `flowstate`, `coordinator` and `lead` skills | `~/.claude/skills/` |
| Copy role agents, if the skill ships any | `~/.claude/agents/` |
| Write the config and the hook notes | `~/.flowstate/config.json`, `~/.flowstate/hooks-snippet.md` |

It never edits `settings.json`. An existing `config.json` is kept.

Useful flags:

```
python install.py --dry-run                 # print what would change
python install.py --target <dir>            # install into another Claude config folder
python install.py --config-dir <dir>        # write the config somewhere else
python install.py --store ~/team-ledger     # choose the store (see below)
python install.py --force-config            # replace an existing config.json
```

Check the install: start Claude Code in a repository and type `/flowstate <goal>`.

## Config

The user config is `~/.flowstate/config.json`. The schema is [config.schema.json](config.schema.json)
and the full store rules are in [reference/config.md](reference/config.md).

| Key | Meaning |
|---|---|
| `store` | Where the ledger lives. `repo` (default) keeps `.flowstate/` next to the repository's Git directory, shared by every worktree. A path such as `~/team-ledger` shares one ledger across repositories. |
| `looks_url` | Address of the Flowstate page. Setting it enables the page adapter. |
| `link_url` | Address people outside this machine use for the same page. Falls back to `looks_url`. |
| `routing_doc` | Optional path to your own model-routing notes. Flowstate links it from prose. |

`budget_doc` works like `routing_doc` for budget notes.

Two environment variables override `store`, in this order: `FLOWSTATE_DIR`, then
`AGENT_CONDUCTOR_DIR` (the older name). With nothing set, the ledger falls back to
`~/.agent-conductor` so an existing install keeps its history.

Print the ledger path for the current repository without creating it:

```
python ~/.claude/skills/flowstate/scripts/flowstate.py store-path
```

### Per-repository file

`flowstate.json` at the repository root is optional. It declares `scopes` (each with `paths`,
optional `exclude`, `vision`, `todo` and `title`) and an `adapters` list. Without it the
repository is one scope.

From a project checkout, run `python <skills>/flowstate/scripts/flowstate.py greet` for a read-only
startup summary. It shows active goals from `GOALS.md`, per-key status, open questions, and quality
flags in at most 34 lines. Open items for each key are ordered: needs-david, running, blocked, then
queued. Overflow counts show how many lines were left out. Missing goals, telemetry, or reviewer
verdicts are marked `unavailable`. A malformed scope config makes quality flags unavailable.
A key with no reviews has no first-review pass rate.

## Adapters

All optional. Flowstate works without any of them: the Orchestrator asks you in its own thread
and records your answer with `answer ID --via orchestrator`.

| Adapter | Turn it on | What it adds |
|---|---|---|
| [T3 Code](adapters/t3.md) | Run inside T3 Code; list it in `flowstate.json` `adapters` | Separate Lead threads, launched and messaged by the host. See also [T3 Orchestrator](adapters/t3-coordinator.md). |
| [Flowstate page](adapters/flowstate-page.md) | Set `looks_url` | Open questions, captures and Lead status. |

The first answer wins, wherever it came from.

## Hooks (opt-in)

Hooks add guard rails for long-running Leads. Flowstate works without them.

| Hook | Event | Effect |
|---|---|---|
| `conductor_context.py` | SessionStart | Tells a retired Lead to forward late messages without acting; greets a registered Lead with its scope and open items, except on a resume that already holds them. |
| `conductor_read_cap.py` | PreToolUse (Read, Glob) | Denies an unranged read of a file over 40 KB, and a Glob into the ledger store. |
| `fresh_start_guard.py` | UserPromptSubmit | Tells a retired Lead to forward late messages without acting; tells a live Lead to save state to the ledger as context grows, then to hand over. |
| `aged_questions.py` | UserPromptSubmit | Shows aged unanswered asks to a registered Orchestrator. |
| `clear_guard.py` | Stop | Blocks a reply that asks for a clear the ledger does not back. |
| `lead_reply_guard.py` | Stop | Flags a launched Lead's reply that asks the user in chat instead of parking an `ask`. Warns until 2026-12-07, then blocks. |
| `resume_stop.py` | Stop | Records a Stop for the registered conductor's pending work checkpoints. |

To enable them, open `~/.flowstate/hooks-snippet.md`. It holds the `hooks` object with your
install paths filled in. Merge it into `~/.claude/settings.json`, keeping hooks already there.
The snippet source is [hooks/settings.snippet.json](hooks/settings.snippet.json).

## Check the code

```
python shared/skills/flowstate/scripts/portability_lint.py   # no personal names, paths or host-only steps
python -m pytest -q shared/skills/flowstate
```

## Layout

| Path | Holds |
|---|---|
| `SKILL.md` | Entry: roles and host choice. |
| `scripts/` | The ledger CLI (`flowstate.py`) and its modules. |
| `adapters/` | Host and channel adapters. |
| `hooks/` | Opt-in hooks and the settings snippet. |
| `reference/` | Config and store rules. |
| `install.py` | The installer. |

The `coordinator` and `lead` skills are the playbooks the Orchestrator and each Lead follow.
