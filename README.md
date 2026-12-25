# Flowstate

Stop babysitting multiple agent terminals. Feed your vision and ideas to one Orchestrator,
stay in the zone, and let your agents build, review, QA, and land the code while you
move on to the next idea.

![How Flowstate works](shared/skills/flowstate/docs/flowstate-loop.svg)

You only get interrupted for real decisions, never for rebases, flaky setups,
or merge housekeeping. Want just the portable engineering standards and domain reference
shelves without orchestration? Grab [packages/agent-framework/](packages/agent-framework/README.md)
standalone with `--profile framework-only`.

## Quick start

You need Git, Claude Code, Python 3.12 or newer, and a repo with a `main` branch on `origin`.
By default a second provider (Codex or Gemini) reviews what Claude builds. Running it
[with only Claude](docs/setup-reference.md#providers) isn't proven end to end yet.

The installer sets up your whole user account, not one repo. Your own settings stay, and it asks
before it adds any of these:

- house rules for Claude Code and Codex, which stop agents from chaining shell commands or running
  full test suites in any project
- Git hooks that refuse commits straight to `main` in every repo
- background jobs that remove idle agent worktrees and, on Windows, keep Flowstate up to date

[See everything it changes](docs/setup-reference.md#what-the-installer-changes) before you run it.
If you already have your own skills, agents, or hooks in `~/.claude`, it stops and changes nothing
until you [make room for it](docs/setup-reference.md#if-you-already-have-your-own-files).

```bash
# Flowstate expects its checkout in ~/Projects (create the folder if you don't have one)
cd ~/Projects
git clone https://github.com/cylentd/flowstate.git
cd flowstate

# Link the skills, agents, and hooks into ~/.claude and ~/.agents (python3 on macOS and Linux)
python install.py

# Re-check the install anytime without changing anything
python install.py --check

# Take it back out
python install.py --uninstall
```

The check should end with `0 problem(s)`. Then start Claude Code in your repo and type
`/flowstate <your goal>`.

### Standards only (zero orchestration)

```bash
python packages/agent-framework/install.py install --profile framework-only
```

Installs portable engineering standards and ten on-demand domain reference shelves into your
home folder. The shelves cost zero tokens at startup. Keep personal overrides outside the repo with
`--overrides-dir ~/.flowstate/overrides`, and roll back cleanly anytime with
`python packages/agent-framework/install.py uninstall`. The full install with its house
rules already includes all of this, so run one or the other.

## Built not to torch your tokens

Running parallel agents naively burns through a week's quota in an afternoon. Flowstate
keeps token spend tight by default:

| Problem | What Flowstate does |
|---|---|
| 200k-token threads looping | Keeps state in a ledger on disk so sessions start fresh and light |
| Paying frontier prices for everything | Routes by stage: cheap models for fixes/lookups, mid-tier for builds, frontier for judgment and review ([models per stage](shared/model-routing.md)) |
| Burning tokens on chores | Python and shell scripts handle ledger updates, diff hashing, and land checks (0 tokens) |
| Every worker running the full test suite | Workers run only affected tests; broader tests run once at land |
| Bloated startup prompts | Domain references and optional modules load on demand (0 startup tokens) |

## Try the CLIs by hand

The same delivery path using the CLIs alone, after the full install, from a feature branch:

```bash
python $HOME/.claude/skills/flowstate/scripts/flowstate.py add --repo demo --title "Add count_lines" --kind story
python $HOME/.claude/skills/flowstate/scripts/flowstate.py set 1 --state running --branch feature
python $HOME/.claude/skills/testing/scripts/verdict.py record --verdict pass --by reviewer --note "ok"
python $HOME/.claude/skills/testing/scripts/land_gate.py
git land
python $HOME/.claude/skills/flowstate/scripts/flowstate.py land-record 1 --hash <sha> --note "count_lines"
```

`land_gate.py` refuses a code change with no test. Add `"verdict": {"required": true}` to your
repo's `.testing.json` and it also refuses a missing, failed, or stale review. `git land` refuses
uncommitted changes and a branch that is behind `origin/main`. It doesn't run your tests, so run
them first. `examples/tiny-cli/` is a practice project.

These checks catch mistakes by cooperating agents. They are not a security control between
agents running as the same OS user.

## Docs

| Read | For |
|---|---|
| [docs/setup-reference.md](docs/setup-reference.md) | What the installer changes, background jobs, private settings, repo layout |
| [shared/skills/flowstate/README.md](shared/skills/flowstate/README.md) | Config, ledger store, adapters, hooks |
| [shared/skills/lead/SKILL.md](shared/skills/lead/SKILL.md) | How the Lead sizes, dispatches, reviews, QAs, and lands |
| [shared/skills/lead/reference/ledger.md](shared/skills/lead/reference/ledger.md) | Ledger fields and commands |
| [packages/agent-framework/README.md](packages/agent-framework/README.md) | Standalone Agent Framework profiles, overrides, and board CLI |

## Tests

```bash
# Run the suites your change touches (needs pytest)
python scripts/run_suites.py --base origin/main

# Before every commit: flags personal names, paths, and hosts
python scripts/leak_scan.py
```
