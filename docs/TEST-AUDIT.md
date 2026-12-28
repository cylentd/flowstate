# Weekly test audit

## December 28, 2026 (#2406)

Nine missing dependencies affected seven single-file changes. The counts below use the same 366 runnable suites on both sides, including the mandatory core. Each selection stayed scoped.

| Changed input | Suites before → after | Reader added |
| --- | --- | --- |
| `looks_public.py` or `looks_api.py` | 21 → 22 each | `test_looks_public.py` imports both modules. It now runs across the Looks API area. |
| `t3_tool_gate.py` | 47 → 50 | The EA entry, owner naming and standing rotation tests import the gate. |
| `flowstate_core/git_metadata.py` | 113 → 114 | `test_attempt_git_metadata.py` exercises snapshots and verification through the attempt CLI. |
| Testing framework `strategy.md` or `policy_check.py` | 68 → 69 each | The framework installer tests read the installed strategy and load the policy checker. |
| `shared/skills/lead/SKILL.md` | 6 → 7 | `test_lead_instruction_refs.py` reads the Lead instructions. |

On Windows, all nine new cases and five tightened Looks expectations failed before the map edit. All 166 selector tests then passed, including unknown and empty diff fallback. Both JUnit imports (`audit-2406-red` and `audit-2406-green`) came from uncommitted changes on `c091c631b74b`. The importer records no tree identity. These checks measure selection only. They did not run the selected suites or measure time savings.

### Eight more dependencies

Starting from the first fix, these seven single-file changes kept the mandatory core and left testsched out. The counts use the same 366 suites.

| Changed input | Suites before → after | Reader added |
| --- | --- | --- |
| looks_snapshot.py | 22 → 23 | test_looks_timetable_feeds.py builds a real snapshot to check its mock feed. |
| worker_role.py | 47 → 48 | test_standing_rotation.py calls the tool gate for a successor launch. |
| worker_routing_hook.py | 48 → 49 | test_owner_named.py checks named model dispatch through the gate. |
| git_metadata_receipt.py | 113 → 114 | test_attempt_git_metadata.py exercises the verification command. |
| attempt_receipts.py | 113 → 114 | test_attempt_dispatch.py starts and checks worker attempts. |
| Testing skill verdict.py | 68 → 69 | test_land_review_rebase.py records a verdict through the CLI. |
| devserver.py | 29 → 31 | test_devserver_keeper.py reads the server version and test_worktree_sweep_mac.py checks the mounts path. |

On Windows, the eight added cases failed on the missing readers. All 174 selector tests passed after the map change. The JUnit imports audit-2406-extension-red and audit-2406-extension-green cover uncommitted changes on 296397c67d41. These runs checked selection only.

## December 21, 2026

Flowstate’s December 21 audit found six failing cases for three live behaviors and four missing impact edges. The patch fixes those cases and adds checks for checkout settings and the dashboard’s Answer link. The 307-case Windows run below is from the original audit. The [follow-up](TEST-AUDIT-FOLLOWUP.md) records the narrower delivery and the authority work moved to #2022.

## What changed in the audit patch

