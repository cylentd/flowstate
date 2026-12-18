# Failed reviews (Lead section 7)

The second failed review is a diagnosis checkpoint (per the user's `budget_doc` when set): record each finding, its cause and the fix before the next review. A finding a written rule would have prevented also gets a `LESSONS.md` line ([lessons.md](lessons.md)). After the third material failure on the same item (across commits, retries, reviewers and Lead rotations), the Lead pauses fixes, reviews and landing. Mark the item `blocked`; report the outstanding findings, diagnosed cause, evidence from the failed checks and the proposed correction to the Orchestrator.

If the approved design settles the required behavior, the Orchestrator may authorize **one** bounded correction and one independent review of the corrected diff. Record the rationale, scope and check in the ledger. An earlier Owner authorization or a past Owner pause leaves later bounded rounds with the Orchestrator. Active Owner constraints still bind. Record the result and reassess after each round. A further failure pauses the item again. Keep the cumulative count. A pass returns the item to normal QA and landing rules.

Route operational blocks to the Orchestrator. Use the [Owner ask path](asks.md) for decisions outside [Orchestrator authority](../../coordinator/SKILL.md), including changes to approval, budget or landing boundaries. If the cause or evidence is insufficient, keep the item parked. A single session may record the decision if it already holds the Orchestrator role. A standalone Lead, panel or reviewer reports to its owner and waits.

A failed review whose every confirmed finding is a nit (no shipped behaviour and no test assertion touched: commit-message format, receipt, report or doc wording, formatting) does not count toward the ceiling. Carry its nits to the next change and note them in the ledger. Test findings always count. The judge's severity rule decides what is a nit ([review-panel judge](../../review-panel/reference/judge.md), step 5). The user, 2026-11-30, #904.

Why the self-check block is read before `reviewer` (section 7): (2026-11-21: ~65 of 97 failed reviews were things these checks catch).
