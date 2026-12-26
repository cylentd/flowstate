# TODO

## Story #1282 · Owner decisions on Status

- **AC-1282.1** Status lists unanswered Owner decisions in Questions queue order. The list and Next ask link to the exact Questions card using the authored Status summary or the decision ID when the summary is missing. The list shows Why and Cost when authored for Status. An empty queue says “No decisions waiting.”
- **AC-1282.2** A secondary link opens the historical frozen-test review example in the public monitoring folder.
- **AC-1282.3** On phone and desktop, Tab reaches the first decision and Enter opens its Questions card. The evidence link remains reachable without horizontal scrolling.
- **Verification** Use a temporary mixed ledger to check queue order, authored copy, and the ID fallback for legacy decisions. Use offline Chromium to check keyboard navigation, card identity, and phone and desktop layouts. Live private deployment is unchecked. The Works check for epic #1280 also depends on the public stories.

## Epic #1305 Flowstate dashboard

**Works.** Given a copied Flowstate install with synthetic ledger records, open the dashboard at phone and desktop widths. Verify project metrics against known counts, inspect Lead workload, open an exact Questions card, use its preview and preserve its draft. Verify empty and partially recorded histories and keyboard navigation. Record the release revision and fixture receipt.

| Story | Acceptance |
| --- | --- |
| #1306 Metrics | AC-1306.1 Given selected Goals and Stories with dated landings, the metrics return daily and weekly Story counts and a goal burn-up from the linked Story scope. Dates lacking verified landing evidence remain unknown. |
| #1306 Metrics | AC-1306.2 Given recorded attempts and Owner asks, compute stage timing, first-pass review and rework rates, and per-key time-weighted worker concurrency. Identify coverage and any unmeasured intervals. |
| #1306 Metrics | AC-1306.3 Given legacy and partial records, return explicit unknown metrics and launch blockers without exposing raw paths, questions, notes or reports. |
| #1307 Preview | AC-1307.1 Given option-only play URLs that identify one shared preview, show a keyboard-accessible preview above choices. Existing card links and distinct option-specific previews keep their destinations. |
| #1308 Integration | AC-1308.1 Project Dashboard shows the goal burn-up, daily/week throughput, cycle phases, review and rework, concurrency and launch blockers from the metrics contract. |
| #1308 Integration | AC-1308.2 Lead Status lists active workers, queue depth, recent landings and holds. Direct Questions links, drafts, answer submission and keyboard routes still work across tabs. |
| #1308 Integration | AC-1308.3 The offline installed package serves the new views and handles loading, no records and unavailable data at phone and desktop widths. |

