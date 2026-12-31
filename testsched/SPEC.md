# loadgate and testsched: one budget for heavy work on this PC

Status: built on branch testsched, 2026-10-07; not landed (first version 88a9656 covered tests only).
Build plan: `~/.claude/plans/testsched.md`.

Two layers, one folder:

| Layer | What it is | Clients |
|---|---|---|
| **loadgate** | The machine-wide budget for heavy work: CPU workers, RAM, commit, GPU. Claims with priority, plus a live-load check | tests, ComfyUI renders, sample-api studies, agent browsers, the conductor |
| **testsched** | The test layer on top: result cache, batch land, build cache | worker-app, sample-api, agent-config |

Naming: "testsched" no longer covers renders and studies, so the budget is **loadgate**. The folder stays
`agent-config/testsched/`: the conductor skill (aa6ebe9) already points there, and one folder keeps one
install junction. A later rename to `loadgate/` is one junction plus one skill line.

Both are deterministic Python (stdlib + `psutil`, which is installed: 7.2.2). They decide nothing that
needs judgment. Conductors are the main client: they read `status` and decide when to dispatch and batch.

Why (2026-10-07):

| Measure | Value |
|---|---|
| Component test cost with 14 workers running at once | 3.2x |
| Test runs in 2 days (worker-app) | ~2,165 |
| Most common flake | load timeout |
| Headless Chromes left by one agent (2026-10-02) | 4, 2.4 cores for over an hour |
| This PC, read 2026-10-07 | 14 physical / 20 logical cores, 32 GB RAM, RTX 3060 Ti 8 GB |

## 1. Invariants

1. **Never hard-code capacity.** Read it at startup; every budget starts conservative and is set from measurements (section 3).
2. **Never share a checkout.** Every branch tests in its own worktree, on its own tree.
3. **Prefer missing to lying.** Any doubt about a cache key is a miss. Only passes are cached.
4. **Claims and live load both gate admission.** A process nobody claimed (ComfyUI started by hand, a browser) still uses memory, so the ledger alone is never trusted.
5. **No daemon.** State is files plus short-lived processes; every client reaps what it finds dead.
6. **`LOADGATE=off` gives today's behaviour** for every client (`TESTSCHED=off`, `TW_SLOTS=off` are aliases).

## 2. Layout and reach

```
agent-config/testsched/
  lg.py           loadgate CLI: claim, release, run, status, report
  ts.py           testsched CLI: run, cache, land, batch-land, queue, coalesce, build
  loadgate/       capacity, live, ledger, admit, classes, procs, state, report
  testsched/      keys, trace, plugin, cache, runner, repoconf, stack, batch, build, queue, coalesce
  tests/
  SPEC.md
```

Reach: `LOADGATE_CODE`, else `~/.agents/testsched` (linked by `install.py`), the same way
worker-app reaches `land_gate.py`. Python clients put it on `sys.path` and `import loadgate`.
Budgets: 500 lines a file, 60 a function.

## 3. Capacity and measure-then-set

**Capacity** is read into `capacity.json` when it is missing, older than 10 min, or older than the last boot.

| Field | Source |
|---|---|
| physical and logical cores | `psutil.cpu_count(False)`, `cpu_count()` |
| RAM total and available | `psutil.virtual_memory()` |
| commit limit and used | `psutil.swap_memory()` + RAM on Windows, else `GlobalMemoryStatusEx` via ctypes |
| GPU name, VRAM total/used, utilisation | `nvidia-smi --query-gpu=name,memory.total,memory.used,utilization.gpu --format=csv,noheader,nounits`; no GPU when it is missing |

Per-process VRAM is not readable on this PC (Windows WDDM: `nvidia-smi --query-compute-apps` reports
`[N/A]` for every process, checked 2026-10-07), so VRAM is only ever known as a total.

**Budgets** live in `~/.loadgate/config.json`. Each starts at a safe value, the run log records the cost,
and Owner sets the final value from `lg.py report`.

