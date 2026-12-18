# Test receipts and quality reports

Collect evidence from work already being done. Reporting must not run the suite again. This contract applies to every repository profile in strategy.md. worker-app already has a per-test history and profiling system; adapt it instead of replacing it.

## One receipt per actual run

Use native runner output such as JUnit XML or structured JSON. Normalize it into immutable per-run records, with a unique run ID and atomic writes. Store local history outside the tracked source tree, preferably under the Git common directory so worktrees share it. CI retains the equivalent artifacts. Do not append concurrent writes to an unprotected shared file or commit run histories.

| Field group | Required evidence |
| --- | --- |
| Identity | Schema version, run ID, UTC start/end, repo, tested commit/tree, dirty-input fingerprint, branch, runner and tool versions |
| Reason and scope | TDD red/green, dev, land, milestone, smoke or diagnostic; trigger; selected test IDs; selector version; test level/area; eligible and selected counts where known |
| Environment | OS/runtime, relevant dependency versions, worker count, config and fixture/data fingerprints; a sanitized environment identity, never raw secrets |
| Timing | Wall time, queue wait, collection/shared setup/execution/teardown/orchestration where available; per-test durations and phase; unavailable fields explicitly null |
| Outcomes | Stable test ID, passed/failed/error/skipped/quarantined; attempt number; failure phase; failure signature; artifact reference; runner exit code |
| Completeness | Executed/cached/deselected/not-run counts, interrupted or missing-tool status, declared exclusions and prerequisites; full means all required lanes completed |
| Evidence links | Requirement/behavior ID when present; TDD red-to-green pair; defect or incident link; mutation/fault report; protected-expectation review packet |

A run ID is not the commit hash: many runs can test one commit. A test ID includes its parameter case, not a display label alone. Track renames explicitly rather than accidentally resetting history. Record setup and teardown errors even when there was no call phase. Retain failure artifacts after a failed command; reporter failure must not turn a failing test run green.

Cached passes link to the original receipt and do not increase the execution denominator. An empty selection, missing real data or skipped required lane cannot satisfy a milestone. Expected-failure and known-defect outcomes remain distinct from passes. Red TDD evidence is an intentional pre-implementation failure, not a flake or release failure.

## Reliability: compare the same inputs

A flake candidate has conflicting executed outcomes for the same test, product/test/config/data fingerprints and equivalent environment, with no code or input change. Dirty runs without a comparable fingerprint are diagnostic only. A red test on one revision followed by a green test on a fixed revision is not evidence of flakiness.

Show the first outcome and every diagnostic attempt. A later pass never overwrites the initial failure. Separate test instability, product race and environmental failure; until triage establishes the cause, call it suspected instability. Order-dependent failures also identify the order/seed, and parallel failures identify workers and isolation lane.

Report comparable execution count, first-attempt failures, conflicting-outcome groups and quarantined executions with explicit denominators and time window. Do not label one failure as a statistical flake rate or claim a handful of green reruns proves reliability. Ordinary run history is the default signal; repeat runs are a targeted diagnostic. A quarantine remains visible with a stabilization owner and review date; product defects are not quarantined as test bugs.

## Effectiveness: ask whether a test detects the intended defect

| Signal | What it establishes | What it does not establish |
| --- | --- | --- |
| TDD red then green | The new test distinguishes missing/wrong behavior from the implementation for its stated input | Complete coverage or long-term reliability |
| Hand-derived oracle / reviewed contract | An expectation has an independent basis | That the assertion actually detects a regression |
| Targeted fault / mutation kill | A specific wrong behavior is detected at the intended verification | That every mutation class, path or requirement is covered |
| Real defect caught | The test prevented or reproduced a concrete regression | That a never-failing test is useless |
| Escaped defect analysis | A documented gap despite the checks that actually ran | That every passing test is weak |
| Coverage | Changed branches needing inspection | Correct expectations or useful assertions |

Keep effectiveness status per behavior: unmeasured, red-to-green observed, fault detection observed, or demonstrated gap. Never failed is not equivalent to ineffective; always passed is not proof of effectiveness. Approval of a freeze or golden is review metadata, not a fault-detection result.

Mutation reports name the base/head, eligible/sample/run counts, selection seed, mutation classes, killed/survived/invalid/timed-out/unmapped outcomes, baseline status and elapsed time. Keep unknown/invalid/infrastructure outcomes separate from demonstrated assertion kills. A tool that lacks per-test attribution reports aggregate sampled effectiveness only. Do not invent per-test scores from a suite score or compare different mutation scopes as if they were one trend.

## Browser and journey runs

Report these separately. A missing value is `not measured`, never inferred from another row.

| Field | Meaning |
| --- | --- |
| Journeys selected | The IDs the selector or brief picked, with the selector or reason |
| Journeys executed | Count each selected journey whose body the runner shows started. Report skips and pre-start setup failures separately. Mark execution unknown when start evidence is missing. |
| Browser launches | Counted by the runner or fixture. Journey count and browser kinds do not give it |
| Behaviors protected | The distinct behaviors asserted, each with the risk its journey covers |
| Wall time | Measure elapsed time for the whole run. For unattributed time, subtract the duration covered by measured check intervals within the run, counting overlap once. Use summed durations only for known disjoint checks. If overlap is unknown, report attribution as unmeasured. |

A subset receipt names its selection (lane and target, or test IDs) and says it is a subset. Its time and result never stand for the full suite. A saving needs a measured full run on comparable inputs; without one it is `not measured`.

`lanes.py` receipts hold the lane, `target` and executed test results. As of 2026-12-03 they hold no journey selection, browser launch or behavior count, so report those from the native runner or by hand.

## The review report

Generate on demand and at milestones from stored receipts, not by rerunning tests. Show:

- Runtime by profile and level: median and p95 when sample size supports them, sample count, slowest tests/fixtures, queue versus execution, and duplicated input-identical runs.
- Reliability: comparable outcomes, suspected and confirmed flakes, first failures versus retries, order dependence and quarantine age.
- Effectiveness: behavior-to-test ownership, TDD evidence, sampled mutation/fault results, escaped defects and unmeasured areas.
- Maintenance: repeated golden/freeze churn, approval packets missing an independent oracle, duplicate candidates requiring semantic review, and approved replacement links.
- Completeness: last completed milestone and tested tree, excluded/missing lanes, environment coverage and receipt freshness.

Begin with a small native report plus an on-demand summary. Do not build a dashboard, new service or nightly schedule before those records answer a real question. Keep at least the stabilization window of per-test outcomes; configure storage retention and artifact redaction per repo. Never retain employee/client data, credentials, raw environment values or private payloads in reports.

## Acceptance before calling reporting adopted

- A passing run, failing run and interrupted run produce distinct durable records; reporting preserves the runner exit status.
- Two worktrees can record concurrently without corrupting history, and one import of a report cannot create duplicate executions.
- Same-input fail/pass is flagged as suspected instability; fail/fix/pass and intentional TDD red/green are not.
- Skipped, cached, deselected and quarantined cases never inflate passed/executed counts.
- The summary exposes unmeasured effectiveness and sampled mutation scope instead of claiming all-green means effective.

This file specifies the reporting contract. It does not claim all repositories already implement collection or that historical data can be reconstructed. Adoption gaps are recorded in repository-rollout.md.
