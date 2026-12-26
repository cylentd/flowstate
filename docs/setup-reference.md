# Setup reference

What the full install does to your machine, and where your own settings go. To get started, use
the [README](../README.md).

## What the installer changes

`python install.py` sets up your whole user account, not one repo. The first time you run it in a
terminal, it asks about each [optional part](#optional-parts), lists what will change, and asks once
more before it changes anything. When a script or an agent runs it, it asks nothing and leaves the
optional parts out.

For a trial run, give it an empty folder: `python install.py --user-home <folder> --repo .` installs
there instead, with no background jobs.

### Every install

| Where | What it does | If you already have one |
|---|---|---|
| `~/.claude/`: `skills`, `hooks`, `docs`, `agents` | Links each folder to your checkout | Stops and changes nothing |
| `~/.agents/`: `skills`, `hooks`, `scripts`, `references`, `testsched` | Links each folder to your checkout | Stops and changes nothing |
| `~/.claude/settings.json` | Adds [a few settings](#claude-code-settings-it-adds), plus hooks and [permission rules](#what-claude-code-will-refuse) | Keeps every value you set and adds the rest |
| `~/.claude/statusline.py` | Adds a status line | Keeps yours |
| Global Git config | Adds `git land`, `git work`, and `git timelog`, and an [ignore file](#ignore-files) | Keeps yours and tells you |
| Environment variables | Adds the checkout's `bin` folder to your `PATH` and sets `AGENT_BROWSER_IDLE_TIMEOUT_MS`. On macOS and Linux both go in a marked block in your login profile | Keeps the rest of your `PATH`. On Windows it keeps your timeout too |
| `~/.flowstate/` | Creates `config.json`, `gitignore`, a record of the Claude Code settings it added, and a copy of your settings from before | Keeps your `config.json` |
| `.claude/` in the checkout | Adds local settings for sessions you start there, and a second worktree, `wake-home`, where background Leads run | Changes the keys it needs and keeps the rest |

Folder links are junctions on Windows and symlinks on macOS and Linux. If a step fails while the
installer is writing files, it puts them back.

### Optional parts

| Name | What it adds |
|---|---|
| `rules` | [House rules](#house-rules): the author's working rules for Claude Code and Codex |
| `git-hooks` | [Git hooks](#git-hooks-in-every-repo) that protect `main` in every repo |
| `jobs` | [Background jobs](#background-jobs) on Windows and macOS |

To change your mind later, name every part you want. The installer takes the others out:

```bash
python install.py --extras rules,jobs
```

`--extras all` and `--extras none` work too. Later installs keep your choice. An install from before
these parts were optional keeps all three until you choose.

### House rules

These are the author's own working rules. They load into every Claude Code and Codex session, in every
project.

| Where | What it does | If you already have one |
|---|---|---|
| `~/.claude/rules` | Links the folder to your checkout | Stops and changes nothing |
| `~/.claude/CLAUDE.md` | Adds a stub that imports `claude/CLAUDE.md` | Stops and shows the line to add |
| `~/Projects/CLAUDE.md` and `~/Projects/AGENTS.md` | Adds stubs if `~/Projects` exists | Stops and shows the line to add |
| `~/.codex/AGENTS.md` | Writes the rules for Codex | Replaces it and keeps a copy |
| `~/.codex/config.toml` | Turns off Codex's own subagents and sets `project_doc_max_bytes` to 65536 | Changes those three keys and keeps a copy |
| `~/.codex/rules/suite-guard.rules` | Stops Codex from running full test suites | Replaces it and keeps a copy |

Each copy sits next to the original and ends in `.before-flowstate`. Every install and update writes
`~/.codex/AGENTS.md` again, so keep your own Codex rules in a project's `AGENTS.md`.

Hooks also stop Claude from:

- chaining shell commands with `&&`, `;`, or `|`, or redirecting output to a file
- running a full test suite, such as `npm test` or `pytest` with no file named
- starting its own web server with `python -m http.server` or `npx serve`
- starting a general-purpose subagent without naming a model
- saving a table, a code block, or a long note to its memory

On Windows the installer also prints `ADVISORY` lines. They're the author's own advice about a firewall rule and
new npm and bun releases, and you can ignore them.

### Git hooks in every repo

- Commits straight to `main` or `master` are refused. In a repo that only has `main`, run
  `git commit --no-verify` yourself.
- Pushes to GitHub that delete or rewind `main` are refused. So are direct pushes to `main` in a repo
  that has its own `scripts/land.py` or `scripts/land.ps1`.
- Hooks in a repo's own `.git/hooks` folder stop running, because `core.hooksPath` takes its place.
  A repo that sets its own `core.hooksPath` isn't affected.

If you already set `core.hooksPath` for all your repos, the installer keeps yours and tells you.

### Background jobs

Windows gets these ten jobs. macOS gets only `devserver` and `worktree-sweep`, and Linux gets none.

| Job | Runs | What it does |
|---|---|---|
| `worktree-sweep` | Hourly | Removes idle agent worktrees, such as those in `<repo>/.claude/worktrees`, from repos in `~/Projects` and `~/Github` that have a Flowstate ledger. Clean ones go after 6 hours. Ones with uncommitted work go after 24, saved to a `wip/` branch first. Branches stay, and so does any worktree that is locked or in use |
| `memory-watchdog` | Every 5 minutes | Stops ComfyUI and headless Chrome when memory use passes 90%. Warns on Discord at 85% if you've set up a webhook |
| `live-checkout-sync` | Hourly | Updates your Flowstate checkout to the newest `main` if it has no uncommitted changes |
| `devserver` | Every 5 minutes | Keeps one local web server running on 127.0.0.1, port 8000 |
| `guard-watch` | Every 15 minutes | Shows a box when a new SSH key, startup item, scheduled task, or SSH server appears |
| `agent-jobs-dashboard` | Every 15 minutes | Rebuilds the local status page, `~/.agent-jobs/dashboard.html` |
| `coordinator-idle-wake` | Every 20 minutes | Logs ledger items that are waiting on someone. Sends nothing |
| `full-regression` | Daily at 1 AM | Runs all of Flowstate's own tests |
| `job-doctor` | Daily at 9:30 AM | Runs a failed job again |
| `weekly-review-rollup` | Mondays at 9:15 AM | Counts failed reviews and proposes one fix for the most common reason |

Jobs update themselves. Each one runs from `~/.agent-config-code`, a copy of Flowstate that moves to
the newest `main` on `origin` before every run.

To turn a job off:

1. On Windows, disable it in Task Scheduler. On macOS, run
   `launchctl bootout gui/$UID/flowstate.<job>` and delete
   `~/Library/LaunchAgents/flowstate.<job>.plist`. The server `devserver` started keeps running until
   you stop it or restart the Mac.
2. Add its name to `install.preserveDisabledJobs` in `~/.flowstate/config.json`, so the next install
   leaves it off.

Without `live-checkout-sync`, update Flowstate yourself: run `git pull` in the checkout, then
`python install.py`.

### If you already have your own files

1. A folder such as `~/.claude/skills`: rename it, for example to `skills-old`, because the installer links
   the whole folder. Claude Code won't load the renamed one, so move what you still want into a project's own
   `.claude/` folder. If your `settings.json` runs hooks from `~/.claude/hooks`, update those paths.
2. `~/.claude/CLAUDE.md`, if you want the house rules: add the line `@~/Projects/<checkout>/claude/CLAUDE.md`
   to it, where `<checkout>` is the folder you cloned into. The installer keeps the rest of your file.
3. Run `python install.py` again.

### Claude Code settings it adds

| Setting | What it does |
|---|---|
| `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH: "1"` | Stops subagents from starting their own subagents |
| `pluginConfigs` | Loads a project's `AGENTS.md` even when there's also a `CLAUDE.md` |
| `skillOverrides` | Lists some of Flowstate's skills by name only, and turns off Anthropic's versions of five it includes, such as `pdf` |
| `statusLine` | Shows the status line |

To change one, set your own value in `~/.claude/settings.json`, before or after you install. The
installer keeps it. [claude/settings.json](../claude/settings.json) has the full list.

Older versions also turned on Remote Control and two third-party plugins, and set a default model. If you
have an older install, the next one names those settings and leaves them for you to keep or delete.

### What Claude Code will refuse

Every install adds permission rules that stop Claude, in every project, from:

- deleting folders recursively
- force pushing, or using `--no-verify`
- reading `.env` files, or your AWS and Claude credentials

To drop one, delete it from `claude/settings.json` in your checkout and install again. If you only delete
it from `~/.claude/settings.json`, the next install adds it back.

Hooks also stop subagents from pushing, landing, or starting other agents, and stop Claude from opening
another `agent-browser` session when memory is short. The [house rules](#house-rules) add more, and
Flowstate's own Leads and workers have [limits of their own](../claude/docs/reference/enforcement-hooks.md).

Common read commands, web searches, and `git land` run without asking.

### Installer options

| Option | What it does |
|---|---|
| `--check` | Reports what is missing or out of date. Changes nothing |
| `--extras <parts>` | Sets which [optional parts](#optional-parts) you have: `all`, `none`, or names with commas between them |
| `--uninstall` | [Takes Flowstate out](#uninstall) |
| `--user-home <folder>` | Installs into that folder, with no background jobs or registry changes |
| `--repo <folder>` | Uses another checkout for this run |
| `--gitignore-template <repo>` | Adds Flowstate's ignore lines to that repo's `.gitignore`. It never removes or reorders lines |
| `--upgrade-from <folder>` and `--rollback` | Move from an older checkout, and undo that move |

`python install.py --help` lists the rest. On Windows, `install.ps1` takes the same options in PowerShell
style, such as `-Check` and `-UserHome`. It doesn't have `--gitignore-template`.

To keep the checkout outside `~/Projects`, set the `FLOWSTATE_HOME` environment variable to its path
before you install, and leave it set. The background jobs read it too. `git land` doesn't, so it prints a
warning and skips the check that stops a stale branch from undoing newer work on `main`.

### Ignore files

The installer copies `git/ignore` (worktrees, scratch files, local settings) to
`~/.flowstate/gitignore`. It points Git's `core.excludesFile` there only if you have none. If you
already have one, it prints the command that adds these lines to it.

### Uninstall

`python install.py --uninstall` lists what it will take out and asks before it does. It removes the links,
stubs, Git commands, Git hooks, environment variables, and background jobs. It also removes the settings it
added to Claude Code, and puts back the Codex files it replaced. Values you set yourself stay.

Your checkout, `~/.flowstate`, and the folders where jobs and tools keep records stay on disk. The installer
lists them so you can delete the ones you don't want. If the background jobs started the local web server, it runs
until you restart the computer.

If you renamed a folder to make room, you can rename it back. Older versions kept no copy of your Codex
files, so after one of those there's nothing to put back.

## Providers

By default a different provider reviews each change: what Claude builds goes to Codex or Gemini. Those
reviews run through [T3 Code](../shared/skills/flowstate/adapters/t3.md), an app that can start
workers from several providers.

On plain Claude Code every worker and reviewer is Claude. Landing a change that way hasn't been proven
end to end yet. It's on the to-do list as "Single-provider mode".

[Model routing](../shared/model-routing.md) lists which model does each stage, and what changes when a
provider runs out of capacity.

## Roles

You talk to the **Orchestrator**, which used to be called the Coordinator. For one deliverable it also
acts as the **Lead**. For several independent ones it hands each to its own Lead and gives you one status.
[ROSTER.md](../ROSTER.md) lists every role and specialist agent.

## Your private settings

Flowstate is a public repo, so nothing personal goes in it. Keep your own settings in `~/.flowstate/`,
which is outside the checkout and never committed.

| Where | What it holds |
|---|---|
| `~/.flowstate/config.json` | Settings for this machine. The common ones are below |
| `~/.flowstate/overrides/` | Your own agents, skills, references, scripts, or hooks. Create the folder yourself |
| `~/.flowstate/lint-names.txt` | Optional. Personal names to flag, one per line |

Common `config.json` keys. There are more in the
[configuration reference](../shared/skills/flowstate/reference/config.md) and the
[schema](../shared/skills/flowstate/config.schema.json).

| Key | What it sets |
|---|---|
| `store` | Where the ledger lives: `repo`, an absolute path, or a `~/` path |
| `link_url`, `looks_url` | Address of the Looks page. `link_url` wins |
| `routing_doc`, `budget_doc` | Paths to your own routing and budget notes |
| `install.extras` | The [optional parts](#optional-parts) you chose. Change them with `--extras`. If this key goes missing, the next install adds all three |
| `install.allJobs` | `true` registers every job in `scripts/jobs.ps1`, the same as `--all-jobs` |
| `install.preserveDisabledJobs` | Names of jobs to leave turned off |
| `launch` | `domain`, `vercel_team`, `cloudflare_zone`, and `showcase` for the `launch-game` skill |

### Overrides

Only the Agent Framework installer reads `~/.flowstate/overrides/`. The full installer doesn't yet.

```bash
python packages/agent-framework/install.py install --profile framework-only --overrides-dir ~/.flowstate/overrides --target <folder>
```

- After a full install, use a separate `--target`, not your home folder. The full install links
  `~/.claude/agents`, `~/.claude/skills`, and `~/.agents/skills` to the checkout, so the framework installer
  refuses to write there. `--adopt` would write your override into the checkout.
- `<overrides>/<path>` is copied to `<target>/<path>`, and wins over a Flowstate file at the same path.
  So agents go in `.claude/agents/<name>.md`, skills in both `.claude/skills/<skill>/` and
  `.agents/skills/<skill>/`, and references in `.agents/references/`.
- Overrides are copies. Rerun the installer after you change one. Links inside the folder are refused.
- `check` reports an override that changed. `uninstall` removes what it installed, restores backups, and
  refuses a file you edited.
- A copied hook does nothing until you register it in your own `settings.json`.

The [Agent Framework README](../packages/agent-framework/README.md) lists the installer's options.

### Name lint

`python shared/skills/flowstate/scripts/portability_lint.py --root <repo>` flags your personal names in
the skills. It starts with no names. List yours in `~/.flowstate/lint-names.txt`, or comma-separated in the
`FLOWSTATE_LINT_NAMES` environment variable. It matches whole words and is case-sensitive.

## Landing and delivery numbers

[Landing](../shared/landing.md) covers how a reviewed change reaches `main`. Each repo sets its own required
checks. `git land` doesn't queue: if someone else lands first, it stops and you rebase. The
[test scheduler](../testsched/SPEC.md) has its own land commands, `ts.py land` and `ts.py batch-land`, which take
turns through a queue.

- `git timelog` shows how old branches were when they landed, per repo and kind.
- `git timelog --runs` shows median and p90 seconds, failed and killed counts, and the slowest stage.
- The [delivery metrics command](../scripts/delivery_metrics.py) covers a UTC date range you pick. It reports
  landed changes, failed and interrupted attempts, and time spent with failing checks on the default branch.

Each `git land` adds a line to `~/.agent-timelog/lands.jsonl` with the branch's age and size. Timed
attempts add `result`, elapsed seconds, and stage durations. A `Kind: <word>` commit trailer overrides the
inferred kind (`code`, `docs`, `tests`).

Flowstate's own lands also log each test suite under `suites`, with `wall_s` in seconds and up to ten
`[seconds, "phase test_id"]` pairs under `slowest`. Strings over 96 characters are cut and end with `...`.
A suite that runs twice in one land keeps its slowest run. Failed and killed lands keep the durations
only, as `[seconds]`, with no phase or test ID.

## Repo layout

```
install.py              full installer; install.ps1 wraps it on Windows
shared/                 files every tool reads
  instructions.md       global rules, imported by claude/CLAUDE.md
  hooks/                -> ~/.agents/hooks
  scripts/              -> ~/.agents/scripts
  skills/               -> ~/.claude/skills and ~/.agents/skills
claude/                 Claude Code only
  CLAUDE.md             Claude-specific rules, imported by the ~/.claude/CLAUDE.md stub
  agents/               -> ~/.claude/agents
  hooks/                -> ~/.claude/hooks
  rules/                -> ~/.claude/rules
  docs/                 -> ~/.claude/docs
  settings.json         template for ~/.claude/settings.json
  statusline.py         template for ~/.claude/statusline.py
codex/                  Codex-only rules, joined with shared/instructions.md
bin/                    claude-lead and claude-conductor, launchers on your PATH
git-hooks/              global commit and push hooks
packages/agent-framework/  standalone standards, skills, and board tools
scripts/                landing, background jobs, checks, and platform helpers
testsched/              test scheduler -> ~/.agents/testsched
examples/               practice projects
```

Edit files in the checkout. `~/.claude` and `~/.agents` only link back to it.

## Contributing

1. If a change helps everyone, keep it generic and open a pull request.
2. If it names you, your projects, your hosts, or your paths, put it in `~/.flowstate/` instead.
3. Run the leak scan before every commit.

```bash
python scripts/leak_scan.py
python install.py --check
python shared/hooks/test_compound_check.py
```

`leak_scan.py` checks file names and contents for known personal identifiers, private repo and project
names, personal checkout paths, and local host URLs. It exits non-zero on a hit. Add `--ref HEAD` to scan
what you committed. It allows the old ledger state `needs-david` and the `--david` flag. It doesn't read Git
history or replace a secret scanner.

The PR gate (`scripts/pr_gate.py`) and the **Platform** workflow run the scan on the proposed Git tree. The
PR check uses the base branch's rules.

The **Platform** workflow tests each pull request from this repo on Ubuntu. Every night it also runs an install,
a land, an uninstall, and every test suite on a self-hosted Mac and on GitHub's Ubuntu, Windows and macOS runners, in a
temporary home with a local Git remote. Each runner uploads its own logs, suite reports, and skip reasons.

## Gotchas

- Claude Code writes to `~/.claude/settings.json` itself. After you change hooks or permissions there, run
  `python install.py --capture` to save them to the checkout. It leaves out settings of your own, such as
  your default model.
- To see whether the house rules loaded, run `/context` in Claude Code. `~/.claude/CLAUDE.md` and `claude/CLAUDE.md`
  should both be under Memory files.
- `~/.claude/CLAUDE.md` is a stub with an import, not a link, because Claude Code skips a linked one in Cowork
  desktop sessions.

## Move a branch to the Mac

From the repository root on the PC, review all outgoing commits for secrets, including deleted files.
Run `python scripts/mac_branch.py send BRANCH`. It bundles commits beyond `origin/main` and
checks the private HTTPS host from `link_url` in `~/.flowstate/config.json` against the shared
`mac-branches` mount. The bundle stays available at its URL after receipt. The next successful
send for that branch replaces it. Each successful send also removes bundles over a day old.

On the Mac, run the printed `python3 scripts/mac_branch.py receive URL BRANCH SHA` from the
repository root with the base commits available. It verifies the bundle and full commit ID,
then creates or fast-forwards the branch. Switch away from the destination branch before updating it.