| Budget | Starts at | Measured for a week | Set from |
|---|---|---|---|
| CPU workers | 8 (Owner, 2026-10-07) | the budget rotates daily 6 / 8 / 10 / 14; each test run logs wall s per test, CPU s per test, timeouts, concurrent claims | the knee: the largest budget before wall s per test stops falling or timeouts rise |
| RAM reserve (never claimable) | 25% of total (8 GB here) | p90 of unmanaged RAM (section 4) per hour | p90 + 2 GB |
| Default claim size per class | the "starts at" column of section 4 | peak RSS of each claimed process tree; peak VRAM used minus VRAM used at claim | p90 of the class once n is 10 or more |
| Commit floor | 2 GB | lowest commit headroom seen per day | unchanged unless an allocation failure is logged |
| GPU slots | 1 (8 GB card) | none | by hand |

`lg.py report` prints one table per budget: value, n runs, the cost columns, and the knee it would pick.
The rotation and its end date are config, so it stops by itself after 7 days and holds at 8 until set.

## 4. Classes, priority, admission

Priority, highest first. A class claims only the resources listed.

| # | Class | Claims | Starts at (until measured) | Mode | OS priority of the client |
|---|---|---|---|---|---|
| 1 | `land` | CPU workers (+ RAM per worker) | wants the CPU budget; 0.6 GB per worker, 1.5 per browser worker | floor: never waits, gets at least 2 and a fair share | NORMAL |
| 2 | `render` | GPU slot, RAM GB (VRAM GB only when asked) | 1 slot, 1 GB RAM, 0 GB VRAM: the slot is the gate. ComfyUI is a separate process whose RAM and cached models already count as used, so the claim is only the client's own RAM (story.py, about 1 GB). 8 GB counted ComfyUI twice and needed 16 GB available; 7 GB VRAM never fit this card (both fixed 2026-10-07) | blocks | unchanged (the work runs inside ComfyUI) |
| 3 | `dev` | CPU workers (+ RAM per worker) | as land | floor: never waits, at least 2 | BELOW_NORMAL |
| 3 | `browser` | RAM GB | 1.5 GB per agent-browser session | try: refused when full | unchanged |
| 4 | `study` | CPU workers, RAM GB | 4 workers, 4 GB | blocks | BELOW_NORMAL |
| 5 | `postland` | CPU workers | budget // 4 | blocks until 2 are free | IDLE |

### 4.1 Admission

A claim is admitted when, for every resource it asks for, both checks pass:

| Check | Rule |
|---|---|
| Ledger | sum of live claims + request <= budget |
| Live | live free - reserved-but-unused by live claims - request >= floor |

| Resource | Live free | Reserved-but-unused per claim | Floor |
|---|---|---|---|
| CPU workers | physical cores - busy cores (1 s sample) | claim - the tree's measured cores, at least 0 | 0 |
| RAM GB | available RAM - reserve | claim - the tree's RSS, at least 0 | 0 |
| Commit GB | commit limit - commit used | claim - the tree's private bytes, at least 0 | 2 GB |
| VRAM GB | total - used (nvidia-smi) | claim - (VRAM used now - VRAM used at claim time), at least 0; the whole claim when no baseline was read (per-process use is unreadable) | 0.5 GB |
| GPU slot | taken when a `render` claim holds it, or ComfyUI's queue is running (`GET http://127.0.0.1:8188/queue`, local), or GPU utilisation > 50% in 3 samples 1 s apart with no claim | n/a | n/a |

Unmanaged load needs no special case: it is already gone from "live free". Managed load is not counted
twice, because only the unused part of a claim is subtracted. `status` reports unmanaged use as live used
minus the measured use of claimed trees, so the reason for a refusal is visible.

### 4.2 What a claim is charged (2026-10-08)

A claim's RAM charge follows its measured use once it has warmed up. Measured 2026-10-08: a `study` claim
declared 4.0 GB, its tree used 1.6 GB private and 0.3 GB working set, and `status` showed 0.28 GB free while
11.9 GB was physically free.

