# Proof by change type

A worker's "done" is a claim. Each Story names its change type in the brief, and the worker returns the evidence that type needs. The reviewer fails a report whose evidence is missing or does not match the type.

| Change type | Evidence the builder returns |
|---|---|
| **Bug fix** | A test that reproduces the bug, seen failing on the old code, then passing |
| **Feature** | The done-condition tests, each seen failing first. A runnable Story also gets independent QA after review; the builder does not run it |
| **Refactor** (no behaviour change) | The touched tests' outputs or end states before and after, all equal. Name what was compared |
| **Tool, check or script** | The command's final verdict line, quoted. An exit code alone is not a verdict |
| **Removal** | Every removed name searched for across the repo, with the real entry point started once |

A Story that mixes types returns the evidence for each.

## Security boundary

If the diff changes authentication, authorization, external input handling or sensitive data handling, the brief names:

- the boundary, and who or what may cross it;
- the forbidden outcome;
- a check through the changed entry point that shows the permitted case passing and the forbidden case refused.

For account-scoped reads, use two test accounts: the owner's read succeeds and the other account's read is refused. For a logging change, log a synthetic secret and check the captured output. The reviewer looks for triggers the brief missed and runs the check itself.

## Diagnose before fixing

Every bug and performance brief carries this line:

> Name the cause with evidence (a failing test, a trace, a measurement) before changing code. If it does not reproduce, say so and stop; do not guess a fix.

Write the Lead's own idea of the cause as a hypothesis ("may be X; measure it"), never as fact. A worker handed a cause tends to confirm it.

## Not checked

Every worker report ends with `Not checked:`, listing what the worker could not verify (a device, a live service, a path it could not reach), or `none: <reason>`. A bare "none" goes back to the worker. The Lead copies a listed `Not checked` into the land note.
