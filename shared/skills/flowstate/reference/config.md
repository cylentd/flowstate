# Flowstate configuration

Run `python <skill-dir>/scripts/flowstate.py store-path` from the repository you are working in to see where Flowstate will read and write its ledger. This command does not create the store.

## Store precedence

1. `FLOWSTATE_DIR` is an explicit override. Use it to point a command at a different ledger.
2. `AGENT_CONDUCTOR_DIR` keeps existing launchers and scripts working when the new override is unset.
3. `store` in `~/.flowstate/config.json` can be `repo`, `~`, a home-relative path such as `~/team-ledger`, or an absolute path on the OS running Flowstate. Use `/var/flowstate` on POSIX, or `C:/flowstate` or a UNC share on Windows. Windows rejects `/flowstate` because it does not specify a drive or share. Flowstate resolves home the same way as the legacy ledger.
4. `~/.agent-conductor` is the fallback. Upgrading without a config or override keeps using the existing ledger; nothing is moved.

New installs will set `"store": "repo"`. In that mode Flowstate puts `.flowstate/` next to the Git common directory, usually at the main checkout root. Every linked worktree uses the same ledger. The first write adds a `.gitignore` containing `*` if none exists. If the current directory is outside a Git repository, the command exits with an error instead of choosing a different ledger.

## Orchestrator checkpoints

