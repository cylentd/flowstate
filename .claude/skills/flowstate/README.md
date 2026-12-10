# Flowstate

**Flowstate** turns one goal into delivered, reviewed, landed work and reports one status.
You talk to one **Coordinator**. A **Lead** owns each outcome from implementation through
independent review and landing, and workers do the editing. A ledger on disk records every item,
question and answer, so a restarted thread picks up where the last one stopped.

On plain Claude Code the Coordinator acts as the only Lead and parallelism comes from workers.

## Install

Needs Python 3.9 or later and Git 2.31 or later (tested on Python 3.13 and Git 2.47, Windows). The scripts use only the Python standard library. No settings, hooks or other personal config are needed. The `.claude` folder of this repository holds:

| Path | Holds |
|---|---|
| `skills/flowstate/` | This file, the entry skill, the ledger CLI (`scripts/`) and the review, QA and land tools (`tools/`) |
| `skills/lead/` | The Lead playbook and its references |
| `agents/builder.md`, `agents/reviewer.md`, `agents/qa.md` | The three worker roles |

**Project install:** copy `.claude/` into the project root. Commit it if feature worktrees should carry it; the Lead passes absolute tool paths, so the tools work from a worktree either way. Add `.claude/worktrees/` to the project's `.gitignore`.

**User install** (every project): copy `.claude/skills/flowstate`, `.claude/skills/lead` and the three files in `.claude/agents/` into the same places under `~/.claude/`. First check that `~/.claude/agents/` has no `builder.md`, `reviewer.md` or `qa.md` of your own: a copy overwrites them, and a project's own agent of the same name may be the one Claude Code picks there.

Check the install: start Claude Code in a Git repository, run `/agents` and confirm `builder`, `reviewer` and `qa` are listed, then type `/flowstate <goal>`. If a role is missing, the Lead falls back to a `general-purpose` agent briefed with that role's file, and loses that role's tool limits.

## Config

The user config is `~/.flowstate/config.json`. It is optional.

| Key | Meaning |
|---|---|
| `store` | Where the ledger lives. `repo` keeps `.flowstate/` next to the repository's Git directory, shared by every worktree. A path such as `~/team-ledger` shares one ledger across repositories. |
| `ask_age_hours` | When `aged-questions` starts listing an unanswered ask. Default 4. |
| `provider_fallback` | `true` lets `attempt-fallback` switch a limited worker to the other provider. Default `false`. Any other value is an error (exit 2). |

Two environment variables override `store`, in this order: `FLOWSTATE_DIR`, then
`AGENT_CONDUCTOR_DIR` (the older name). With nothing set, the ledger lives in `~/.agent-conductor`,
the folder older releases used.

Print the ledger path without creating it:

```
python <skills>/flowstate/scripts/flowstate.py store-path
```

The review verdicts and QA records live in `FLOWSTATE_LAND_HOME`, default `~/.flowstate/land`.

## Model tiers

Workers run in three tiers. With one subscription, every stage stays on that one provider; this is the default.

| Provider | small (lookups, summaries, quick fixes) | mid (builds, QA) | judgment (review, validation, design calls) |
|---|---|---|---|
| Claude | `claude-haiku-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` |
| Codex | `gpt-6-luna` | `gpt-6.2-sol` | `gpt-6.2-astra` |

Model ids come from `MODELS` in `scripts/flowstate_core/model_fallback.py`; edit them to match your host.

**Provider fallback is off.** When a worker hits a usage limit, `attempt-fallback ATTEMPT --error TEXT` exits 4 and prints "provider fallback is off". It switches nothing. To let it move that stage to the other provider's same tier (exit 0, prints the target), set `"provider_fallback": true` in `~/.flowstate/config.json`.

## Answers

The Coordinator asks the user in its own thread and records the answer with
`answer ID --via coordinator`. The first answer wins, wherever it came from.

## Schema names

An item waiting on the user is `needs-user`, and a chain root carries the mark `user`. Older
releases wrote `needs-david` and `david`. This CLI reads both and accepts `--state needs-david` and
`hello --david`. What it writes depends on who created the ledger:

