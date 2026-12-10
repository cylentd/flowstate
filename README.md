# Flowstate

Stop babysitting multiple agent terminals. Feed your vision and ideas to one Coordinator,
stay in the zone, and let your agents build, review, QA, and land the code while you
move on to the next idea.

![How Flowstate works](docs/flowstate-loop.svg)

You only get interrupted for real product decisions, never for rebases, flaky setups,
or merge housekeeping. Want just the portable engineering standards and domain reference
shelves without orchestration? Grab [packages/agent-framework/](packages/agent-framework/README.md)
standalone with `--profile framework-only`.

## Quick start (with preflight)

Run `setup.py` to install Flowstate and run a preflight check (Git/Python versions, `origin`
remote, `.gitignore` for worktrees, auto-detected test command, read-only `reviewer`/`qa`
agent permissions, and ledger CLI smoke test):

```bash
# Project install (copies into <your-repo>/.claude and runs preflight)
python setup.py --project /path/to/your-repo

# Or user install (available in every repo under ~/.claude)
python setup.py --user --repo /path/to/your-repo

# Re-run preflight anytime without modifying files
python setup.py --check --repo /path/to/your-repo
```

Start Claude Code in your repo, run `/agents` to confirm `builder`, `reviewer`, and `qa` are
listed, and type `/flowstate <your goal>`.

### Standards only (zero orchestration)

```bash
python setup.py --framework-only --target ~
```

Installs portable engineering standards and nine on-demand domain reference shelves into
`~/.agents/` with zero startup-token cost. Keep personal overrides outside the repo with
`--overrides-dir ~/.flowstate/overrides`, and roll back cleanly anytime with
`python packages/agent-framework/install.py uninstall --target ~`.

## Built not to torch your tokens

Running parallel agents naively burns through a week's quota in an afternoon. Flowstate
keeps token spend tight by default:

| Problem | What Flowstate does |
|---|---|
| 200k-token threads looping | Keeps state in a ledger on disk so sessions start fresh and light |
| Paying frontier prices for everything | Routes by stage: cheap models for fixes/lookups, mid-tier for builds, frontier only for judgment and review ([tiers and models per provider](.claude/skills/flowstate/README.md#model-tiers); one subscription is enough) |
| Burning tokens on chores | Python and shell scripts handle ledger updates, diff hashing, and land checks (0 tokens) |
| Every worker running the full test suite | Workers run only affected tests; the full suite runs once at land |
| Bloated startup prompts | Domain references and optional modules load on demand (0 startup tokens) |

## Try the CLIs by hand

The same delivery path using the CLIs alone, from a feature branch:

```bash
python .claude/skills/flowstate/scripts/flowstate.py add --repo demo --title "Add count_lines" --kind story
python .claude/skills/flowstate/scripts/flowstate.py set 1 --state running --branch feature
python .claude/skills/flowstate/tools/verdict.py record --verdict pass --by reviewer --note "ok"
python .claude/skills/flowstate/tools/verdict.py qa --result pass --by qa --note "ran it" --evidence ../qa.txt
python .claude/skills/flowstate/tools/land.py --check "python -m pytest -q"
python .claude/skills/flowstate/scripts/flowstate.py land-record 1 --hash <sha> --note "count_lines"
```

`land.py` refuses a missing, failed, or stale review verdict or QA record, a branch that is not
a fast-forward of `origin/main`, and a failing check. `examples/tiny-cli/` is a practice project;
`tests/test_story.py` runs this end to end against a local bare origin.

These checks catch mistakes by cooperating agents. They are not a security control between
agents running as the same OS user; read the
[trust boundary](.claude/skills/flowstate/README.md#trust-boundary) before relying on them.

## Docs

| Read | For |
|---|---|
| [.claude/skills/flowstate/README.md](.claude/skills/flowstate/README.md) | Install, config, store, schema names, trust boundary |
| [.claude/skills/lead/SKILL.md](.claude/skills/lead/SKILL.md) | How the Lead sizes, dispatches, reviews, QAs, and lands |
| [.claude/skills/lead/reference/ledger.md](.claude/skills/lead/reference/ledger.md) | Ledger fields and commands |
| [packages/agent-framework/README.md](packages/agent-framework/README.md) | Standalone Agent Framework profiles, overrides, and board CLI |

## Tests

```bash
python -m pytest -q tests/
```