| Claim state | Charge |
|---|---|
| Younger than `WARMUP_S` (300 s), or its tree unreadable | the declared request |
| Warmed up | `min(request, max(peak + MARGIN_GB, FLOOR_GB))` |

`peak` is the highest reading seen of the tree's larger of RSS and private GB. It is stored in the claim
record (`peak_gb`) each time `claim` or `status` reads the tree, so it survives between calls. `MARGIN_GB` is
1.0, `FLOOR_GB` is 1.5; the constants and their sources are in `loadgate/charge.py`.

The charge replaces the request in two places: the ledger sum (`budget - sum of charges`) and the
reserved-but-unused term of the live check (`charge - the tree's RSS`, `charge - the tree's private bytes`).
The tree's own bytes are already out of "live free", so they are subtracted once, as before.
`status --json` keeps every field; each claim gains `measured_gb` (peak, null when never measured) and
`charged_gb`.

**Floor mode** (test runs) keeps worker_slots's rule: CPU granted = min(wanted, max(free, 2)); `land` also
gets max(that, budget // (land holders + 1)). RAM per worker is checked the same way; a run short on RAM
gets fewer workers, never fewer than 1.

**Blocking claims** write a waiter file and poll every 2 s under the lock. A waiter admits itself only when
it fits and no waiter of a higher class is waiting for a resource it also needs. Equal classes go by
arrival. Lower classes can starve; `status` shows how long each has waited.

**Preemption** is OS priority only: nothing is killed. A NORMAL land beats BELOW_NORMAL dev and study
work for every core; IDLE after-land runs use what is left.

## 5. Claim API

| Need | CLI | Python |
|---|---|---|
| Claim | `lg.py claim --class render --ram 8 --gpu 1 [--wait [--timeout 3600] \| --try] [--pid P] --label L` prints `{"id":..,"granted":..}`; exit 0 granted, 75 busy (try) or timed out | `c = loadgate.claim("render", ram_gb=8, gpu=1, wait=True, timeout=None, label=L)`; also a context manager. Returns None when refused or timed out, never raises for either. `timeout=None` means 3600 s |
| Release | `lg.py release <id>` | `c.release()` (atexit too) |
| Wrap a command | `lg.py run --class study --cpu 4 --ram 4 -- <argv>`: claim, set priority, start the child, sample its tree every 5 s, release and log cost at exit | `loadgate.run(cls, argv, **req)` |
| Status | `lg.py status [--json] [--fits CLASS --cpu N --ram G --vram V --gpu 1]`; exit 0 fits, 75 does not | `loadgate.status()`, `loadgate.fits(cls, **req)` |
| Report | `lg.py report [--since 7d]` | `loadgate.report.table()` |

A claim is held by a pid: the caller's, or `--pid` for a long-lived process a session starts in the
background. A wait prints `loadgate: <class> <label> waiting on <resources>` to stderr when it starts and
each time the reason changes. `status --json`:

```
{asof, capacity:{cores, threads, ram_gb, commit_gb, gpu:{name, vram_gb}},
 budget:{cpu, ram_gb, vram_gb, gpu_slots}, live:{cpu_busy, ram_free_gb, commit_free_gb, vram_free_gb, gpu_util, comfy_busy},
 unmanaged:{cpu, ram_gb, gpu_busy, browsers:[{session, pids, ram_gb}]},
 claims:[{id, class, pid, label, cpu, ram_gb, vram_gb, gpu, since}], waiting:[{class, label, request, waited_s}],
 free:{cpu, ram_gb, commit_gb, vram_gb, gpu_slot}, fits:{ok, waiting_on:["ram"|"cpu"|"commit"|"vram"|"gpu"]}}
```

## 6. Wrapping points (found 2026-10-07)

| Work | Launched today by | Wrap |
|---|---|---|
| worker-app tests | `scripts/run_tests.py` (sessions, `land.ps1`, `postland.py`) | testsched runner claims `land`/`dev`/`postland` (section 9) |
| sample-api tests | `python -m pytest` (sessions, `land.ps1`) | `ts.py run`, same classes |
| story_studio renders | `python V:/Comfy/story_studio/story.py` from sessions (panel-story, trace-pose skills), `phone/server.py:160` and `phone/lab.py:32` (Popen) | one claim per run in `studio/app/render.py` `run()` (line 181), held from `submit` (posts `/prompt`, line 107) until `wait` drains; the same in `studio/app/pipeline.py` around its `/prompt` post (line 68) |
| Other ComfyUI scripts | `V:/Comfy/krea_lab/krea_lab.py`, `style_explorer/style_explorer.py`, `tcg_art/scripts/*.py`, `sample-ui/art/animation/rig/fast.py`, all posting `/prompt` to `127.0.0.1:8188` | launched as `lg.py run --class render --gpu 1 -- python <script>`; the panel-story and trace-pose skills say so |
| ComfyUI server | `F:/Comfy/app/run_*.bat`, by hand | not wrapped: its idle RAM and VRAM are unmanaged live load; a render from its web UI shows as `comfy_busy` |
| sample-api studies | sessions run `python -m model.draft.*`, `model.sim.*`, `model.market.*_trial` | `lg.py run --class study`; sample-api CLAUDE.md Commands says so |
| agent browsers | agents call the `agent-browser` CLI | live scan: Chrome trees whose command line holds agent-browser's profile dir are grouped by session and counted as `browser` use; a PreToolUse hook on a command that opens a new session runs `lg.py claim --class browser --try` and denies with "waiting on ram: N browsers hold X GB" |

## 7. The conductor's use

Before dispatching a unit that names a class (a test-heavy build, a render, a study):

```
python ~/.agents/testsched/lg.py status --json --fits <class> --cpu N --ram G
```

| Result | Conductor does |
|---|---|
| exit 0 | dispatch; the worker claims for itself with `lg.py run` or the test runner (the check is advice, the claim is the gate) |
| exit 75 | leave the item queued: `set ID --note "waiting on <fits.waiting_on joined by ', '>"`; check again on its next loop |
| two or more branches ready to land in one repo | `ts.py batch-land` (section 12), never one land at a time |

The conductor never claims for a worker; a claim belongs to the process doing the work.

## 8. State and crash reaping

All state lives in `~/.loadgate/` (`LOADGATE_HOME` overrides it for tests), outside every repo, so every
worktree and detached checkout shares it. A repo is identified by its normalised `origin` URL.

| Path | Holds | Reaped when |
|---|---|---|
| `claims/<ticks>-<pid>.claim` | pid, create time, class, request, granted, label, since | pid gone, create time differs (pid reuse), or 12 h old |
| `waiting/<ticks>-<pid>.wait` | class, request, since | pid gone |
| `released/<ticks>-<pid>.released` | the id of a released claim whose file Windows would not delete while another process read it; that claim counts as gone (2026-12-30) | its claim file is deleted |
| `.lock` | O_EXCL lock around read-reap-admit-write | 10 s old |
| `capacity.json`, `config.json` | section 3 | rewritten / by hand |
| `runs.jsonl` | one line per finished claim: class, budget in effect, wall, CPU s, peak RSS, peak VRAM delta, tests, timeouts. Written by `lg.py run` and, since 2026-10-07, by `ts.py run` and batch land for their pytest children (`testsched/runcost.py`; VRAM 0.0, timeouts null) | rotated at 10 MB |
| `tests/coalesce/<repo>/<name>/` | one-at-a-time jobs, latest-only pending sha | running pid dead |
| `tests/cache/`, `tests/build/` | sections 9, 10 | LRU, caps in config (2 GB, 10 GB) |
| `tests/batches/<id>.json` | batch state, lander pid | lander dead: `abandoned` |
| `tests/cache.off` | result-cache kill switch with the reason | by hand only |
| `events.jsonl` | claims, refusals, hits, misses, lies, lands, ejects | rotated at 10 MB |

Every write is temp file + `os.replace`; an unreadable record counts as absent. The land queue stays in
`<git common dir>/land-queue/` in `land-queue.ps1`'s exact ticket format (`<ticks:D20>-<pid>.ticket`,
`{pid, label, since}`, 30 min stale), so old and new clients interoperate.