Orchestrator checkpoints identify the project by Git common directory so linked worktrees can resume the same checkpoint. Preparation records the bound keys and open asks. Transfer updates live routes under the write lock and preserves the authority chain and current work. [T3 Orchestrator rotation](../adapters/t3-coordinator.md#rotating-to-a-fresh-thread)

Existing ledgers may contain records from the retired landing window. The CLI leaves those records intact for reconciliation. Landing follows the repository's verified PR or direct push path.

## Worker routing

Run these commands from PowerShell using the installed Flowstate skill.

```powershell
python $HOME/.agents/skills/flowstate/scripts/flowstate.py routing-status
python $HOME/.agents/skills/flowstate/scripts/flowstate.py routing-set reserve
python $HOME/.agents/skills/flowstate/scripts/flowstate.py routing-set normal
```

The switch saves `worker_routing_mode` in `~/.flowstate/config.json` and preserves the other settings. A missing key means `normal`. An invalid value stops dispatch until the config is fixed. The mode is per user across ledger stores and applies to new attempts, including fixes and retries. Running workers can finish.

`install.allJobs` (boolean, default false) makes `install.ps1` register every scheduler job, personal ones included; the base default registers non-personal jobs only.

`worker_environment_id` (string, optional) in `~/.flowstate/config.json` names a linked remote T3 environment to default platform-agnostic workers onto when `t3_environment_read` reports `pressure: none`. `worker_environment_cap` (integer, optional) sets the parallel worker limit for that remote host. See [T3 workers](../adapters/t3-workers.md).

In a repository's `flowstate.json`, each entry under `scopes.<key>` may set an optional `persona` object with `name` (string) to show a display label alongside `<key>` in `flowstate greet` briefs (`<key> (<name>)`). Omitting `persona` falls back to `<key>`.

Check `routing-status` before each worker selection and again before dispatch if the mode may have changed. On a wake or handoff, the startup digest shows the mode at the time it was read. Use the regular routing policy in `normal`. In `reserve`, use these targets ahead of any custom routing document.

| Work | Reserve model |
|---|---|
| Scripted QA, lookups, bounded summaries and qualifying builds | Codex `gpt-6-luna` |
| Substantive nonvisual implementation, debugging and test writing | Codex `gpt-6.2-sol` |
| Visual design and implementation, including UI, 3D scenes and look tests | Latest Codex Astra |
| Art direction: spec, keyframe approval, ITERATE direction | Claude `claude-opus-5-5` as `art-director` |
| Taste review of captures | Claude `claude-opus-5-5` as `taste-reviewer` |
| Planning, independent test validation and review | Latest Codex Astra at Medium |
| User-authorized Fable design escalation | Claude `claude-fable-5-2` |

The newest Astra may build under `--kind design` or `--kind build`. An older Astra is refused.

For art direction, run `attempt-start --kind design --provider claude --model claude-opus-5-5`. The brief needs a line starting `Art direction: spec:`, `Art direction: keyframes:` or `Art direction: iterate:`. Dispatch the native `art-director` agent with `Worker attempt: ID` in the prompt, or T3 role `design`. Opus writes direction; the build goes to Astra.

The native `taste-reviewer` agent needs no receipt. It is read-only and writes its own taste receipt. Non-Claude Leads dispatch it as a delegated Opus review worker (`Role: taste-reviewer` on its own line in the task) following `~/.claude/agents/taste-reviewer.md` ([T3 delegated taste-reviewer](../adapters/t3-workers.md#delegated-taste-reviewer)).

Use `--kind build` for Luna builds. The saved brief must name the bounded change and an observable done condition on a line beginning with `Small build: docs-only:` or `Small build: trivial:`. A docs-only edit affects prose and has no effect on agent or product behavior. A trivial fix is local and has a deterministic check. Use Sol for changes to behavior across files or boundaries, changes that need diagnosis, and test-heavy work. Keep the usual checks and independent review.

Use the highest version of `gpt-*-astra` in the Codex catalog, with `gpt-6.3-astra` as the floor. Confirm the selected target and effort in the active dispatch catalog. Queue the stage when the target is unavailable. A Codex limit or HTTP 400 returns `no-target` from `attempt-fallback` in reserve. A legacy Claude attempt can switch once to the default for its reserve stage. Legacy builds switch to Sol. For any permitted retry, start a fresh attempt and apply the current mode. Existing workers can still check in and deliver from the verified checkout. Gemini stays on the Orchestrator route outside the explicit trials below.

In both modes, pair `attempt-start --kind design` with T3 role `design` for visual design and visual implementation. In normal mode, use Claude Sonnet or Opus, or Astra on OpenAI. Apply the [existing Fable escalation policy](../../../model-routing.md#vendor-selection-and-safeguards). Sol remains available for nonvisual implementation and testing. The CLI refuses a Sol design receipt, and the local Claude T3 hook refuses a Sol design dispatch. A design fallback to Codex selects Astra.

Before a reserve dispatch, create the receipt with `attempt-start` and put `Worker attempt: ID` on its own line in the task or prompt. For review or test validation, pass `--builder-attempt ID` for the verified author attempt on the same unit. Start a fresh Astra delegate with role `review` at Medium effort. Give it the requirements and evidence to inspect in its own context. Keep the normal independent gates in place even when the builder also used GPT.

### Fable grants

The registered live Orchestrator writes the grant. Leads request a grant for a specific item and a fresh attempt ID without spaces. [Escalation criteria](../../../model-routing.md#vendor-selection-and-safeguards)

```powershell
python $flow fable-grant ITEM ID --provider claude --model claude-fable-5-2
```

Start that exact attempt with `--provider claude --model claude-fable-5-2` and `--item ITEM` or a numeric `--task` matching the item. Starting the receipt consumes the grant. The legacy `--fable-approved` flag carries no authority. Reserve still permits one Fable design attempt per task.

Put `Worker attempt: ID` on its own line in the native Agent prompt or T3 delegate task. Native Agent accepts the exact `fable` alias or full model ID. T3 requires the exact full model ID on the `claudeAgent` provider instance. In reserve, use T3 role `design` or native type `designer`. The Claude hooks record one dispatch claim on the granted receipt.

On a host without those hooks, run `flowstate.py attempt-claim-fable ID` immediately before dispatch to the exact Claude target above. Exit zero permits one dispatch. Queue the stage if the claim fails. If dispatch fails after a claim, keep the receipt for review and request a new grant for any retry.

The guard catches mistakes. A deliberate forger can write the caller environment variable and ledger file.

### Single Neon trial for task 1182

Use the T3 Lead thread bound to the existing `1182-w1-status` checkout. The one-use trial applies to the U5 correction in `1182-u5-neon.md`. Verify the checkout is clean at `e6843feb17bee0e4bf49780459a073c0d0bf5e09`, routing is `reserve`, and the store resolves to `~/.agent-conductor`.

Before claiming, confirm included Neon quota and disabled paid overages through the account owner or the account view. Save the timestamp and evidence in the Lead's report. If either condition or the exact target is unconfirmed, leave the trial queued.

```powershell
$flow = "$HOME/.agents/skills/flowstate/scripts/flowstate.py"
$brief = "$HOME/.agent-land/briefs/1182-u5-neon.md"
python $flow routing-status
python $flow store-path
git branch --show-current
git rev-parse HEAD
git status --porcelain --untracked-files=all
$trial = @(
  '--task', '1182', '--scope', 'agent-config',
  '--stage', 'w1-u5-neon', '--kind', 'build',
  '--checkout', '.', '--brief', $brief,
  '--provider', 'antigravity', '--model', 'gemini-4-neon',
  '--thought-level', 'medium'
)
python $flow attempt-start 1182-u5-neon @trial
```

On a host without the dispatch hook, claim immediately before dispatch. A successful claim permits one launch. On a host with the hook, it claims during dispatch.

```powershell
$target = @(
  '--provider-instance', 'antigravity', '--model', 'gemini-4-neon',
  '--thought-level', 'medium'
)
python $flow attempt-claim-neon 1182-u5-neon @target
```

Use the [T3 dispatch instructions](../adapters/t3-workers.md#single-neon-trial) after reserving the attempt.

If the launch fails after the claim, close the attempt as failed. Report the timestamp, host error and dispatch or session ID if available. Keep the claim and leave U5 queued for the Lead's decision.

```powershell
python $flow attempt-close 1182-u5-neon failed
python $flow attempt-report 1182 --full
```

### Single Sol review of the Neon delivery

Reserve the independent review in the same `1182-w1-status` checkout that `1182-u5-neon` verified. The build receipt needs a dispatch claim and a delivery from its worker. The checkout must be clean at `3af5de21644ab1a644e6002a3681a1df22913977`, whose sole parent is `e6843feb17bee0e4bf49780459a073c0d0bf5e09`. Run in `reserve` with the store at `~/.agent-conductor`. Save a brief naming `1182-u5-neon-sol-review` and asking for the whole U5 diff, including the Neon correction.

```powershell
$flow = "$HOME/.agents/skills/flowstate/scripts/flowstate.py"
$brief = "$HOME/.agent-land/briefs/1182-u5-neon-sol-review.md"
$review = @(
  '--task', '1182', '--scope', 'agent-config',
  '--stage', 'w1-u5-neon-sol-review', '--kind', 'review',
  '--checkout', '.', '--brief', $brief, '--builder-attempt', '1182-u5-neon',
  '--provider', 'codex', '--model', 'gpt-6.2-sol', '--reasoning-effort', 'medium'
)
python $flow attempt-start 1182-u5-neon-sol-review @review
```

On a host with the dispatch hook, let the hook claim the receipt. On a hookless host, run this command from the same checkout immediately before dispatch. A successful claim permits one shared-checkout review launch. Both paths consume the same receipt.

```powershell
$target = @(
  '--provider-instance', 'codex', '--model', 'gpt-6.2-sol',
  '--reasoning-effort', 'medium', '--role', 'review'
)
python $flow attempt-claim-neon-review 1182-u5-neon-sol-review @target
```

Use the [T3 review instructions](../adapters/t3-workers.md#single-sol-review-of-the-neon-delivery) for the launch. If the claim fails, leave the review queued. If the launch fails after the claim, run `attempt-close 1182-u5-neon-sol-review failed` and keep the claim. The receipt has no automatic fallback or retry.

## Work checkpoints

Save the stage and expected preview with `set ID --checkpoint NAME --expected-preview PATH`. When the user authorizes resuming that checkpoint, record `set ID --resume-authorization granted`. Use `revoked` to park it. Give a replacement checkpoint a fresh name so the previous dispatch record stays available.

A dispatch before a grant parks the checkpoint, and a later grant reopens it for a fresh dispatch candidate if Flowstate recorded the missing grant as the only reason it was parked.

`greet --json` shows current checkpoints across the ledger. `brief --repo KEY --json` limits the same view to one scope. Both commands are read-only. A visible preview is `finished`. A missing preview is `unverified` until the host checks ownership. A Claude Stop can set `stop_observed` for the registered conductor's checkpoint while it stays `pending`.

Host adapters supply a current ownership lookup. A dispatch requires an authorized, stalled checkpoint. Once send intent is recorded, an interrupted dispatch stays in `reconcile` until the host confirms the matching dispatch ID.

## Configuration files

[config.schema.json](../config.schema.json) describes both files. The user config can also set `looks_url`, `link_url`, `routing_doc`, and `budget_doc`.

Set `looks_url` to the [Flowstate page](../adapters/flowstate-page.md) at `/flowstate/`. Set `link_url` if the user opens cards on a different host. Existing devserver links under `/looks/` redirect to the same path and query under `/flowstate/`.

Set `ask_age_hours` in `~/.flowstate/config.json` to a non-negative number (default `4`). `greet` marks unanswered asks older than that threshold, and `flowstate.py aged-questions --hours N` can override it for one run. Older ledger entries without `asked_at` use `updated`.
If `ask_age_hours` is invalid, `greet` warns on stderr and uses the default.

The opt-in prompt hook runs only in registered T3 Orchestrator threads; on plain hosts use `greet` or `aged-questions`.

At the repository root, `flowstate.json` describes `scopes` and an `adapters` list. Use keyed scope objects with repo-relative `vision` and `todo` paths, `paths` and optional `exclude` globs, and a `title`. This file does not select the ledger store.

An optional `domains` list (for example `["game"]`) names domain packs in `lead/reference/domains/`. The Lead adds each pack's evidence rows, brief lines and review traps to [proof by change type](../../lead/reference/proof.md) when it writes a Story.

## Key aliases and rekey

The ledger holds top-level `aliases` from old keys to canonical keys. An old key finds the same items and registration. `flowstate.py rekey --from OLD --to NEW [--path P] [--dry-run]` moves the items, registration, Orchestrator binding, wake files and inbox to the new key and records the alias. `--dry-run` prints counts without writing. `rekey --from NEW --to OLD` reverses the move and retires the alias.

The ledger stores Orchestrator report bindings by canonical scope in `coordinator_bindings`. When an older registration holds the binding, the next rotation records it at scope level. The predecessor chain records landing authority separately.
