# flowstate

flowstate coordinates coding agents across projects and ships the independently installable Agent Framework under `packages/agent-framework/`. Personal and machine-specific adaptations live outside the base in `~/.flowstate/` (`config.json` and `overrides/`).

Edit files in this repo. Never author files directly under `~/.claude` or `~/.agents`; those paths are links back here.

## Start a project

Use `/flowstate <goal>` in the project thread. The **Orchestrator** handles questions directly and acts as **Lead** for one deliverable. For independently deliverable scopes, it routes work to their leads and gives you one status.

The **Orchestrator** is the role previously called the Coordinator. See [ROSTER.md](ROSTER.md) for the full org chart, specialist agents, optional Lead personas, and Departments. The [model routing guide](shared/model-routing.md) explains how Leads choose models for implementation and independent review, and how routing changes when provider capacity is limited.

## Land changes and measure delivery

Flowstate records landing requests in a shared [land queue](shared/landing.md). The queue ticket store is available. Runner integration is tracked separately. Each repository still owns its required checks.

The [delivery metrics command](scripts/delivery_metrics.py) reports landed changes, failed and interrupted attempts, and time spent with failing checks on the default branch over a selected UTC interval. It complements the per-attempt timing log below.

## Layout

```
shared/                 vendor-neutral files, also read by other tools through ~/.agents
  instructions.md       global rules  -> @imported by claude/CLAUDE.md
  hooks/                compound_check.py + test   -> ~/.agents/hooks
  scripts/              wrapper scripts for pipes  -> ~/.agents/scripts
  skills/               one skill set              -> ~/.claude/skills and ~/.agents/skills
claude/                 Claude Code only
  CLAUDE.md             Claude-specific extras; imports shared/instructions.md. ~/.claude/CLAUDE.md is a 1-line stub that imports this.
  hooks/                PreToolUse adapter -> ~/.claude/hooks
  docs/reference/       dated ecosystem snapshots  -> ~/.claude/docs
  settings.json         snapshot of ~/.claude/settings.json (install.py --capture to refresh)
  statusline.py         snapshot of ~/.claude/statusline.py
install.py              creates or repairs links and configures entry points
```

## Install on a new machine

```sh
export FLOWSTATE_HOME="$HOME/Projects"/flowstate
git clone https://github.com/cylentd/flowstate.git "$FLOWSTATE_HOME"
python "$FLOWSTATE_HOME/install.py" --repo "$FLOWSTATE_HOME"
```

The installer uses junctions on Windows and symlinks on macOS and Linux. On Windows, `install.ps1` still accepts `-Check` and `-Capture`. The installer reports scheduler setup as deferred.

## Verify

Run `python scripts/leak_scan.py` before committing. The PR check reads the proposed
Git tree with the base branch's rules, including filenames and dotfiles. It permits
the legacy ledger state `needs-david` and CLI flag `--david`. The scan covers known
personal identifiers and checkout paths. It does not inspect Git history or replace
a dedicated secret scanner.

```sh
python install.py --check
python shared/hooks/test_compound_check.py
```

Then in a Claude Code session run `/context` and confirm `~/.claude/CLAUDE.md` and the imported `claude/CLAUDE.md` appear under Memory files.

The **Platform** workflow uploads install and land logs, suite reports, and skip reasons for Windows, macOS, and Ubuntu. It uses a temporary home and a local bare Git remote.

## Land time log

A successful `git land` appends branch age and size to `~/.agent-timelog/lands.jsonl`. Timed attempts add `result`, elapsed seconds and stage durations. Use `git timelog --runs` for median and p90 seconds, failed and killed counts, and the slowest stage per repo and lane. Use `git timelog` for branch-age quartiles per repo and kind. A `Kind: <word>` commit trailer overrides the inferred kind (`code`, `docs`, `tests`).

Timed agent-config lands also record completed suites under `suites`. Each suite has a `wall_s` value in seconds. Pytest suites include up to ten `[seconds, "phase test_id"]` pairs under `slowest`. The log shortens phase and ID strings longer than 96 characters and ends them with `...`. If a suite runs again in the same land, the row keeps its slowest run and the durations from that run.

## Gotchas

- Claude Code writes `~/.claude/settings.json`. Run `python install.py --capture` after changing hooks or permissions to refresh the checkout's snapshot.
- Claude Code skips a symlinked or hard-linked `~/.claude/CLAUDE.md` in Cowork desktop sessions. The stub-plus-import approach avoids that.