| Contract | Evidence and correction |
| --- | --- |
| Shell checks keep their order when a later checker is unavailable | An import failure in the optional Git auto-approval checker returned empty output before the suite checker could deny a full-suite request. The dispatcher now loads each checker when it reaches that stage. The isolated adapter test verifies the earlier denial and its exact reason. Two additional adapter cases exercise a broken dispatcher import, including the existing taste-record deny and ordinary-command fallback. All fixtures supply JSON to the adapter without running the payload commands. |
| Routing allow-lists describe what is allowed | Empty model and role lists acted unrestricted. The string wildcard failed at either dimension, and budget mode ignored the global wildcard for inherited targets. A provider-specific rule now requires explicit provider and model, and each dimension requires a list match or the string `"*"`. The top-level wildcard preserves inheritance. Four red cases distinguish the old and new behavior. The checked-in provider/model/role combinations still pass. |
| The dashboard cache follows its inputs | The ledger overrides already separated cached responses. Changing the review evidence directory reused the previous response within the TTL. The cache key now includes that directory. The route test changes each of the three environment settings independently. |
| Scoped selection includes indirect readers | Settings changes add the consolidated shell suite (11 → 12 suite commands). API and snapshot changes add the TTL suite (19 → 20 each). The worker-routing adapter adds the budget suite (42 → 43). Each path still selects a scoped lane in isolation. Existing exact suite-list tests also pin the additions. |
| Checkout configuration, actionable link and Windows process count | Platform PR and matrix checkouts and the adopter CI template now have parsed assertions for a full fetch and disabled credential persistence. The dashboard’s existing exact-answer journey also asserts the anchor’s actual href before clicking. The leaked-grandchild fixture uses the base interpreter for both spawned processes to isolate application process accounting from the Windows virtualenv launcher. The original Windows case also passed in the audit venv, so the fixture change has no reproduced red result on this host. |

The workflow’s separate privacy job checks out the trusted base and fetches the PR ref itself. Its checkout configuration was outside the new assertions. The Windows case still checks one leaked process, a bounded return and the child PID’s termination.

## Disclosures and retired coverage

The ledger has 60 Flowstate revisions and repeats those same 60 hashes under the public checkout label. The first-parent Git window also has 60 commits. Sixteen commit messages contain disclosure lines, with 202 reapproval, 24 tightening and nine assertion-removal lines. These counts include overlapping file-level and entry-level trailers.

| Change | What the diff establishes |
| --- | --- |
| Unified public publish (`deaf15c3`) | The publish message has no test disclosure trailers. Git’s rename-aware diff reports 1,062 additions, 31 deletions, 14 renames and nine modifications. Nine deleted test modules contain 71 named test functions. None of the 71 exact names occurs in the added or destination test files screened. The current preflight suite still covers missing origin. The current provider-fallback suite covers provider-switch outcomes under the new dispatch contract. The current landing suites exercise host policy, stale candidate identity and landing safety. These checks establish overlap. Legacy ledger compatibility, the old Story end-to-end land, role restrictions, linked-worktree cleanup and the documentation contract still need contract-by-contract replacement or retirement review. |
| Dashboard replacement (`f2fd10a1`) | The three former dashboard, Status and usage suites lose 67 function names in the diff, including renamed tests. The patch adds dashboard-page, snapshot and no-free-text suites. Exact-answer navigation, empty states, stale data and keyboard focus have explicit replacements. UI coverage for token-chart geometry and polling, per-scope history, detailed worker/context telemetry and some old panels left with those surfaces. Current route and payload checks still cover usage and the reduced status data. The 114 reapproval lines include aggregate, per-entry and repeated descriptions. |
| Shell consolidation and retired trial (`61ab71ef`) | The two named Neon trials lost 34 test functions and the Windows subprocess suite lost two trial-specific functions. Active dispatch tests cover configured routing and the remaining AST audit covers subprocess call sites. Those checks cover the new stateless contract. They cannot establish parity for the retired one-shot trial claim, its races or its fixed-review rules. The consolidated adapter still had an uncovered failure-order case, reproduced and repaired in this patch. |
| Smaller oracle, fixture and skip changes | Hash-based public labels and collision handling change the oracle across `4e3fb31f`, `f2b43463`, `87460283` and `992644fb`. The tab-shaped fixture was moved to a direct label-pattern assertion in `89961564`, so that case no longer exercises filesystem enumeration. Launch boundary and hijack checks in `86222eb7`, strict UTF-8 in `a3201ebe`, and missing-PyYAML collection in `ae0e3cf7` add or sharpen coverage. `db1d1128` checks trusted-base helper retrieval in the adopter gate. `e5d56d46` moves the queue environment fixture into its sole test module. `86ee41f6` adds two Windows skips for POSIX process-group behavior. |

