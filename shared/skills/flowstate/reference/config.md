# Flowstate configuration

Run `python <skill-dir>/scripts/flowstate.py store-path` from the repository you are working in to see where Flowstate will read and write its ledger. This command does not create the store.

## Store precedence

1. `FLOWSTATE_DIR` is an explicit override. Use it to point a command at a different ledger.
2. `AGENT_CONDUCTOR_DIR` keeps existing launchers and scripts working when the new override is unset.
3. `store` in `~/.flowstate/config.json` can be `repo`, `~`, a home-relative path such as `~/team-ledger`, or an absolute path on the OS running Flowstate. Use `/var/flowstate` on POSIX, or `C:/flowstate` or a UNC share on Windows. Windows rejects `/flowstate` because it does not specify a drive or share. Flowstate resolves home the same way as the legacy ledger.
4. `~/.agent-conductor` is the fallback. Upgrading without a config or override keeps using the existing ledger; nothing is moved.

New installs will set `"store": "repo"`. In that mode Flowstate puts `.flowstate/` next to the Git common directory, usually at the main checkout root. Every linked worktree uses the same ledger. The first write adds a `.gitignore` containing `*` if none exists. If the current directory is outside a Git repository, the command exits with an error instead of choosing a different ledger.

## Staging and production

Before enabling autonomous staging, verify that no workflow can promote staging to production without Owner approval for the exact commit. If isolation is unknown, leave staging unconfigured. A missing policy blocks deployment.

In `~/.flowstate/config.json`, key the `landing` object by the project's resolved Git common directory (use the platform's normalized case). Each project can have `staging` and `production` objects. Give each a distinct `target` and an absolute `evidence_dir` outside the repository and all candidate checkouts. Set `isolated` to true and `auto_promotes` to false on staging only after verifying the workflows. Keep the policy and evidence under trusted operator and gate control.

The project's gate runner writes `<evidence_dir>/<action>/<candidate>.json` with the project identity in `project`, the canonical scope in `repo`, and the exact `action`, `target` and full commit SHA in `candidate`. Without one, the Lead that ran the gates records it, with real results only. Set `review`, `ci` and `qa` to `"pass"` only when their checks pass. Include applicable taste review in QA.

The deployment adapter runs `flowstate.py landing-authority --repo SCOPE --action staging --target TARGET --candidate SHA` from the project with its configured store immediately before deploying. For production, use `--action production --item ID` with an approved `prod-release` ask for that scope, project and SHA. Stop on any failure. Deploy only the target and commit returned by the check. The command reads evidence and grants no permission to skip the project's gates. It cannot stop a separate workflow from pushing to production.

## Ledger lifecycle and ongoing maintenance

Agents never read `ledger.json` directly into context—they query compact text views (`brief`, `list`, `digest`, `greet`, `questions`). On disk, Python parses the store with CPython's C `json` module across three files:

- **`ledger.json` (hot operational state):** open and recent items, active conductor/Orchestrator registrations, and recent worker attempts. Dead `git_metadata` baselines are pruned automatically whenever an attempt closes non-`accepted`, closes on a non-builder kind, or belongs to a `landed`/`dropped` item.
- **`ledger.index.json` (fast hook sidecar):** written atomically once `ledger.json` reaches 64 KB (or on `compact-ledger`), keyed to `(ledger_size, ledger_mtime_ns)` with only `conductors`, `coordinators`, `executives`, `coordinator_bindings`, `settled`, and `aliases` so per-tool hooks parse in ~1 ms instead of scanning attempts/items.
- **`ledger.archive.jsonl` (cold append-only history):** `flowstate.py compact-ledger --archive-days 14` (also invoked automatically by `scripts/ops_watchdog.py`) moves closed attempts whose worktrees no longer exist, non-live `settled` thread tombstones, and finished rotation checkpoints older than 14 days into deduplicated JSONL lines. Pass `--include-archive` to `attempt-report` when auditing historical tasks.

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

The mode is the user's decision. From their own terminal, run the command as shown. A T3 thread the user talks to also passes `--owner-quote "their exact words" --message <host message id>`. Launched Leads, and Orchestrators that report to an Executive Assistant, may not change it.

#### Copy the routing setting to a worker host

The setting is `worker_routing_mode` and the local `~/.flowstate/routing.json`. On the primary machine, save the output of `flowstate.py routing-export` to a file and give the host that file. On the host:

