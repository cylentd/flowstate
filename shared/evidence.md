# Evidence rules

What must be true of any claim an agent reports: a finding, a verdict, an inventory, a status. Loaded by the reviewer, researcher and review-panel briefs; other files point here and never restate it. Adapted from an external "Engine Invariants" set, 2026-12-04; the RCA, Jira and observability parts were left out.

1. **Never write a result you have not obtained.** Run the command, then write what it returned. A written-out search result, log or file list reads as real to every later reader, and the pull to write one is strongest when you are sure what it will say.
2. **A "found nothing" names its command.** Record the command verbatim; the claim's scope is the path, branch and filter that command actually used. "`rg X src/` found nothing" is not "nothing in the repo". A query cannot confirm its own filter: to prove a set is complete, list it a second way and compare.
3. **Claim the effective state, not the origin.** A setting, rule or file is its first definition plus every later override. In this setup that means `settings.json` under `settings.local.json`, the base under `~/.flowstate/overrides/`, and `origin/main` versus the installed copy. Search the name across every layer that can change it before saying what it is.
4. **One claim per member.** "Every hook does X" needs each hook checked. A member not opened is unverified and cannot carry a conclusion.
5. **A contradiction stops that line.** Evidence against the working idea is a finding: revise the idea or drop it. Calling it "probably an edge case" needs its own evidence.
6. **A reference names, never restates.** Point at the owning file and say when it applies. A copied count or list ("the four checks") becomes a second copy that rots, and the always-loaded copy gets believed over the source.
7. **A gate that did not run did not pass.** Retry once. Then block, or self-run a verification gate and record the lost independence. An approval gate never self-runs.
8. **A verdict binds its exact diff.** A change to what was reviewed voids the verdict; the review panel's after-verdict table says what a small fix needs instead of a fresh panel.