## 9. Test result cache

**Unit.** One pytest process's selection: a test file, or one fixed chunk of a big file (worker-app's
`file#n` groups). Each cacheable unit runs in its own fresh pytest process, because inside a shared xdist
worker a module-level cache filled by test A lets test B skip a read and record short inputs. Units the
cache cannot judge run together in one ordinary xdist run with the workers left over.

**Key.** The plugin (`-p testsched.plugin`) installs a `sys.addaudithook` recorder before the test module
is imported:

| Input | Recorded from | Key part |
|---|---|---|
| test file, conftests, imported modules, data files | `open`, `import` events | git blob hash; a missing path is `absent` |
| directories listed | `os.listdir`, `os.scandir` events | hash of sorted names |
| SQLite files | `sqlite3.connect` | blob hash |
| env vars read | `os.environ` swapped for a recording mapping | name = value |
| fixed env | | `PYTHONHASHSEED`, `TZ`, `LANG`, `PYTEST_ADDOPTS`, the repo's `env` list |
| interpreter, packages | once per interpreter | version + hash of every distribution's name and version |
| selection args, repo config | | `-m`, `-k`, plugins, `--areas`, repeat, chunk; hash of `.testsched.json` |
| date | | Pacific date: entries expire daily (accepted 2026-10-07) |

