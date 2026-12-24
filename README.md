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

**Ignore files.** The installer copies `git/ignore` (worktrees, scratch, `wake-home`, local settings and similar local-only artifacts) to `~/.flowstate/gitignore` and points git's `core.excludesfile` at it only when you have none set. An existing `core.excludesfile` is never replaced; the installer prints one line showing how to append ours. `python install.py --check` reports the file as `OK gitignore` or `FIX gitignore`. For a repo on a machine without the global file, `python install.py --gitignore-template <repo>` creates `<repo>/.gitignore` from `templates/gitignore`, or appends only the lines that are missing; it never removes or reorders existing lines and runs only when asked.

## Private and custom changes

flowstate is one public repo. Nothing personal, private or machine-specific goes in it. Keep those changes in `~/.flowstate/`, which is outside the repo and never committed:

| Where | What it holds |
|---|---|
| `~/.flowstate/config.json` | Per-machine settings. Keys the repo reads: `store` (ledger location: `repo`, an absolute path or a `~/` path), `link_url` and `looks_url` (the Looks page base; `link_url` wins), `routing_doc` and `budget_doc` (doc pointers the Flowstate skill installer writes), `install.allJobs` (`true` installs every scheduled job), and `launch` (`domain`, `vercel_team`, `cloudflare_zone` and `showcase` for the `launch-game` skill). The root `install.py` creates the file when it is missing and keeps it on later runs. |
| `~/.flowstate/overrides/` | Your private or custom files: extra agents, skills, references, scripts or hooks. Create the folder yourself. |
| `~/.flowstate/lint-names.txt` | Optional, one name per line. See the name lint below. |

How overrides apply today:

- Only the Agent Framework installer (`packages/agent-framework/install.py`) reads overrides. The root `install.py` does not read `~/.flowstate/overrides/` yet.
- Use a separate `--target`, not `$HOME`. The root `install.py` links `~/.claude/agents`, `~/.claude/skills` and `~/.agents/skills` back into this checkout. The framework installer refuses those paths as foreign files, and `--adopt` would write your override into the checkout.
- Example: `mkdir -p ~/.flowstate/overrides`, then `python packages/agent-framework/install.py install --profile framework-only --overrides-dir ~/.flowstate/overrides --target <dir>`.
- A file at `<overrides>/<path>` is copied to `<target>/<path>`. The tree mirrors the target, not the repo layout. An override replaces a repo file at the same path, so the override wins.
- Layout, mirroring the install target: `.claude/agents/<name>.md` for agents, `.claude/skills/<skill>/` and `.agents/skills/<skill>/` for skills, `.agents/references/` for references (the framework's own reference module installs under `.agents/references/domains/`).
- Overrides are copies, not links. A link inside the overrides directory is refused.
- `check` reports a modified override. `uninstall` removes the files it installed, restores a backup if it adopted one, and refuses a file you changed locally.
- Copying a hook only places the file. Register it in your own `settings.json`.
- Rerun the framework installer after you change an override. Installer options are in the [Agent Framework README](packages/agent-framework/README.md).

Name lint. The portability lint (`python shared/skills/flowstate/scripts/portability_lint.py --root <repo>`) can flag your personal names in the skills. It has no names by default, so none live in the repo. List yours in `~/.flowstate/lint-names.txt` (one per line) or in the `FLOWSTATE_LINT_NAMES` environment variable (comma separated). Matching is case-sensitive and whole-word. The file is read only on your machine.

Rules for contributors:

1. If a change is useful to everyone, make it generic and send it as a pull request.
2. If it names you, your projects, your hosts or your paths, put it in overrides or `config.json`.
3. Run `python scripts/leak_scan.py` before every commit (see Verify).

## Verify

Run `python scripts/leak_scan.py` before committing. It scans the working directory by default. To scan what you committed, run `python scripts/leak_scan.py --ref HEAD` (any commit works). It checks file names and contents for known personal identifiers, private repo and project names, personal checkout paths and local host URLs, and exits non-zero on a hit. The PR gate (`scripts/pr_gate.py`) and the **Platform** workflow run it on the proposed Git tree, and the PR check uses the base branch's rules. It permits the legacy ledger state `needs-david` and CLI flag `--david`. It does not inspect Git history or replace a dedicated secret scanner.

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
