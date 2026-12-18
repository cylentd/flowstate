# Proof by change type (Lead section 2)

A worker's "done" is a claim. Each Story names its change type in the brief, and the worker returns the evidence that type needs. The reviewer fails a report whose evidence is missing or does not match the type.

| Change type | Evidence the worker returns |
|---|---|
| **Bug fix** | A test that reproduces the bug, seen failing on the old code, then passing. A test that cannot be made to fail on the old code has not found the bug. |
| **Feature** | The AC tests, each seen failing first. (A runnable Story also gets independent QA after review, `qa.md`; the worker does not run it.) |
| **Refactor** (no behaviour change) | Fingerprints: the touched tests' outputs or end states before and after, all equal. Name what was hashed or compared. |
| **Visual** | Before and after captures at the same size, camera and settings, which the worker opened and checked before reporting. Name the folder. |
| **Performance** | Old and new runs interleaved, same machine and settings, at least 3 each. Report the worst frame or p95, not only the mean, and the run-to-run spread. A delta inside the spread is no result. A test-file speed cut: the `ab_time.py` verdict line (5+5 interleaved, process-tree CPU seconds, median at least 5% lower, at most 1 of 25 pairs out of order, wall median at most 1.25x). Wall time alone is no result on a shared machine. |
| **Tool, check or script** | The command's final verdict line, quoted. An exit code alone is not a verdict. |
| **Removal** | Every removed name searched for across the repo, with the real entry point started once (not only the test harness). |

A Story that mixes types returns the evidence for each.

If the diff changes authentication, authorization, external input handling, or sensitive data handling, name the affected boundary in the Story AC and carry it into the existing independent review. Specify who or what can cross it, the forbidden outcome, and a check through the changed entry point. For account-scoped reads, exercise both the owner's permitted read and a second account's denied read using test accounts. For a logging change, check captured output with a synthetic secret. The reviewer inspects the diff for triggers the brief missed and verifies the evidence against the named outcome.

When changing Flowstate instructions governing split ownership, retry, or resume, compare fresh decisions using the [recovery evaluation](../evals/recovery/README.md).

For UI acceptance, use the task and constraints from the [UI scope](../../flowstate/SKILL.md#ui-scope). For a substantial redesign, open the linked pre-build target alongside the build at matching viewports and note material differences. Verify the task in the working UI; neither image proves keyboard access, persistence or navigation.

## Review command inspection

Read the changed tests, build files and scripts that a review command, test collection or setup can execute. Follow changed entry points into the helpers and hooks they call. Check for unexpected shell commands, network calls, and writes outside the worktree or the test's owned scratch directory.

If an effect is unexplained or exceeds the brief, leave the affected command unrun. Report the file and line, the effect, and the unverified done-condition. Continue with independent read-only checks or an isolated check that cannot trigger the effect. Record the evidence from the check that actually ran.

## Evidence check

The worker runs this before reporting, and the Lead runs it again before dispatching a review. The Lead applies [Review command inspection](#review-command-inspection) before running this or any other precheck that can execute candidate code. Report a blocked gate as unverified and stop before dispatch. The evidence check reads the worker's checkout, where untracked captures live:

```
python $HOME/.agents/skills/testing/scripts/land_gate.py --repo <worktree> --base origin/main --only evidence --builder-attempt <builder-id>
```

Exit 0: go on (a repo with no `evidence` block prints "not configured"). Otherwise the printed causes go back to the worker. The block's schema is in the testing skill, section 4. A change with nothing to look at carries an `Evidence-Exempt: <reason>` commit trailer, which the reviewer judges.

Use the builder ID from the ledger and run the installed script. For a repo-local ledger, set `FLOWSTATE_DIR` to the Lead's known ledger directory for the command. A legacy receipt reports Git metadata as unverified.

## Diagnose before fixing

Every bug and performance brief carries this line:

> Name the cause with evidence (a failing test, a trace, a measurement) before changing code. If it does not reproduce, say so and stop; do not guess a fix.

Write the Lead's own idea of the cause as a hypothesis ("may be X; measure it"), never as fact. A worker handed a cause tends to confirm it.

## Not checked

Every worker report ends its self-check block with `Not checked:`, listing what the worker could not verify (a device, the real GPU, a live service, a path it could not reach), or `none: <reason>` (a bare "none" fails the review precheck). The Lead copies a listed `Not checked` into the land note. The reviewer probes a `none: <reason>` on a Story with a QA, visual or performance claim it cannot confirm itself.

## Domain packs

A repo's `flowstate.json` may list `domains` (for example `["game"]`). Packs: `game`, `sim`, `web-ui`, `poller`, `saas-api`, `cli-sdk`. For each one, read `domains/<name>.md` next to this file before writing the Story's ACs. A pack adds evidence rows, brief lines, review traps and QA steps; it never removes a row above. An unknown domain name: note it in the ledger and go on with this file alone.