**Hit.** Re-hash every input of the unit's newest 8 manifests; an exact match on a passing manifest is a
hit. Sound because a run can only read something new if a listed file changed first.

**Never cached**, flagged in the manifest so the next plan knows:

| Flag | Detected by |
|---|---|
| `subprocess` | `subprocess.Popen`, `os.system`, `os.exec*` events |
| `socket` | `socket.connect` (loopback included) |
| `clock` | `time.time` / `localtime` / `datetime.now` wrappers, read during a test phase |
| `opaque` | import of `pyarrow`, `polars`, `duckdb`, `h5py`, `ctypes` |
| `marked` | markers `browser`, `e2e`, `network`, `live`, `flaky`, `no_cache`; `never_cache` globs |
| `flaky` | failed then passed on the same manifest in the last 14 days |

A repo may lift `subprocess`/`opaque` for one glob by declaring the trees the child reads (`declared`).

**Who reads it.** dev reads and writes. land and batch land write only, until 500 verified hits with 0
lies (accepted 2026-10-07). postland and scheduled full runs use plain xdist and never read it; for each
unit with a cached pass on the same inputs, a postland double failure is a **lie**: `cache.off`, an event,
and postland's Discord message names it.

## 10. Build cache

| Field | worker-app |
|---|---|
| Command | `python design/build.py`, run through `lg.py run --class land` |
| Source inputs | git tree hashes of `design/`, `api/`, `lib/` plus hashes of dirty files |
| External inputs | the sample-api data dir the build reads (`worker_app_DATA`, else the jobs checkout), content-hashed |
| Outputs | land.ps1's `$generated` list |

`ensure` copies outputs on a hit, else builds and puts. A put runs under the recorder; a read outside the
declared inputs refuses the put and logs the path. Feature branches still commit no build output.

## 11. Repo contract: `.testsched.json`

Commands are argv lists. `{base}` is the ref a branch is measured from. The file is shape-checked on load. A land reads `test`, `test_full`, `branch_checks`, `quiet`, `dirty_ok` and `docs_only` from the file as committed at `origin/<base>`, not from the branch, so a branch cannot weaken its own gate; a branch may add `branch_checks`, which run after the base's. A diff touching `.testsched.json`, `.testing.json`, `scripts/land.py`, `scripts/land.ps1` or `tests/.frozen.json` is never quiet and never docs only.

