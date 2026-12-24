# Land the approved change

These rules apply to agent-led landing in every repository, including those that use a Python or PowerShell land script, testsched, `git land`, exports or local-only merges. The repository owns its required checks and approval rules.

## Public delivery policy

Default to `delivery: "pr"`. Push the reviewed branch, open a PR and require the `pr-gate` check alongside repository CI and reviews. Rebase merge the verified head or enqueue it in GitHub Merge Queue and wait for the merge group checks. Verify the result on the remote base. A blocked PR stays open.

Install [the workflow template](templates/flowstate-pr-gate.yml) under `.github/workflows/` with [the gate](../scripts/pr_gate.py) on the base branch before requiring it. In production, enforce the gate through a GitHub required workflow ruleset sourced from a protected branch. A PR can otherwise replace its own workflow with a passing no-op.

Also install [the CI template](templates/flowstate-ci.yml) as `.github/workflows/flowstate-ci.yml`. It installs pytest, plus the pip requirements file named in `REQUIREMENTS_FILE`, then runs your `TEST_COMMAND` on a hosted runner for every PR and merge group. Set both values in the copy; the command also sees `BASE_SHA` for scoping. Require its `Flowstate CI` check next to `pr-gate`. The Flowstate repository's own leak scan and suite runner stay in its platform workflow, because they read Flowstate's scripts and impact map.

On `pull_request`, check size, ownership and test disclosures. Read generated-file attributes and scope definitions from the merge base. On `merge_group`, check disclosures against the combined head. A batch can include multiple scopes and exceed the per-PR size cap.

Run locally from the repository root with full history.

```sh
python scripts/pr_gate.py --base origin/main --head HEAD
```

| Handwritten additions | Result |
| --- | --- |
| Below 1,200 | Pass |
| 1,200–2,500 | Warning |
| Above 2,500 | Split the PR |

Keep each PR within one declared scope. Unmatched paths such as root documentation can accompany that scope. For existing tests, disclose the change in a commit footer with `Test-Tightened: path::entry reason` or `Test-Reapproved: path::entry reason`. For assertion loss use reapproval and add `Assertion-Removed: reason`.

Opt into `delivery: "direct"` only for an authorized local fast path through the repository land script. Preserve required checks and branch protection. These settings describe the team's delivery policy. The existing Flowstate runner below detects host policy independently and cannot enqueue a PR.

## Start with the blockers

When implementation is complete or the owner asks to land, stop development. State the approved outcome, the branch/base, the diff being shipped and the required checks. Inspect the full branch diff and the repository landing command before editing. Run the cheap preflight before expensive suites:

```text
python ~/.agents/skills/testing/scripts/bounded_land.py preflight --repo <worktree> --base origin/main --builder-attempt BUILDER_ID
```

Use an absolute path in shells that do not expand `~`. Finish and commit already-approved work first if the preflight reports a dirty tree. The preflight changes nothing and does not grant commit, push, merge, publication or test-reapproval permission.

Use the installed runner and replace `BUILDER_ID` with the builder ID from the trusted ledger. For a repo-local ledger, set `FLOWSTATE_DIR` to the Lead's known ledger directory. Legacy receipts and non-attempt runs report Git metadata as unverified. For a standalone comparison, run installed `flowstate.py attempt-verify --checkout <worktree> --builder-attempt BUILDER_ID`.

The receipt covers common Git config, hooks, info attributes and excludes from reservation. It covers isolated worktree config from check-in and shared worktree config from reservation. External config includes, custom hook directories and unmanaged Git commands are outside this check.

A failed gate is a concrete blocker. Fix only what is required to ship the approved outcome. Do not add refactors, reorganize historical helpers, redesign tests, polish UI, or repair unrelated legacy debt while landing. If the blocker requires that expansion, report the exact finding and proposed correction before doing it. Never skip a gate or reclassify a file to hide a finding.

## Show test changes in the ask

Disclose deleted, loosened or rewritten landed tests in Git. Run the configured freeze and assertion checks; ask only if the repo explicitly requires a token or a behavioral decision remains unresolved. Do not turn a disclosure into a second landing approval.

## Run the existing landing command

For repositories with impact-based selection, inspect the selector's explanation during preflight. If a recent landing ran everything because a path had no owner, replay its pre-build diff against the base map. Add exact path-to-suite rules in the owning repository only after checking which suites depend on those paths; regression-test the selected suites and the unknown-path fallback. Do not classify every Markdown file or launcher globally as low risk. For unknown files, run core for plain prose under explicitly designated documentation roots; retain full coverage for unknown executables or unbounded dependencies. For an isolated boolean freeze.approvals toggle, compare committed policy contents against the merge base and run freeze, disclosure and base-policy tests. Any wider policy edit or selector change still runs full regression.

