# Vision (global)

How Owner works and what he values across every project. Conductors read this at start and append dated decisions. Owner edits it freely. Seeded 2026-10-07 from his instruction files and memory; the `conductor` skill (section 4) explains the format.

## Direction

- Solo developer running many projects at once through agents. Throughput comes from parallel agents, not from more terminals.
- The reader of every page, report and message is busy, smart and has ADHD: result first, tables over prose, one next action.
- Build it so it can be changed: small files, tokens, copy as data, tests first. A failing test is a finding, never something to weaken.
- Scheduled scripts do fetching and arithmetic; sessions do judgment.
- Cheapest model that can do the job; frontier only for judgment.
- Live third-party hosts are rationed: one request at a time, back off on 403/429.

## Decisions

- 2026-10-07: chose one conductor per repo over six free-form terminals, because Owner was losing track of state across windows.
- 2026-10-07: chose full autonomy for conductors, landing code included, within the hard limits in the conductor skill.
- 2026-10-07: chose agent-resolved rebase conflicts over stopping, because tests make a merge safe.
- 2026-10-07: chose Haiku over Sonnet for builder bug fixes with a repro ("Yes Haiku builders"), after a 4-fix trial tied; Sonnet keeps features.
- 2026-10-07: chose Opus over Sonnet for designers ("Opus designers"): Owner picked Fable and the shipped Opus version over Sonnet's in two blind trials. Fable is the wildcard: "When Opus is failing, we can try the wildcard Fable designer for fresh inspiration".
- 2026-10-07: kept Opus over Fable as reviewer: Fable caught 3 of 7 known bugs, Opus 4, at 2.5x the price.
- 2026-12-03: superseded the default Opus route for T3 branch reviews. Owner's #1176 decision sets the reviewer by builder model and diff risk. [Hybrid routing](model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators)
- 2026-10-07: chose atomic tests ("each test verification verifies one behavior in isolation") and no magic numbers or strings ("Any content or text change [must] just be there", in one constants or strings file), after a test audit found worker-app edited old tests in 36 of 60 commits.
- 2026-11-14: chose a scoped second conductor in demo-app for Loft Rumble over a 2-3 day repo split ("i want to work on both demo-app and loft rumble in parallel but not with the same conductor", then "scope it"). The full split waits until Training ships.
- 2026-11-25: Flowstate self-improvement makes edits, not proposals: an independent reviewer reviews, then the edit lands, and every change is logged for audit (Owner, vian Orchestrator, #758).
- 2026-11-29: chose ticket-driven fresh-session Leads with a lean profile (floor 30k or less), piloted in agent-config only, over rotation by handoff; handoff and rotation stay as a fallback until 2026-12-06 (Owner, "a", vian Orchestrator, #823).
- 2026-11-29: chose a redesign of the review-panel ceiling over patching it: count FAIL events per item from an append-only review log (Owner, "812 a", #812).
- 2026-11-29: workers run only the failing test and the tests covering changed files; the full suite runs once, at land; reviewers never re-run it ("Please dont wastefully run full suite", #824).
- 2026-12-14: codified the 5-Stage Feature Pipeline for every new player-facing feature, UI surface, or minigame (1. Game Loop & Feel Brief → 2. Visual Keyframe / Comp approved before gameplay/UI code → 3. Playable Prototype on a live preview URL → 4. Art & Juice Pass matching the approved keyframe + independent Opus `taste-reviewer` PASS inspecting actual PNGs, banning self-graded `GATE.md` L7 passes → 5. Wire & Ship ON by default; small bug fixes, refactors, and pure data work skip Stages 2–4), and relaxed the commit size cap in `land_gate.py` to a soft warning at 1,200 handwritten lines and a hard cap at 2,500 handwritten lines (Owner, #1687).

## Not doing

- No second Lead for the same ledger key. A repo gets a second Lead only through a scope it declares in `flowstate.json` (2026-11-14; conductors superseded by the Orchestrator and Leads, 2026-11-30).
- No nested fan-out: only a main thread (the Orchestrator or a Lead) dispatches agents.