| Ledger | Stored spelling | Older CLI |
|---|---|---|
| Created by an older release | `needs-david` and `david`, for old and new records alike | Keeps working, so a rollback is safe |
| Created by this release (it holds `"spelling": "neutral"`) | `needs-user` and `user` | Does not recognise these asks or roots; do not point it here |

Nothing rewrites an older ledger in place. To move to neutral names, start a new store
(`FLOWSTATE_DIR` or `store` in the config) and leave the old ledger for the older CLI.

## Trust boundary

Flowstate guards against mistakes by cooperating agents: a land without a review, a stale
review, a skipped QA run, a worker that writes the shared ledger by accident. It does not stop an
agent that sets out to bypass it. Every agent runs as your OS user with the same files, Git
credentials and environment.

| Guarantee | Holds on plain Claude Code? | Why |
|---|---|---|
| `land.py` needs a current review PASS and QA record for the exact diff, a fast-forward and passing checks | Yes | The tool checks the Git state and the verdict store itself |
| Reviewer and QA cannot edit files with Edit or Write, and no role can start an agent | Yes, for the installed role files | Claude Code applies each agent file's `tools` and `disallowedTools`. Bash can still write files; that limit is the role's instructions and your permission settings |
| A record's `--by` names who made it | No | It is self-declared. Anyone with a shell can record a PASS |
| A worker cannot write the real ledger, mark a root, or open a ticket for another thread | No | These checks read the calling thread from `T3CODE_THREAD_ID`, which plain Claude Code does not set. Without it, a call cannot be told apart from the Lead's own call |

On plain Claude Code, the absence of `T3CODE_THREAD_ID` says nothing about who is calling. Treat
the thread checks as enforced only under a host that sets that variable for every thread, and
treat its value as the host's claim, not proof. The thread commands (`hello --root`,
`coordinator`, `chain`, `handoff`, `takeover`, `ticket`) are for such hosts; the plain Claude Code
story does not use them.

To narrow what agents can do beyond this, use Claude Code permission rules in `settings.json`,
and do not run workers under `bypassPermissions`.

## Test disclosures

The author of a change records any change to a test that already landed in the commit message. Nothing in this repository enforces it; `land.py` and `verdict.py` read no commit trailers. The convention rests on the reviewer.

| Trailer | Use it when | Form |
|---|---|---|
| `Test-Tightened:` | A test got stronger | `Test-Tightened: ENTRY what is stronger` |
| `Test-Reapproved:` | A test's expected behavior changed | `Test-Reapproved: ENTRY old behavior, new behavior, why` |

`ENTRY` names the test. `Test-Reapproved` records the change; it is not a personal sign-off. A removed assertion gets its own disclosure line in the commit body: which assertion went, and what covers it now or why it is no longer needed. Routine renames and fixture edits need no extra round.

The reviewer compares the real test diff with the disclosure. It flags skipped cases, removed assertions, widened tolerances, and tests edited only to hide a failure.

List the disclosures:

```
git log --extended-regexp --grep='^(Test-Reapproved|Test-Tightened):' --format='%h %s%n%b'
```

Runnable demo: [examples/test-disclosure](../../../examples/test-disclosure/README.md).

**Asking the Owner.** Ask the Owner only about an unsettled product behavior. The author never asks for a per-test token. A token gate is off by default, and no config key turns one on. A repository that wants a gate must add one itself.

## Check the code

```
python -m pytest -q tests/test_compat_ledger.py tests/test_land.py tests/test_story.py tests/test_worktree.py tests/test_roles.py tests/test_active_views.py
```

Run from the repository root. The tests run the real CLIs in throwaway homes and Git repositories.

## Layout

| Path | Holds |
|---|---|
| `SKILL.md` | Entry: roles on plain Claude Code. |
| `scripts/flowstate.py` | The ledger CLI; `ticket.py` and `ledger_commands.py` add tickets, takeover and land-record. |
| `scripts/flowstate_core/` | The ledger rules, one module per concern. |
| `tools/verdict.py` | A review verdict and QA evidence, bound to the exact diff and merge base. |
| `tools/land.py` | Fast-forward landing that needs a current review PASS and QA record. |

The `lead` skill is the playbook the Lead follows.