For a repository adopting selection, wire its base-revision map into both branch checks and the final test step; keep an independent full regression at the project's required milestone. Flowstate's `.testsched.json`, `scripts/impact.py` and `scripts/impact.json` show the wiring. The workflow transfers across repos; filenames, test dependencies and mandatory checks do not. Preserve full checks until the repo passes a historical replay.

Wrap the repository command in the shared runner. It works independently of where the repository lives:

```text
python ~/.agents/skills/testing/scripts/bounded_land.py run --repo <worktree> --base origin/main --builder-attempt BUILDER_ID -- python scripts/land.py --yes
```

The command after `--` is the repository's documented command. Flowstate's `python scripts/land.py --yes` selects the route from GitHub's effective policy. Use the [T3 landing adapter](skills/flowstate/adapters/t3-landing.md) for host-managed PRs. A PowerShell repository may use `powershell -File scripts/land.ps1 -Yes`. Include the consent flag only for an authorized land.

Flowstate uses the PR path when Actions is enabled and GitHub requires up-to-date checks. A ruleset must have no bypass actors. Classic branch protection may exempt admins (Owner, 2026-12-24): the runner still merges only a PR that GitHub reports as `CLEAN`, but with an admin login GitHub no longer refuses a merge when main moves in the last moment. The runner then reports the wrong first parent after the merge. Never use `--admin` to skip checks unless Owner asks for that merge. The PR head must be a single commit on the checked base, and `--prepare-pr` squashes a multi-commit branch that is not yet pushed. This makes any intervening base commit invalidate freshness. Update a PR onto main only when it is next to merge, then repeat the affected checks, so reviews are not repeated after every merge. Keep the repository's merge method. The standalone command accepts `--merge-method` and otherwise selects an enabled method in the order merge, squash, rebase. A blocked PR stays open. Resume with the same head once required checks and reviews pass. Confirm the merged commit's first parent and tree match the checked base and source.

The Flowstate repository runner uses a direct fast-forward when GitHub confirms the base has neither branch protection nor active branch rules. Actions disabled and unprotected bases both make explicit PR modes refuse. Unknown settings, applicable host requirements and a required merge queue stop automatic fallback. This runner has no queue integration. For separately authorized direct-to-main landing, use `python scripts/land.py --direct --yes`. Direct landing checks the rebased branch and pushes the verified SHA only while the remote ref still matches the checked base. A lost push race gets one reconciliation attempt. Conflicts stay in the worktree for resolution. A repository that uses `git land` directly keeps its required tests and approval rules.