`docs_only` is optional: `{"paths": [globs], "branch_checks": [commands]}`, at least one command. List only paths no test reads. A branch whose whole diff is in `paths` runs these checks instead of `branch_checks`; a batch of only such branches has no step 4 (2026-10-31). `--full` runs everything.

`test_skip` is optional: one command, read from the base like the gating keys, run on the top of the stack before step 4. Exit 0 means the stacked diff cannot reach `test`, so step 4 is skipped; any other exit runs it, so a crash costs time, never coverage (2026-11-01). The key comes from the base but its script from the tree, so a diff that changes a file named in the command runs step 4 unasked. A `--full` land never asks, and sets `TESTSCHED_FULL=1` on its branch checks so a check that selects runs everything. A skipped land still counts toward the slow-land streak.

| Key | worker-app | sample-api |
|---|---|---|
| `test` / `test_full` | `run_tests.py --base {base} --committed` / `--full` | `python -m pytest` |
| `branch_checks` | `run_tests.py --repeat-new 10 --base {base} --committed`; `land_gate.py --base {base}` | `land_gate.py` if `.testing.json` exists |
| `quiet` | `*.md`, `tests/**`, `.testing-backlog.json` | `*.md`, `tests/**` |
| `dirty_ok` | the generated paths | untracked `data/**` |
| `pre_build`, `build` | `design/sources.py --fetch`; section 10 + `freeze.py --update` | none |
| `after_land` | `postland.py --sha {sha}`, detached | `scripts/sync-main.py` |
| `record` | `testlog.py land k=v ...` | none |
| `env`, `never_cache`, `declared` | section 9 | section 9 |

## 12. Batch land

A single land is a batch of one. Branches come in the conductor's order; max 4 (accepted 2026-10-07).

| Step | What happens | On failure |
|---|---|---|
| 1. Guards | per branch: not base, one commit, clean except `dirty_ok`, `--yes` unless all paths `quiet` | eject |
| 2. Rebase | Put each branch on the last accepted tip, starting at `origin/main`. A required review survives only when the original direct PASS covers the identical patch in that checkout. | Abort conflicts or eject for fresh review |
| 3. Branch checks | Run `branch_checks` or the docs-only checks with `{base}` set to that commit's parent. Append the branch to the stack when its checks pass. | Eject and continue from the last accepted tip |
| 4. Test the top | `test` with `{base}=origin/main` on the top worktree; skipped when every branch is docs only or `test_skip` exits 0 | rerun failed ids once serially; still failing: 5 |
| 5. Bisect | binary search over the stack's worktrees for the first failing m | land 1..m-1, eject m with its ids, `requeue` m+1..k |
| 6. Queue | Enter the land queue and fetch. If main moved, restack the prefix and rerun its checks and tests. | Requeue branches that could not proceed |
| 7. Build, fold | If any branch is non-quiet, run `pre_build` and `ensure`; if the top commit changes, verify its review and rerun its checks and required tests. After checks and reviews pass, fold `tests/.frozen.json` and any slow-land TODO item. | Stop publication. Keep a build amendment that needs review; reset land-only folds on failure. |
| 8. Push | Verify the proposed chain and pass its exact top commit and base to `git land` via `--checked-head` and `--checked-base`. | Exit 2 or 3 retries step 6 once |
| 9. Tidy refs | lower branches: `checkout --detach` in their worktree, `branch -d` | warning only |
| 10. After | leave the queue, `record` per branch, `after_land` once | warning only |

`git land` (`scripts/git-land.sh`) pushes the checked commit as one fast-forward and deletes the top branch.
The checked commit contains every lower branch's commit in order. Step 9 cleans up the lower branch refs.
The top commit carries the build and is the commit deployed. The conductor removes worktrees.

