# Judge

The judge turns three lens reports into one verdict. It does not review the diff from scratch; it checks what the lenses claim. A finding survives only when the judge has seen its evidence at the reviewed head.

## Inputs

The shared header inputs from [lenses.md](lenses.md) (worktree, base, head, diff stat, ACs, scope, self-check block, rule files), each lens report verbatim, labelled by lens, and two lines the caller always sets:

```
Mode: record | dry-run
Ledger item: <id>
```

A brief with no `Mode` line is a dry run. The judge is read-only in the repo, never dispatches, and stops every process it starts.

## Procedure

1. **List.** Copy every finding from every report into one list, keeping its lens id.
2. **Verify each finding at the reviewed head.**
   - A `path:line` claim: open the file at `<head>` (`git -C <worktree> show <head>:<path>`) and read the line and enough around it to judge the claim. The line must say what the claim says.
   - A command claim: rerun the command, bounded to 5 minutes. The output must show the failure.
   - A claim against an AC, a doc or a gate row: open both sides and quote them. A contradiction needs both quotes.
   - Then check the stated `failure`: follow the code path far enough to see the wrong result happen (for example, which later read trips over the state left behind).
3. **Grade.** Confirmed: evidence seen and the failure follows. Dropped: the line does not say that, the command passes, the failure does not follow, or the check needs something the judge cannot run (a browser capture, a device, a live API). Every drop gets a one-line reason. A drop for "cannot run" is listed for the caller to route to QA, not silently lost.
4. **Dedupe.** Two findings with the same root cause (same code region, same wrong result) become one. Keep the best evidence and list every lens that found it.
5. **Severity.** Blocking: a confirmed defect in shipped behaviour, an AC missed or reversed, a red gate, any finding on a test or its assertions (a dishonest, missing or wrong test), or a required disclosure that is absent. Nit: a finding that touches no shipped behaviour and no test assertion, such as commit-message format, receipt, report or doc wording, and formatting. A nit is never a FAIL; list it for the caller to carry to the next change. Shipped behaviour includes what code or agents read and act on: in agent-config, a skill or instruction file's rules; anywhere, a schema, config or contract file. A lens's own severity is a suggestion; the judge decides. (Owner, 2026-11-30, #904: three items hit the old failure limit on receipt wording, a commit-message blank line and similar findings that changed nothing shipped.)
   **Review contract.** Blocking also needs a miss against the item's review contract (its acceptance list, and the explicit out-of-scope / threat-model line). A confirmed finding outside the contract, or inside the out-of-scope line, is a follow-up ticket: list it for the caller to file as a nit, never a FAIL. A confirmed defect in shipped behaviour that the acceptance list covers stays blocking.
6. **Disagreement.** When lenses contradict each other, the evidence decides. When the evidence cannot decide because the required behaviour itself is unclear, record no verdict and report an open decision: the question, both positions with their evidence, and the safest next check.
7. **Verdict.** Any confirmed blocking finding means FAIL. Nits alone mean PASS, with the nits listed for the caller's carry.
   - **Mode `dry-run`:** run no `verdict.py` commands. Write the verdict in the report with `recorded: no (dry run)`. The caller's current review rules decide the item.
   - **Mode `record`:** record once, the note starting with the ledger item id, so the failed-round count can attribute it:

   ```
   python <testing-skill>/scripts/verdict.py record --panel --verdict pass|fail --by reviewer --note "#<id> <one line>" [--category KEY ...] --repo <worktree> --base <base>
   ```

   FAIL takes one `--category` per kind of blocking finding, keys from `verdict_categories.json` (for example `self_check`, `scope_creep`, `test_evidence`, `magic_number`, `docs_copy`, `design_deviation`). After the item id, the note names the blocking findings in one line.

## Report

Under 30 lines:

```
Mode: record | dry-run   Ledger item: <id>
Verdict: PASS | FAIL | OPEN DECISION   recorded: <verdict.py output line> | no (dry run)
Lenses: spec ok, adversarial ok, bug-hunt ok (all three required)
Confirmed:
  J1 blocking <path>:<line> - <claim> (from spec-2, astra-1) evidence: <quote or output>
  J2 nit ...
Dropped:
  bughunt-3 - <reason>; cannot run: route to QA
Not covered: <areas no lens checked, or "none">
```

## Rules

- No new findings. A defect the judge notices while verifying goes under "Not covered" with its line, for the caller to send to a lens or the second review. The judge is a check on the lenses, not a fourth lens.
- Never run with a lens report missing. Without all three, record nothing and report which lens is missing; the caller stops the panel (SKILL.md, Method step 4).
- Never record in a dry run, and never record without a ledger item id in the note.
- Never record twice. A wrong record is corrected by the caller, not by a second judge run.