Superseded 2026-12-26 (#2333): one Timetable view replaces the Project Dashboard and Lead Status in AC-1308.1, AC-1308.2 and Story #1282. The metrics feed stays.

Build metrics and the visual target in parallel. The preview change follows the in-flight Looks landing. Integrate after the metrics and preview Stories land and the visual target is inspected. The optional Orchestrator digest shares the same metrics contract if later selected. This Epic adds no timer or periodic prose report.

## Follow-ups from the agent-file audit (2026-12-04)

- [ ] **Flaky land test.** `test_ab_time.py::test_cpu_job_terminates_leaked_grandchild` failed once under the 6-worker land on 2026-12-04 and passed 2 of 2 runs alone; the grandchild PID was gone afterwards. Done when the exit check waits on a condition with a bounded deadline instead of an instant check, and the file passes 10 runs under parallel load. Size: S.
- [ ] **Stale freeze wording.** `freeze.py` docstring (line ~20) and the missing-trailer message (line ~364) still tell authors to wait for Owner when `freeze.approvals` is off. Done when both match `claude/rules/tests.md` and `test_freeze.py` asserts the new message. Size: S.
- [ ] **A/B store test.** Plan: `~/Projects/storefront-ab/PLAN.md` (revised 2026-12-04: one round on the Mac, Claude only, Flowstate first). Blocked on the three readiness items below, then Owner's go.

## Readiness for the A/B test (Owner, 2026-12-04)

- [ ] **Platform-agnostic core (scope A).** Owner approved units A, C, D, G, H, I and J on 2026-12-04. Port folder links, process ownership, landing and installation to standard-library Python. Keep personal jobs out of fresh installs and preserve the script paths used by registered Windows jobs. Done when Windows, macOS and Ubuntu GitHub Actions runners pass a clean install, a real land to a disposable bare origin and the full suite with each skip explained. Size L.
- [ ] **Deferred platform services (units B, E and F).** Port the scheduler, job catalog and runner, work board and machine services. Finish moving personal jobs to `~/.flowstate` with the catalog cutover. Done when each supported scheduler runs and removes a disposable job, the portable runner preserves arguments and records results, and the work board and services pass their platform checks. Verify that the Windows upgrade preserves registered jobs, their cadence and their paused state. Size L.
- [ ] **Single-provider mode.** `shared/model-routing.md:25` queues every review that has no second provider, so a Claude-only user never lands. Allow a same-vendor review in a fresh context with a logged exception, like `same_family_review` for validation. Done when a Claude-only setup lands one change end to end with a recorded verdict. Size: M.
- [ ] **Clean-install proof.** Fresh install on the Mac from GitHub, then one small project lands. Done when install time and every failure are logged and the project lands. Size: S, after the two items above.

## Epic #1171 Lead startup cost

- **Epic check.** Lead tool-result cost drops by at least 25% one day after the last Story lands. Run `python ~/.agent-land/scratch/toolsize.py <land-UTC>` after that day. Baseline on 2026-12-03: 199.8M weighted tokens.
- **S1.** Lead startup reads one capped digest with the chain, live registration, Orchestrator, parked ask count, running items and adapter rule paths. Check each running item's one checkout path without enumerating worktrees. This absorbs the former S4.
- **S2.** After #1170, `who` hides stale keys unless `--all` is set, `attempt-report` caps results and gives the report path, and `list` trims its output.
- **S3.** The handoff carries the wake schedule task ID so the successor can rebind the trigger.

## Bounded landing governance (2026-11-17)

- Owner scope: shared governance for landing scripts in both `~/Projects` and `~/Github`, not a demo-app-only workaround. Keep required production gates, independent review, frozen-test approvals and source/export ordering.
- Contract: preflight before edits; landing freezes approved scope; reuse only input-identical receipts; batch required corrections before stable-diff review; report a concrete blocker at five minutes rather than silently expanding scope. Experimental tuning stays changeable, safety contracts stay tested; no automatic acceptance weakening.
- Wave 1 inventory: researcher, GPT-6.1 Sol, estimate 15 calls, read-only shared policy/script/template/install map and deduplicated repo adoption in both roots. No child nesting or edits.
- Wave 2: main owns common policy/enforcement and focused test-first changes in this worktree; choose the smallest shared mechanism from the inventory. Repo-specific rollout must preserve unrelated dirty work. Final independent review: GPT-6 Astra low, estimate 20 calls after corrections/checks. Update actual counts and any adoption gaps here before review. No commits, pushes or land until the changed governance is verified under the owner authorization.
- Inventory completed: GPT-6.1 Sol, task `37f99c55-d7a3-45c2-b347-7506eb1386b1`, 15 calls. Discovered 27 Git-common-directory-deduplicated repos through three directory levels, nine land wrappers, 12 testing configs and six testsched configs. Existing copied/manual/job entrypoints are not automatically instrumented; shared instructions now route agent-led landings through one wrapper instead of rewriting nine unrelated pipelines.
- Implementation: shared `landing.md`, global instruction pointer, conductor/T3, wrap-up, tidy, testing strategy and lifecycle template agree on frozen scope and the bounded runner. New runner preserves downstream checks/exit codes, fails early on unsafe worktrees/shared gate failures and prints a task-spanning five-minute subprocess checkpoint. It does not enforce source-scope semantics, invent an experiment bypass or cache unproven evidence. Initial red: three intended fail-fast/exit-propagation assertions; initial green: ten tests.
- Final focused checks: 15/15 runner tests pass without real-clock waits; copy scanner reports zero findings; `git diff --check` passes. Actual CLI preflight correctly refuses this uncommitted worktree before any test/landing process. Shared instructions remain 178 lines. Independent parent verification confirms global `core.hooksPath` is set to canonical agent-config/git-hooks; the inventory's missing-hook observation was not reproduced, so no Git setting was changed.
- Final independent review attempt 1: GPT-6 Astra low, estimate 20 calls, entire staged governance diff and reader/action check; no child edits, nesting or verdict self-approval. Total governance child budget 35 calls, inventory actual 15. No repo-specific wrappers, jobs, acceptance thresholds, freeze policy or default branches have been modified. Activation requires landing/installing this agent-config branch; existing linked rules must not be reported as already changed.
- Review attempt 1 completed: task `af6a6e98-5797-4ecd-b32f-1bfdc56338d9`, 14 calls, two blockers: custom default/base branches were not guarded and interrupt handling abandoned subprocess supervision. Main added regressions (two actual assertion failures plus an uncaught interrupt), protected symbolic base/default refs, and owned process-tree cleanup with an explicitly unknown landing outcome after interruption. Fixed the staged EOF whitespace finding.
- Corrected checks: 20/20 tests pass, including real Windows parent/grandchild cleanup and actual phase-handoff budget coverage; both test files pass honest lint and shared policy copy scan has zero findings. No persistent test processes. Corrective independent review attempt 2: GPT-6 Astra low, estimate 10 calls, batch both blockers and the full current staged diff; total governance child estimate revised to 45 calls, 29 used. No new acceptance scope or production gate weakening.
- Corrective review attempt 2 completed: task `8d1d6a0b-b02c-4ee1-9da0-5b3d280f49b3`, 10 calls. Custom branch protection passed; POSIX cleanup could leave a SIGTERM-resistant grandchild after its parent exited, and cleanup errors bypassed the unknown-outcome warning. Main now signals the owned group regardless of parent exit, escalates remaining group members, and always reports owned PID/unknown remote outcome in a finally block. New reporting regression was observed failing before the fix.
- Current checks: 22 runner tests plus 14 existing Codex rule-generator tests pass (36 total, no skips here); actual Windows process-tree cleanup is exercised, POSIX signal behavior is mocked on Windows. Final correction review attempt 3: GPT-6 Astra low, estimate 8 calls for the concrete cleanup corrections and changed dependencies; unchanged governance claims were accepted in prior reviews. Total child estimate 50 calls, 39 used. No additional feature or gate scope.
- Corrective review attempt 3 completed: task `ee268e1b-9120-4302-89b9-0c069bc5dbac`, 8 calls, PASS for remaining cleanup corrections; 36 tests and staged whitespace independently verified. Total governance child calls: 47. Code/policy review is complete; no full agent-config land suite or exact committed verdict has run. Changes are staged on `fix/bounded-landing`, not committed, pushed, installed or active in the canonical checkout. Original demo-app/source/export land remains paused and preserved.

## Wrap-up skill

- [ ] Land `feature/wrap-up-skill` after approval. Separate `handoff` (notes only) and `wrap-up` (save and close) skills are locally registered for Codex; [the session test receipt](shared/skills/wrap-up/evals/session-test.md) records the original Grid Blaze exercise and validation limits. After landing, repoint both `~/.codex/skills/handoff` and `~/.codex/skills/wrap-up` to their canonical folders under `shared/skills/` in the main agent-config checkout before removing the feature worktree.

## Test revamp ("do test revamp")


2. Pilot on agent-config. Done 2026-10-31: 62 of the 70 "baseline red" sources came from four script-style hook suites, two of which crashed pytest collection for every whole-suite source. All four are now pytest; a 24-mutant sample caught 20. Of the other 8, `batch.py` and `deadline.py` are not red on a rerun, and 6 are unchecked (`timelog.py`, `land_gate.py`, `runner.py`, three `base.py`). Done 2026-11-26 (#789, 3be1fd5): the stubbed git seam in `batch.py` took `test_batch.py` and `test_batch_recovery.py` from 102 s to about 20 s. 51 of the 70 sources are vendored skills (pdf, docx, pptx, xlsx, skill-creator, webapp-testing); leave them unscored. agent-config needs its own scenario list, from Owner.
4. Last, and only if Owner asks: media-app (3 commits) and seat-scout (0, and it has no vision document, so it needs Owner's input).
5. `~/Github/agentic-testing-framework` was superseded by `shared/skills/testing/framework/` and retired on 2026-12-03 (archived to `~/.agent-land/archive/agentic-testing-framework-2026-12-03.zip`).

## After Batch 2 (landed 2026-10-30)

Batch 2 landed all 6 units. The findings are in `claude/docs/reference/agentic-landscape-2026-10.md`. Open:

- **Opt-ins cover agent-config only.** It set `{"verdict": {"required": true}}` and `{"freeze": {"approvals": true}}` on 2026-10-31. sample-api, grid-demo, staff-demo and worker-app do not. Each is a one-line branch and needs `-Yes`.
- **Eval runner.** The 3 new eval sets have never run. Only skill-creator's scripts read `evals.json`.
- **`Test-Tightened` trusts its trailer without the approvals opt-in.** A review on 2026-10-30 passed a loosened assert under that trailer.
- **Proofs are not secure against a determined agent.** Any agent can append to `approvals.jsonl` or run `verdict.py record`.

Separate decisions:
- Codex has no `hooks.json`, so the shared pre-tool hooks do not run there.

Housekeeping: fix `alias.timelog`, check the stale `claude-code-best-practice` repo, decide on the untracked `shared/scripts/`, delete `%LOCALAPPDATA%\Temp\lgrev`. Expect the first stopped lands in sample-api: a typical diff replayed at 66.7% mutation against the 75% floor.

## From memory cleanup 2026-10-28

- Open-items plan `~\.claude\plans\2026-10-05-open-items.md`, items 1-3: delete `Temp\prof_page`, run `install.ps1 -Capture`, fix the TCG task exit code 0xFFFFFFFF.
- Status unknown: loadgate day-8 report (planned 2026-10-15) delivered? RAM reserve changed? Spec is `testsched/SPEC.md`.
- Status unknown: ESPN site API 403 for scripts still true? Last checked 2026-09-22. Detail in `claude/docs/reference/espn-site-api.md`.
- Re-verify `claude/docs/reference/claude-code-ecosystem.md` (last verified 2026-07-20, stale).

## Land time

- Refactor slow tests: the last 3 lands took 644, 514, 526 s against the 60 s target (2026-10-31).
- `run_suites.py` was the biggest cost: 373 s of a 620 s land on 2026-10-31. Since 2026-10-31 it runs on up to 6 workers from the land budget: 96-108 s on 6, 357-417 s on 1. Free RAM under the reserve still means 1 worker.
- [ ] Log how long each land run takes, in every repo (Owner, 2026-12-02). A demo-app land estimated at an hour logged about eight minutes of suites. The existing branch-age log could not show the time spent landing.
  - [x] 1. The bounded runner and agent-config's `land.ps1` start timing. `git-land.sh` writes `run_s` when it inherits a timed run.
  - [x] 2. The bounded runner and agent-config's `land.ps1` record failed runs with their last stage. The bounded runner also records kills when it stops the child, and continues reporting progress at each checkpoint.
  - [ ] 3. Roll out shared stage timing to demo-app, sample-game, agent-framework, media-app, sample-api, staff-demo, worker-app, worker-app-midseason and grid-demo. Agent-config records testsched and push in its default path and tests, suites, gate and push in its fallback path.
  - [x] 4. `git timelog --runs` reports median and p90 elapsed seconds, failed and killed counts, and the slowest stage by median per repo and lane.
  - [ ] Decide whether background land runs need a hard timeout and use the p90 when setting one.