GitHub policy endpoints and branch-protection behavior verified 2026-12-05. [Actions permissions](https://docs.github.com/en/rest/actions/permissions) · [Effective rules](https://docs.github.com/en/rest/repos/rules) · [Protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

The runner rejects a dirty/default-branch checkout, runs the configured shared gate early using the base configuration, preserves downstream exit codes and leaves the repository final gates in place. It does not replace rebase/retest handling, independent review, frozen-test approvals, source/export ordering or deployment verification.

## Keep one correction batch and one stable review

- Reuse evidence only when all recorded inputs match. A prior pass, an unchanged command name or a deployment is not proof of a matching tree, environment and dependency set. If fingerprinted evidence is unavailable, run the required check.
- Run the affected cheap checks during required corrections. Batch all known corrections before the final independent review; do not use successive reviewers to discover requirements or adjudicate unwritten tuning.
- Review the stable full diff against the base, including earlier commits. Any content change invalidates the affected evidence and exact-diff verdict. Continue corrective review only under `orchestration-budget.md`; do not seek a different reviewer just to get a pass.
- Do not automatically run full regression or mutation for every worker, backup push and land. Run them at the configured milestones, preserving mandatory repository/upstream checks.

## Report at five minutes

The agent owns the checkpoint from the start of the landing request, including preparation and review. After five minutes, report what passed, the current phase, the actual blocker or still-running command, and the next required action. Repeat while work remains; do not silently expand scope.

**Land slot (#1530, #1665).** Overlapping suites in one repo ran about ten times slower, so `bounded_land.py run` takes a per-repo slot (`land_slot.py`) before the repository landing command, and the nightly full regression takes that repo's slot without blocking other repositories. One slot per repo by default; set `LAND_SLOTS=N` for more. A waiting run prints the holder's PID and polls every 5 seconds; a slot whose owner died frees itself. The time spent waiting is not suite time, so set the caller's background time limit above the expected wait.

Launch Lead `bounded_land.py run` commands in the host background with a two-hour limit (`7200000` ms where the host accepts milliseconds). That limit covers the slot wait and the land. Keep reporting at each five-minute checkpoint.

The runner prints a checkpoint while its subprocess is still running, across both preflight and repository execution. This is a progress report, not a timeout, permission to stop tests, a guarantee of a five-minute finish, or a waiver. It cannot diagnose a test from silence: inspect the process output and report uncertainty honestly.

An interrupt stops the owned subprocess tree and returns a failure status. A remote push may already have completed: verify the repository and remote refs before retrying. If cleanup cannot be confirmed, the runner reports the owned PID rather than claiming that nothing remains.

After a hard termination, use `bounded_land.py reconcile` with the same `AGENT_TIMELOG` setting as the interrupted run. A subsequent `bounded_land.py run` also reconciles pending journals for that log. Reconciliation leaves live runs alone and preserves an outcome already recorded for the interrupted run. If the outcome was never recorded, it adds `killed` to `lands.jsonl` with the reconciliation time and the last recorded stage. The interruption time and total duration remain unknown.

The bounded runner publishes the child PID before releasing the phase command. If the runner dies before publication, the launcher exits without executing the command. Recovery separates a torn log tail from the next outcome and keeps the journal until the outcome is written.

## Make experiments deliberately changeable

Before development, record the experiment acceptance contract in the repository plan: isolated paths, the safety behaviors that must stay tested, adjustable tuning, evidence gaps and what requires full production acceptance. Safety includes crash/finite-value handling, input cancellation, resource cleanup, load/error paths and export isolation where applicable.

Values such as movement speed, bounce strength, poses and spawn rates are tuning unless the owner deliberately freezes them. Update their tests only with an explicit approved behavioral delta and an independent oracle. A changed expectation is not evidence that the new behavior is correct.

An experimental lane must be explicitly approved/configured under the existing base-policy rules. There is no universal `--experiment` bypass. Publishing or integrating an experiment runs every production boundary check the repository requires. Historical capture scripts are manual evidence tools unless deliberately adopted as regression tests; that distinction is not permission to move a failing test out of lint.

## What is enforced

Shared instructions govern agent scope, checkpoint reporting and review order. The runner enforces early preflight, subprocess checkpoint output and exit propagation only when used. Existing Git hooks and repository scripts retain their own guards. This policy does not claim that unwrapped manual commands, copied scripts, CI jobs or inactive hooks have acquired new mechanical enforcement.

## Land a gate change before the config that uses it

Land the gate change first, or point `TESTING_SKILL` at the branch's scripts folder for that one land. A land runs the gate installed from `main` (`~/.agents/skills/testing/scripts`), so a branch that changes the gate and also a `.testing.json` using the new feature fails on the old gate.

```powershell
$env:TESTING_SKILL = "<worktree>/shared/skills/testing/scripts"
python "<worktree>/scripts/land.py"
```

## Git procedures and recovery

- Keep the default branch pristine. Never leave uncommitted work on it. Branch on the first edit of any task, quick fixes and doc tweaks included. A global pre-commit hook (`git-hooks/pre-commit` in this repo, wired via `git config --global core.hooksPath`) enforces this by refusing any commit made directly on `main`/`master`; the error message names the escape hatch (`git commit --no-verify`) for the rare repo where that's actually wanted.
- Follow the delivery authorization in the global Git hygiene rules. Read-only or draft requests are not permission to land. Never skip hooks or signing.
- Before opening a PR or merging, review the full branch diff against the base (`git diff --stat <base>...HEAD`), not just the last commit. Earlier commits ride along.
- Squash a multi-commit task branch to one commit before it merges. Per-task commits help during development but are noise afterwards. Rebase onto `origin/<base>` first (`git rebase --no-update-refs origin/<base>`; global rebase.updateRefs would move stacked branches), then squash via a `git reset --soft origin/<base>` call and a separate `git commit` call; the compound-command hook blocks `&&` chains other than add/commit/push. The order is the rule: a soft reset keeps the branch's whole tree, so on a branch cut before `<base>` moved, the squash commit silently reverts everything `<base>` gained (agent-config d8b0e57, 2026-09-26, deleted three job scripts that way). Before landing, `git diff --stat origin/<base> HEAD` must list only the branch's own files.
- `git land` runs `scripts/stale_base.py` after its ancestor check: a branch that removes lines or files `origin/main` gained after the branch was cut (soft-reset squash on a stale base) exits 5 and says "rebase onto origin/main"; a warning only until 2026-12-07 (Owner, 2026-11-29). Each `reset: moving to` entry in the branch reflog that a commit on the reset target followed is checked against its own cut, `merge-base(tip before that reset, reset target)`. The commit is then found in `origin/<base>..HEAD` by patch-id, so a later rebase (plain, `--onto`, or a no-op) or a re-commit still carries it. A finding stands only while HEAD still removes those lines. A hidden line counts per hunk, only where the diff from the old tip (the branch tip before that reset) to the commit leaves the hunk's replacement lines alone, or the hunk has none (a pure removal): a soft reset keeps the old tree, so its lines are unchanged. A hard reset plus an edit of main's line adds the replacement, so a follow-up fix to just-landed work after `git reset --hard origin/main` passes, even when the new text (a blank line) also sits elsewhere in the old tip. With no reset entry (a clone, an expired reflog) the cut is `git merge-base`, which cannot see a stale squash. A fresh T3 worktree does have a branch reflog. A `Replaces-Main: <what, why>` trailer passes it but needs Owner's recorded yes, which the guard cannot verify and says so.
  - **Deliberate removal.** A refresh that deliberately deletes a line main just gained (reset onto `origin/<base>`, then drop it) looks the same as a stale squash: nothing there tells a drop from a hidden line. Add `Replaces-Main: <what, why>`, which needs Owner's yes.
  - **Limit 1, conflict-rebased stale squash.** A stale squash rebased with a conflict resolved by hand changes its patch-id, so the guard no longer finds the commit and passes it.
  - **Limit 2, content-changing reword.** A reword that also changes the squash's content (a second reset and a different tree) escapes the same way.
  - **Limit 3, squash that also edits the hidden hunk.** A stale squash whose commit also changes the lines where main's were removed (soft reset, then an edit beside or over them) adds new lines to that hunk, so the guard reads it as an edit and passes it. A squash that only keeps the old tree is still refused. The pass includes a fill made of text the old tip already holds, such as a blank line: the guard compares by diff against the old tip, not by text, so any added line in the hunk counts as an edit. Known limit, pinned by `test_limit3_stale_squash_filling_the_hidden_hunk_with_old_tip_text_passes`; the guard is unchanged.
- Finish each task branch from its own worktree using the repository's landing command. The legacy `git land` alias fast-forwards remote and local `main` and deletes the feature branch. It exits 3 when the branch lacks the remote base and 2 when it loses a push race. Its queued runner rebases, re-tests and retries once on either.
- Pass `--yes` (`-Yes` on PowerShell wrappers) for an authorized implementation or landing request. The flag confirms the scoped land. Release, policy overrides and repo-specific approval each retain their own authorization.
- In a repo whose `.testing.json` requires a verdict, the land gate refuses a diff that changes source until the `reviewer` agent (or Owner, `--by owner`) has recorded a pass for that exact diff with the testing skill's `verdict.py`. Any content change, whitespace included, voids it.
- The global pre-push hook refuses a rewind or deletion of `main` on GitHub. When the pushed revision has `scripts/land.py` or `scripts/land.ps1`, the hook requires the marker set by a land runner, `ts.py` or an authorized scheduled job. `git push --no-verify` remains a user-only escape hatch.
- A rebase conflict in source is the agent's to resolve, not a reason to stop: parallel sessions on one repo are the norm, and the merge is cheap to redo while the tests are what make it safe. Both sides added things (imports, nav entries, CSS rules): keep both, re-run the tests, land. Both sides changed the same logic: merge, re-run the tests, show the user the merged code before landing. Tests fail on the merged tree: stop and report, since that is a real conflict in behaviour. Generated files are never merged: take either side and rebuild.
- A feature split across repos lands producer first (sample-api before worker-app). Record the pair on the consumer branch: `git config branch.<b>.description "pairs sample-api:<b>, lands after it"`. `git work` (alias -> `scripts/work.ps1`) shows every open branch, its pair, and whether it can land.
- Force-push only when explicitly asked.
- Screenshots and video never go in git (Owner, 2026-11-20). Every worktree checks out its own copy, so 124 demo-app worktrees each carried 2.8 GB of committed captures and filled the disk. Test and review captures live in `~/.agent-land/captures/<project>/<repo-relative path>`; a repo commits only small text receipts (receipt.json, GATE.md) and the images it ships. A ledger `--capture` path points into that store.
- Personal tool ignores live in `git/ignore`. The installer writes it to `~/.flowstate/gitignore` and points Git's `core.excludesFile` there only when the user has none: an existing `core.excludesFile`, or an existing default `$XDG_CONFIG_HOME/git/ignore` (`~/.config/git/ignore`), is kept and the installer prints how to append Flowstate's patterns. Fix personal artifacts or personal ignore entries committed to a project repo.
- `pull.ff=only` is set globally. To refresh a clean checkout: `git -C <repo> fetch` then `git -C <repo> merge --ff-only @{u}`. Report, without touching, any dirty or diverged repo.
