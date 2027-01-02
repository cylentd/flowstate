# Risk-scoped QA before Story land (Lead section 7)

## When QA requires builder Git metadata proof

Before dispatching QA, the Lead checks the delivered builder ID in the trusted ledger and runs the installed verifier against the original builder worktree. For a repo-local ledger, set `FLOWSTATE_DIR` to the Lead's known ledger directory for this command.

```
python $HOME/.agents/skills/flowstate/scripts/flowstate.py attempt-verify --strict --builder-attempt BUILDER_ID --checkout BUILDER_TREE
```

Require exit 0 and `Git metadata verified against the builder receipt. HEAD contains the starting revision.` Record the output and confirm the clean worktree's full HEAD matches the delivered and reviewed SHA. Give QA that exact SHA. Stop on any mismatch or missing proof. Without `--strict`, a diagnostic can exit 0 with `Git metadata unverified`.

Ancestry shows whether HEAD includes the assigned start. Remote delivery refuses a HEAD that excludes it. Remote import matches the receipt to the assignment and host details. Neither supplies a local metadata baseline. Atomic `attempt-start --remote-environment` intentionally skips that snapshot.

If proof is missing, retain the failed attempt and its evidence. Never backfill a baseline or waive the check. For a fresh build, use a new local [builder attempt](../attempt-receipts.md) with `--kind build --isolated` at the trusted starting SHA, without `--remote-environment`. Have the worker run `attempt-check` in the assigned linked worktree before editing. Keep that branch, commit on top of the start, run the checks and deliver with `attempt-deliver`. Verify the new candidate and obtain review on its SHA.

## QA scope

Run standalone runtime/browser QA on **user-facing UI changes and cross-boundary runnable Stories** where lower-level unit or integration tests cannot prove the live user journey ([ROSTER.md](../../../../ROSTER.md)). Skip standalone `qa-tester`—and record the one-line skip reason in the land note—for docs, config, skills, refactors, internal scripts/CLIs, test-only diffs, and localized bug fixes already covered by deterministic tests.

For a game release, QA and review send the Lead [one combined play list](domains/game.md#release-window-and-checks). It changes how runs are planned, not which checks are required.

In reserve, use Luna for scripted journeys with explicit expected outcomes; under stateless `routing.json`, select an allowed `test` route. Keep QA independent of the builder and reviewer. If a journey needs judgment, have the Lead define the applicable checks before dispatch and retain the independent judgment required by the Story.

After the reviewer passes on a qualifying Story, one independent QA agent uses the running product the way its user would: start it, do the main job end to end, try the error paths the Story names, record each defect with evidence, write nothing in the repo. Art and UI also get a visual review by a checker agent. The brief lists each journey with the cross-boundary risk it covers. QA leaves rule permutations to the lower-level tests; the main job end to end and the Story's error paths still run. The report separates journeys selected, journeys executed, browser launches, behaviors protected and measured wall time, and labels a subset run (testing skill `framework/test-reporting.md`, "Browser and journey runs"). A defect stops the land and goes back to the worker. A QA agent runs `attempt-check` against the real ledger, with no `FLOWSTATE_DIR`: its attempt lives there, and `attempt-*` and pure reads are allowed without an override. For any other ledger command it exercises, it first sets `FLOWSTATE_DIR` to a temporary folder: `flowstate.py` refuses a worker's ledger write without it.