### Approved pair

A caller pins `land` to one reviewed commit on one base with two variables: `TESTSCHED_APPROVED_HEAD` and
`TESTSCHED_APPROVED_BASE`, each a full lowercase commit id. It publishes exactly that commit or nothing.
With neither set, `land` behaves as above.

- **Refused before any effect (exit 2):** one variable without the other, an empty, malformed or short id, more
  than one branch, a base other than `main`, and `batch-land`.
- **Ejected:** `origin/main` is not the base, the worktree is on another branch, `HEAD` is not the head, or the
  head is not one commit whose only parent is the base. This is rechecked after the checks and tests, after the
  build, and at the push.
- **Never:** rebase, restack, amend, reset, push retry or requeue. A build or freeze step that changes a
  tracked file ejects the branch and leaves the change in its worktree. Commit it and get a new review.
- **Push:** `git land --checked-head --checked-base --verified-branch --require-update`, so hooks run and the
  push is fast-forward only. It succeeds only if the pre-push hook saw this push move `main` from the base to
  the head. A `main` already at the head exits 4, without calling the repo's hook. `land` then fast-forwards the local `main`, detaches the worktree and deletes the branch.
- **Cleanup never takes work:** a local `main` with its own commits, a dirty checkout (untracked files that are not ignored count), a switched or advanced task
  branch, or an unreadable state is left as is with a warning. The land still reports success.
- **Scope:** set both variables only on the one subprocess, for example
  `python ~/.agents/testsched/ts.py land --worktree <wt> --yes`. `ts.py` removes them before it starts any child.
- **Check the install first:** an older `ts.py` ignores both variables and lands unpinned, and a file existing on
  disk does not prove which `ts.py` runs. Run the installed one with half a pair:
  `TESTSCHED_APPROVED_HEAD=x python ~/.agents/testsched/ts.py land --worktree <wt> --dry-run`. Rely on the pin only
  if it exits 2 and names `TESTSCHED_APPROVED_HEAD and TESTSCHED_APPROVED_BASE`.
- **The `git land` alias must match:** an older one rejects `--require-update`, so a pinned land fails and
  publishes nothing. To probe it, run `git land --require-update` in the repo. It pushes nothing either way: a
  matching alias says `--require-update requires --verified-branch`, an older one says `unknown option`.

Result (`--json`): `{landed:[{branch, sha}], ejected:[{branch, reason, failing, log, check?, exit?}], requeue:[branch], main}`. `check` (the failed command) and `exit` (its exit code) appear only when `reason` is `branch check`; the terminal also prints the last 40 output lines, each cut to 400 characters and printed safely for the stdout encoding, and `log` holds the full output.
Exit 0 all landed, 10 some, 1 none, 2 queue timeout.

Land time (`testsched/landtime.py`, 2026-10-31) reports and never refuses. Every land prints its total check
time and all its test runs added up (bisect, restack and the serial rerun included). Queue wait and the build
are left out, and so is the worker claim where batch makes it: a repo whose own runner claims workers counts
that wait, so its number can read high. Over the 60 s target it also prints each check's time and pytest's 5
slowest tests (the `test` step only; tests a check runs itself are not named). One line per landed batch goes
to `tests/land_times.jsonl`. On the third landed batch in a row over target, step 7 adds one item to `TODO.md`
under `## Land time` and folds it into the top commit, unless an item is still open; a failed fold drops the
item and the land goes on. A land with no test step is logged but does not count toward or reset the streak.

## 13. testsched client API