```
python flowstate.py routing-diff export.json
python flowstate.py routing-copy export.json
```

`routing-diff` exits 1 and names what differs. `routing-copy` makes the host match and keeps each replaced file as `routing.json.previous.N`, the highest N being the newest. Both refuse an export more than an hour old, so export again. The copy is exact and does not check the policy, so a policy that fails on the host also fails on the primary. A delegated worker may compare but not copy. `shared/routing.json` comes with the checkout, so update the checkout when that differs.

Registered T3 workers need an open attempt, a numeric ledger item and the [check-in command in the final task](../../lead/attempt-receipts.md#final-t3-worker-request) even under stateless model routing. The verified routing receipt below adds target checks.

For verified T3 worker dispatch, save the proposed delegation tool input as JSON and pass it to `attempt-start --dispatch-request FILE`. Put `Worker attempt: ID` on its own line in the task. Set the provider instance, model, effort and `target.environmentId` explicitly. On the start receipt, pass the model and provider, `--reasoning-effort` (or Gemini's `--thought-level`), and `--worker-host` (or `--remote-environment` for a remote assignment). The dispatch hook compares the actual request with the start receipt and reads the effective `routing.json` again before allowing the call.

Set `require_receipt` to `true` in a routing mode to require a dispatch request at `attempt-start` and a verified receipt at dispatch. A provider rule with `hosts` or `reasoningEffort` also requires verified receipts for the mode. Set the exact `target.options.reasoningEffort` option when the provider rule specifies it. The local `~/.flowstate/routing.json` takes precedence over the shared file.

A recorded `attempt-fallback` switch can authorize one new attempt for the same stage. Include `Fallback: ID` in the request. The hook checks that the switch still authorizes the target at dispatch. An item in `needs-david` blocks verified starts and dispatches.

`install.extras` (array of `rules`, `git-hooks` and `jobs`) records which [optional parts](../../../../docs/setup-reference.md#optional-parts) this machine has. Set it with `python install.py --extras <parts>`. An install from before the choice has no such key and keeps all three.

`install.allJobs` (boolean, default false) includes personal jobs when registering Windows tasks. To keep selected tasks disabled, list their exact names in `install.preserveDisabledJobs` in the same config file. This setting applies even with `--all-jobs`. Both install and `--check` verify that each listed task exists and is disabled. If any listed task is missing or enabled, the installer stops before changing scheduled tasks. To resume normal registration, remove its name from the list. On macOS the list applies to the jobs launchd runs ([scheduled jobs](../../../../claude/docs/reference/scheduled-jobs.md#macos)): a listed job must not be loaded.

`worktree_holds` (`ledger` or `t3-threads`, default `ledger`) names what keeps a worktree from the hourly sweep. Use `t3-threads` on a worker whose ledger is on another machine. The sweep then keeps worktrees with an open, pinned or recently active T3 thread. It stops without changes if it cannot read the T3 state.

`worker_environments` (array, optional) in `~/.flowstate/config.json` lists the machines that run workers, the ledger's own included. Each entry has an `id` (its T3 environment ID, which no other entry may repeat) and optional `label`, `os`, `arch`, `cap`, `priority`, `enabled`, `roles`, `tags`, `local` and `min_memory_gb`:

- `local` (true or false, default false) is true for the ledger's own machine. Only one entry may set it to true.
- `cap` is the most workers the machine runs at once, across all projects. `attempt-start` and `attempt-remote-assign` exit 2 when the target machine is at its cap, and `attempt-start` checks that before it reads the brief. An attempt holds its slot until it is delivered or closed, for at most `SLOT_HOLD_HOURS` (4). A start without `--remote-environment` takes a slot on the `local` machine, and `attempt-remote-assign` then moves it. A machine without an entry has no limit.
- `min_memory_gb` (a number of at least 0, default 0) is the available memory a machine needs before `select-worker-host` sends it another worker, in the unit `t3_environment_read` reports.

An entry that breaks one of these rules, or whose `cap` is not a positive integer, is a config error that names the key. `attempt-start` reads every entry, so one bad entry, even for another machine, makes every start exit 2 until it is fixed.

Run `flowstate.py worker-hosts` to see each machine's held slots and why it would be skipped. A machine with no reason to skip it shows `ready` when `--reads-json` gives its CPU use, and `no-reading` when it does not (`select-worker-host` without `--reads-json` can still pick it). Run `flowstate.py select-worker-host` to pick the least-loaded machine with room: the lowest `priority` number, then the machine farthest from its nearest limit, then the lowest CPU, then the most available memory, then the earliest entry in the list. A machine's distance from its nearest limit is judged by the larger of two fractions: held slots over `cap`, and CPU over `MAX_HOST_CPU_PERCENT`; the smaller wins. Fractions within `LOAD_TIE_TOLERANCE` of each other tie, so rounding noise in a reading decides nothing. It skips a machine at 90% CPU or more (`MAX_HOST_CPU_PERCENT`), or with any dimension of `machine.pressure` other than `"none"`. It prints `local` for the ledger's own machine. When no machine qualifies, it prints `queue` if the pool has a `local` entry; a pool of remote machines only falls back to `local`. With `--json`, a `queue` answer also has `reasons`: why each machine was skipped, keyed by machine ID, since two machines may share a label.

The legacy single-host keys `worker_environment_id` (string) and `worker_environment_cap` (integer) remain supported and add one remote machine to the pool. Its cap is enforced like any other, and it is the default for entries without a `cap`. If the pool already lists that machine, the pool entry wins.

For SSH land-suite offload (`~/.flowstate/remote-tests.json`), set `"hosts"` to an ordered array of SSH targets (or comma-separated `LAND_REMOTE_HOST`) for automatic failover on SSH transport errors. See [T3 workers](../adapters/t3-workers.md).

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

### Plan routing

`routing-set plans` routes by how much of each subscription plan is left (Owner, 2026-12-23). `modes.plans` in `~/.flowstate/routing.json`, or `shared/routing.json` when that file is absent, lists ranked routes per job. Routes in one rank are equally good, and the Lead picks by task.

| Plan state | When | Effect |
|---|---|---|
| ok | Above `taper_percent`, or no reading | Takes its best jobs |
| low | At or below `taper_percent`, on any plan size | Keeps `taper_jobs` only (`review`, `opinion`); takes others when no healthy plan can |
| paced | Gemini has used a share of its estimated budget more than 10 percentage points above the elapsed share | Skip until the elapsed share catches up |
| out | Nothing left, or a usage-limit error | Skipped until its reset |

```powershell
python $flow route build
python $flow route review --builder codex
python $flow plan-set claude out --until 2026-12-24T09:00
python $flow plan-set claude ok --left 40 --until 2026-12-27T16:00
```

`route` prints the routes to use now, then each plan. A plan with a `usage` reader gets its quota from disk (see below). Use `plan-set` to record a manual limit. A mark ends at `--until`, or after five hours without it. A longer low mark returns when a shorter outage ends. A Lead may mark a plan low or out. Only the user's own session, an Orchestrator or the Executive Assistant may set `ok`, or loosen or shorten a mark. On a usage limit, `attempt-fallback` marks the plan out until its quota resets, or for five hours when the plan has no reading or its reading is above `taper_percent`. It names the next plan, once per attempt and once per plan for each stage. Workers cannot run it.

**Gemini.** Supply `--thought-level medium` at attempt start and `target.options.thought_level` set to `medium` on dispatch. A Gemini quota message with a countdown sets the reset time. It can shorten an automatic estimate. Manual and unlabelled marks retain their deadlines.

Gemini reads Antigravity automatically. The latest exhausted five-hour window supplies one budget sample (`n=1`), even if several workers hit the limit. The estimate counts input, cache and output tokens. After a reset, the first response starts the next estimated window. A manual `ok` overrides estimates until it expires. Provider countdowns still apply. Calibration older than seven days, missing calibration or unreadable data gives `usage unknown` and permits dispatch subject to saved marks.

By default the estimate covers local transcripts only. For machines verified to share an account and time zone, mount the other machine's Antigravity data and set `FLOWSTATE_GEMINI_PEERS` to its ACP directory. Separate multiple directories with the platform path separator. Each source must contain a single profile.

**Usage readings.** For the following readers, set `"usage"` on the plan in the active routing file.

| Reader | Source | No reading when |
|---|---|---|
| `codex` | Codex session logs | No report, or every window has reset |
| `claude` | Weekly usage in the `cachedUsageUtilization` block of `~/.claude.json` | Missing or malformed, reset passed, or fetched over 5 hours ago |

The Claude cache is undocumented and may change. A plan with a reader, no reading and no mark shows `ok no usage reading` and routes as ok. A hand-set `ok` overrides a low reading, not an empty one.

**Worker mix.** The rolling target is Claude 40, Codex 40, Gemini 20. It is not a gate or a limit. Astra and Claude Opus are the two main choices for demanding work, shared about evenly, with Opus taking the hardest pieces. For a routine build, Claude Sonnet and Codex Astra come first together, then Gemini Neon. Hard builds, hard root causes and architecture use `route hard`: Claude Opus and Codex Astra together. A `~/.flowstate/routing.json` without a `hard` job gets the build routes there. `route hard` also gives the build routes when its only choices are low plans, and a fallback after a limit routes as a build, so run `route hard` again to keep a hard unit on Opus or Astra. The cloud takes Claude reviews first, which raises Claude's share; to rebalance, send a review to the other vendor's route instead. For a lookup, Gemini Carbon comes first, then Claude Haiku and Codex Luna together. The cloud does not depend on the build rank: for a nonvisual build, a Lead first asks `select-worker-host --cloud-eligible build`, and takes `route build` only when the answer is not `cloud`. Checklist QA goes to Gemini Neon first. It has no route job, so `route` does not name it. A `~/.flowstate/routing.json` replaces the tracked ranks.

**Reviews.** Claude Opus, Codex Astra and Gemini Neon (Medium) share one rank. The builder's vendor is skipped, so the other two can take the review. A nonvisual review is offered to the cloud whenever Claude may take it: its plan is ok and Claude did not build the work. Risky reviews and second opinions go to Codex. A risky review covers security, saved data, release, or a unit that already failed review. A corrective review stays with the reviewer that raised the findings, if available. Skip the builder's own plan. Codex builds stay off while it is marked low.

**Second opinion.** When Claude is stuck or unsure (a fix failed twice, an unclear root cause, a design with real tradeoffs), it may ask for one Codex opinion. It is advisory and never a required step: the owning Lead decides, and that thread is not the independent reviewer of the same work. Mark the delegation with a task line starting `Advisory opinion:` followed by the question, say in the task that it is read only, and use role `research` or `general` with `codex/gpt-6.3-astra` at `reasoningEffort` `medium`. That is the `opinion` job, which a low Codex plan still takes; `route opinion` names the route, with Claude Opus as the fallback. A `~/.flowstate/routing.json` needs `opinion` in both `modes.plans.jobs` and `taper_jobs`.

**Claude credits.** A second provider instance, `claudeCredits`, can have its own plan, `claude-credits`, in `~/.flowstate/routing.json`. It is the same builder as `claude`, so neither reviews the other's work. On `Credit balance is too low`, first check that the provider sets `CLAUDE_CODE_ENTRYPOINT=sdk-ts` and `CLAUDE_AGENT_SDK_CLIENT_APP=t3-code`: without either it returns that text. `attempt-fallback` marks only `claude-credits` out for one day, then the plan is tried again, because nothing names the renewal date. A repeat error marks it out for another day. Run `plan-set claude-credits ok` to reopen it sooner.

The hooks refuse a plan that is out, a low plan on a job another plan can take, an unnamed model, a worker that starts agents, a broken `plans.json` and Fable without a grant. Any other route gets a note naming the preferred one. They check worker dispatches only, so run `route lead` before launching a Lead.

### Fable grants

The registered live Orchestrator writes the grant. Leads request a grant for a specific item and a fresh attempt ID without spaces. [Escalation criteria](../../../model-routing.md#vendor-selection-and-safeguards)

```powershell
python $flow fable-grant ITEM ID --provider claude --model claude-fable-5-2
```

Start that exact attempt with `--provider claude --model claude-fable-5-2` and `--item ITEM` or a numeric `--task` matching the item. Starting the receipt consumes the grant. The legacy `--fable-approved` flag carries no authority. Reserve still permits one Fable design attempt per task.

Put `Worker attempt: ID` on its own line in the native Agent prompt or T3 delegate task. Native Agent accepts the exact `fable` alias or full model ID. T3 requires the exact full model ID on the `claudeAgent` provider instance. In reserve, use T3 role `design` or native type `designer`. The Claude hooks record one dispatch claim on the granted receipt.

On a host without those hooks, run `flowstate.py attempt-claim-fable ID` immediately before dispatch to the exact Claude target above. Exit zero permits one dispatch. Queue the stage if the claim fails. If dispatch fails after a claim, keep the receipt for review and request a new grant for any retry.

The guard catches mistakes. A deliberate forger can write the caller environment variable and ledger file.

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
