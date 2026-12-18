---
name: review-panel
description: Review a finished branch before it lands. A no-model precheck, a short AC-vs-diff check, then a three-lens panel (spec and architecture, adversarial correctness, bug hunt) run in parallel, and a judge that re-verifies every finding and records one verdict. Also covers what follows a verdict - the review contract, nit carry, the scoped second review, and the two-round scope narrowing.
when_to_use: A Lead or main thread has a branch whose worker reported done and needs its first review verdict; "run the review panel", "review this branch before land"; a failed panel's fix is back and needs a second review or a carry. Not for product code review outside a delivery flow (/code-review), not for reviewing agent files as written (/skill-review), not for writing tests (testing), and not for UI looks or QA, which run after a pass.
argument-hint: "[branch-or-worktree]"
---

Input: $ARGUMENTS, the branch or worktree to review. The caller is the thread that dispatches workers (a Lead, or a main session). Lenses and the judge are its workers; none of them dispatches anyone. In commands, `<skill>` is this skill's folder and `<testing-skill>` is its sibling `../testing`, both as absolute paths.

## Routes

Read the user's routing doc first (the Flowstate user config's `routing_doc`).

- **Operational use requires the routing doc's review-panel row.** The row names the concrete models.
- **Without that row, dry runs only.** Every judge and second-review brief carries `Mode: dry-run`, so no verdict is recorded, and the current single-review, re-review and cross-family rules in the lead skill and the routing doc decide the item.

Use the [hybrid review route](../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators) for each T3 verdict or re-review. The panel row must also allow every lens to run across the builder's provider family at Medium. Resolve the route before starting the panel. If any required lens is unavailable on that route, use the Lead's single-review path when it is available.

| Role | What it does | Route |
|---|---|---|
| Precheck | Gates, scope, ACs, self-check block | `<skill>/scripts/precheck.py`, no model |
| AC check | Each AC against the diff | Panel route |
| Spec lens | Spec fit, architecture, test honesty | Panel route |
| Adversarial lens | Correctness, edge cases, breaking inputs | Panel route |
| Bug-hunt lens | `/code-review medium` on the branch | Panel route with the required skill |
| Judge | Re-verifies, dedupes, records the verdict | Routed reviewer at Medium |
| Second review | Fix delta plus the judge's findings | Routed reviewer at Medium |

## Review contract

Every item states its review contract before the build: an acceptance list plus one explicit out-of-scope / threat-model line (what this change does not cover or defend). The brief carries both. The panel FAILs only on a miss against that contract. Any other finding becomes a follow-up ticket: the caller files it and carries it as a nit, and it never blocks the land. If the item has no contract, the caller writes one from the ACs before the panel starts.

## Method