| Need | CLI | Python |
|---|---|---|
| Run tests with the cache | `ts.py run --kind dev [--files ...] -- <pytest args>` | `runner.run(repo, units, args, kind)` |
| Plan only | `ts.py cache plan -- <args>` | `runner.plan(...) -> (hits, misses, never)` |
| Cache admin, verify | `ts.py cache stats\|purge\|off\|on`, `ts.py cache verify --sha S --results junit.xml` | `cache.stats()`, `cache.verify(...)` |
| Land | `ts.py land [--yes] [--full]`; `ts.py batch-land --repo R --branch b:wt [--yes b] ...` | `batch.land(repo, branches, full, dry_run)` |
| Land queue | `ts.py queue enter --repo R --label L --pid P`, `queue exit <ticket>` | `queue.enter`, `queue.leave` |
| One-at-a-time job | `ts.py coalesce submit --repo R --name postland --sha S -- <argv>` | `coalesce.submit(...) -> "run" \| "pending"` |
| Build cache | `ts.py build get\|put\|ensure --repo R` | `build.ensure(repo) -> "hit" \| "built"` |

Every command takes `--dry-run` and prints one line per decision.

## 14. Migration

| Script | Becomes | Deleted |
|---|---|---|
| worker-app `worker_slots.py` | gone; `run_tests.py` claims through loadgate | file and its test (Test-Reapproved, approved 2026-10-07) |
| worker-app `run_tests.py` | keeps impact selection; runs through `runner.run` | `claim_workers`, the `-n` arithmetic |
| worker-app `postland.py` | `coalesce.submit`, class `postland`, `cache verify`; keeps rerun-twice, message, Discord | `decide`, `next_sha`, `claim`, `advance`, `clear_state`, `state_dir`, `write_running`, `priority_flags` |
| worker-app `land-queue.ps1` | 10-line wrapper over `ts.py queue`, so the rebuild job is unchanged | the queue logic |
| worker-app, sample-api `land.ps1` | thin wrappers over `ts.py land`, switches mapped (`-Yes`, `-Full`, `-DryRun`, `-SkipMutate`, `-AllowStaleData`, `-NoPostland`) | guards, rebase, test, queue, build, fold, retry |
| story_studio `render.py`, `pipeline.py`, `phone/lab.py` | one `render` claim per run (section 6) | nothing |
| panel-story, trace-pose skills | launch renders through `lg.py run --class render` | nothing |
| conductor `SKILL.md` section 7 | sections 7 and 12 calls | the "planned" note |

Flowstate uses `python scripts/land.py --yes` to select GitHub PR landing or a direct fast-forward according to host policy. Both routes reuse testsched's base-policy checks and test selection in the task worktree. The queued batch path remains available to its existing callers. [Landing policy](../shared/landing.md)

## 15. Failure modes

| Failure | Detected by | Result |
|---|---|---|
| Claimant dies | next client: pid gone or create time differs | claim and waiter reaped |
| Lock holder dies | lock 10 s old | taken over |
| Unmanaged process eats RAM | live check | claims wait or are refused, `status` names unmanaged use |
| ComfyUI rendering with no claim | `/queue` running, or GPU busy | GPU slot counted taken |
| nvidia-smi or psutil missing | probe fails | that resource is ledger-only, `status` says so |
| A run's real use exceeds its claim | 5 s sampling in `lg.py run` | logged; the class default moves at the next measured set |
| Lander dies mid-batch | lander pid dead | `abandoned`; nothing pushed (push is atomic); one-commit branches restack next time |
| Cache lie | postland fails a cached pass twice | `cache.off`, event, Discord via postland |
| Build reads undeclared input | recorder | put refused |
| Stack conflict / main moved / push race | rebase exit / fetch / `git land` 2-3 | eject / restack / retry once |

## 16. Out of scope

- Judgment: what is ready, its order, whether to batch or wait. The conductor decides.
- Killing or pausing running work. Priority classes are the only preemption.
- Scheduled jobs (`run-job.ps1`) as claimants; their load counts as unmanaged until a later version.
- Cross-repo pairs (the conductor's ledger), multi-machine, remote caches, any server process.
- Caching browser, network or clock-reading tests, or failures.
- Rewriting `main`, force-push, deleting worktrees or unlanded branches.
- A UI. `status --json`, `report` and the jsonl logs are the surface; the jobs dashboard may read them later.