The escaped failures in `bbe457ba` are recorded in the commit as 12 failures on main, with changes to hook test setup, history URI handling, cache identity, and test collection. The pre-fix execution manifest was unavailable. The maintainer can use that incident as evidence of a full-run escape without attributing it to a specific prior lane. The uncommitted export-public suite reference removed by `ca66247e` was a stale map entry. That commit also restored selection for bug-bounty suites and changed placeholder-rooted rule-path handling.

## Batching and selection costs

The Windows suite inventory has 290 commands, including 283 pytest commands. The local six-worker planner produced 144 batches from that inventory. This is a count of planned batches. Serial islands, shard planning and standalone recovery affect actual launches. The delta of 146 planned groups supplies no wall-time or CPU estimate. CI evidence mode preserves per-suite reporting through its own execution path.

The local batching diagnostics passed in the combined 216-case run. Seven impact assertions failed because their existing exact reader lists needed to include the new dependencies. The final run rechecked the impact suite with those lists updated. The batching cases exercise synthetic interruption and recovery, import isolation, timing attribution and report retention. Successful recovered members do not clear an unreproduced batch interruption.

A change to the runner or an existing impact mapping deliberately selects the entire inventory via the base-map guard, including on this patch. Ledger compaction selected 75 commands, offload selected eight, and the platform workflow selected six. The framework file-lock example selected five via static reader discovery. The four guarded impact additions above are specific edges. Framework dynamic entrypoints and subprocess readers still merit review where exact file mapping cannot establish their selection.

## Freeze manifest and remaining decisions

At the original audit head the manifest had 6,459 entries, compared with 7,045 entries collected from the tracked tree. There were 162 manifest entries with no live counterpart, 60 with changed hashes and 748 current entries outside the manifest. The manifest’s only commit in that history was the bulk publish. The adopter PR gate reads it for tracked frozen paths. The follow-up also compares candidate expectations with the actual tests at the fork, so stale manifest hashes no longer hide edits to landed tests.

The next independent review should trace the bulk-publish removals by contract, starting with fail-closed legacy ledger behavior and linked-worktree deletion/retention, and determine whether the intended contract still requires them. The test audit did not restore or delete tests based on names, hashes, or missing execution history. Windows POSIX skips remain scoped to their reported prerequisite. The Windows-only process case uses an exact count once the fixture controls the executable.

## Evidence and limits

| Recorded run | Cases | Outcome | Pytest summary |
| --- | ---: | --- | ---: |
| Defect reproduction | 76 | 6 failed, 70 passed | 3.18 s |
| First affected-files pass | 89 | 89 passed | 6.91 s |
| Impact-edge reproduction | 4 | 4 failed, 142 deselected | 3.08 s |
| Impact and batching diagnostic | 216 | 7 failed, 209 passed | 53.98 s |
| Final Windows venv affected-files pass | 307 | 307 passed, zero skipped | 20.22 s |
| Original Windows process-count fixture, separate venv diagnostic | 1 | 1 passed | 1.15 s |

The first red run includes an empty dispatcher response that raised while parsing JSON. That failure demonstrates missing deny output. It is distinct from the routing and cache assertion failures. The final lane’s exact dirty input fingerprint was checked before and after execution. Earlier imports identify the verified base and selection, with unknown dirty fingerprints omitted. Each direct pytest invocation wrote a separate JUnit file outside the repository under the local audit directory. The baseline process fixture ran outside the worktree using the audit-base test file. JUnit durations combine runner activity differently from the pytest summary.

The source is the December 14 09:00 PT to December 21 ledger (`2026-12-21-commits.tsv`), through `61ab71ef7aa4e4f0e6422d3043564816cdce9923`. Before this audit, the shared receipt store held nine records and had no executed revision-identified test outcomes in the window. No comparable fail/pass group establishes a flake here. The previous and final runs vary by selection, test inputs or interpreter environment. No elapsed-time saving, historical flake rate, full regression result, macOS/Linux result, CI run, or mutation score was measured. The test lane and disclosures are ready for independent review of the committed diff.
