# Failed reviews (Lead section 7)

Only a miss against the item's review contract (acceptance list plus out-of-scope / threat-model line, [review-panel](../../review-panel/SKILL.md#review-contract)) fails a review. Other findings become follow-up tickets.

The second failed review round on the same item (across commits, retries, reviewers and Lead rotations) narrows the scope automatically. Record each finding, its cause and the fix, and add a `LESSONS.md` line for any finding a written rule would have prevented ([lessons.md](lessons.md)). Then land the part that passed (the ACs with no confirmed finding) and file the rest as follow-up tickets. No third round on the same scope and no redesign loop. Narrowing needs no Orchestrator decision and changes no landing authority: normal QA and landing rules still apply to the narrowed diff. If nothing passed, mark the item `blocked` and report the outstanding findings, diagnosed cause and evidence to the Orchestrator, who may authorize a re-plan of the whole item. Active Owner constraints still bind.

Route operational blocks to the Orchestrator. Use the [Owner ask path](asks.md) for decisions outside [Orchestrator authority](../../coordinator/SKILL.md), including changes to approval, budget or landing boundaries. If the cause or evidence is insufficient, keep the item parked. A single session may record the decision if it already holds the Orchestrator role. A standalone Lead, panel or reviewer reports to its owner and waits.

A failed review whose every confirmed finding is a nit (no shipped behaviour and no test assertion touched: commit-message format, receipt, report or doc wording, formatting) does not count as a failed round. Carry its nits to the next change and note them in the ledger. Test findings always count. The judge's severity rule decides what is a nit ([review-panel judge](../../review-panel/reference/judge.md), step 5). The user, 2026-11-30, #904.

Why the self-check block is read before `reviewer` (section 7): (2026-11-21: ~65 of 97 failed reviews were things these checks catch).