Include [Review command inspection](../lead/reference/proof.md#review-command-inspection) in briefs for the AC check, every lens, the judge and the second review. It applies before a reviewer runs or reruns any repository check.

1. **Precheck, no model.** The panel caller applies [Review command inspection](../lead/reference/proof.md#review-command-inspection) before running the precheck. Read the precheck, the land gate it selects, and their changed executable dependencies before any of them runs. The precheck prefers the candidate worktree’s gate. If inspection blocks the command, report the gate as unverified and stop the panel. Otherwise run:

   ```
   python <skill>/scripts/precheck.py --repo <worktree> --base origin/main --scope <path> --acs <story-file> --report <worker-report-file> --builder-attempt <builder-id>
   ```

   Use the builder ID from the trusted ledger. For a repo-local ledger, set `FLOWSTATE_DIR` to the Lead's known ledger directory. Omit the builder ID for a non-attempt review and report Git metadata as unverified. Repeat `--scope` once per scope path. Exit 0 passes. Exit 1 prints each reason: send them back to the worker and stop here. Exit 2 is a setup error: fix the call. A precheck fail is not a review and counts 0.
2. **AC check.** One worker with the "AC check" brief in [lenses.md](reference/lenses.md). An AC with no matching change, or a change no AC asks for, goes back to the worker. Counts 0.
3. **Panel.** Start all three lenses at once, each with its brief from [lenses.md](reference/lenses.md) and the same inputs: worktree path, base, head SHA, `git diff --stat`, the Story ACs, the scope paths and the worker's self-check block. Never pass a summary of the change; each lens reads the diff itself.
   - **T3 host:** call `orchestrator_capabilities` once before the first delegate. Use each lens's routed provider and model with the current harness's dispatch tools. Follow each delegate's `next`.
   - **Other hosts:** start the three workers in parallel with whatever the host offers, model named on each.
4. **All three reports, or no verdict.** A lens that crashes or returns no report gets the routing doc's fallback once. A lens that fails on a provider limit or quota, reports itself unavailable, or fails its fallback stops the panel: no judge, no verdict. Report which lens failed and why to the caller's owner. A lens is never skipped.
5. **Judge.** One routed reviewer with [judge.md](reference/judge.md) as its brief, the three reports verbatim, and the same inputs as the lenses. Include `Mode: record` when the routing doc has the review-panel row or `Mode: dry-run` otherwise, plus `Ledger item: <id>`. The judge re-verifies each finding at the cited line or by rerunning the cited command. In record mode it records one verdict with the item id at the start of the note.

   ```
   python <testing-skill>/scripts/verdict.py record --panel --verdict pass|fail --by reviewer --note "#<id> <one line>" [--category KEY] --repo <worktree> --base origin/main
   ```

   Its report is the verdict, the confirmed findings with ids, and the dropped findings with reasons. Keep the report; the fix brief and the second review use its finding ids.
6. **After the verdict.** See below.

## After the verdict

| Judge result | Next step | Counts as a failed round |
|---|---|---|
| PASS | Land per the caller's land rules (QA first where a product runs) | 0 |
| Recorded FAIL | Fix brief to the worker, quoting the confirmed findings by id | 1 (the panel) |
| Fix touches only commit messages or the repo's `verdict.nit_paths`, 20 lines or fewer | Caller makes the fix, adds a `Nit-Fixed: <what>` trailer, runs `verdict.py carry --from <reviewed head> --note "<what>"`, and notes it in the ledger | 0 |
| Fix touches anything else, or the carry refuses | Route a second reviewer based on the builder of the fix. Use the brief in [lenses.md](reference/lenses.md) with the fix delta `git diff <judged head>..HEAD` and the judge's findings. | 1 on recorded FAIL, otherwise 0 |
| Open decision (the judge cannot settle the required behaviour) | No verdict. The caller asks the owner with the judge's evidence | 0 |

**Nits and findings outside the review contract never fail and never count.** A finding that touches no shipped behaviour and no test assertion (commit-message format, receipt, report or doc wording, formatting) is a nit per the judge's severity rule: the caller records it in the ledger note and carries it to the item's next change. Test findings still fail. In agent-config, a skill or instruction `.md` holds rules agents act on, so a finding that changes one of its rules is blocking; wording that changes no rule is a nit. `verdict.py carry` still refuses an instruction `.md`, so a nit there waits for the next change.

**Second failed round: narrow the scope automatically.** Start no third round on the same scope and no redesign loop. The caller lands the part that passed (the ACs with no confirmed finding), files the rest as follow-up tickets quoting the judge's finding ids, and notes both in the ledger. If nothing passed, report cause and evidence to the caller's owner ([failed-reviews.md](../lead/reference/failed-reviews.md)). Check the count before starting another fix or review:

```text
python <testing-skill>/scripts/verdict.py fails --repo <worktree> --base origin/main
```

`verdict.py fails` is read-only. Hooks and harness limits must allow the caller to run it inline. Both flags are optional. The command returns one JSON line per FAIL event with `time`, `key`, `head`, `base`, `branch`, `by`, `panel`, `categories`, `note`, and `item`. If the command fails, stop and ask the caller's owner.

1. If `item` is not null, count the line only if that integer exactly matches the ledger item ID. Do not consult ancestry for an explicit ID.
2. If `item` is null, compare `head` with the branch heads in the ledger. A head matches when `git -C <repo> merge-base --is-ancestor` exits 0 in either direction. Attribute the event only if exactly one ledger item owns it, and count it only for that item. If ancestry is missing or ownership is not unique, stop and show the record to the caller's owner.
3. Count every attributed line once, even if multiple lines share a `key` or `head`. A panel FAIL is one event. A PASS, carry, precheck bounce, AC-check bounce, or dry run counts 0. A recorded FAIL whose every confirmed finding is a nit under the judge's severity rule (most likely one recorded before that rule, 2026-11-30) also counts 0. Record the reason in the ledger note.

`verdict.py fails` can miss FAILs recorded before `reviews.jsonl` history existed.

## Rules

- Lenses, judge and second reviewer are read-only in the repo. Only the judge and the second reviewer record a verdict, only in `Mode: record`, and only through `verdict.py`.
- Only the caller dispatches. Every brief forbids nested dispatch, and tells the worker to stop what it starts and report any PID left running.
- One panel per item, not per edit. A content change after a verdict goes through the table above, never a fresh panel, unless the change replaces the diff (a rebase with conflicts, a re-plan).
- A finding needs a cited line or command, plus evidence. The judge drops one without both parts.
- Every lens and judge brief names [the evidence rules](../../evidence.md) by path (`<FLOWSTATE_HOME>/shared/evidence.md`); the judge applies them when it re-verifies.

## Required reading

- [reference/lenses.md](reference/lenses.md): the shared brief header, the three lens briefs, the AC check and the second review.
- [reference/judge.md](reference/judge.md): the judge's procedure, severity, verdict mapping and report format.
