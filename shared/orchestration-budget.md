# Plan orchestration before dispatch

Keep the task tiers in [model-routing.md](model-routing.md). Track call counts and bound review attempts without weakening independent validation, frozen tests, exact-diff verdicts or required QA. Routine agent calls within the requested scope do not need separate budget approval.

## Estimate and track calls

Before the first child call, record the units, dependency waves, exact ownership, acceptance-criterion-to-test mapping, selected models/effort and estimated call count in the task's existing plan or ledger. Include validation, checks, final review and applicable QA, not just builders. Revise estimates autonomously when necessary within the requested scope; report material overruns without stopping for a call-budget approval. Honor any explicit spending or call limit Owner sets.

Within approved work, the conductor owns completing tests and verification. Running checks, fixing newly written tests, collecting missing QA evidence and obtaining corrective reviews do not need another approval. A second failing verdict is a diagnosis checkpoint, not an automatic stop for Owner. Before another review, record each finding, its cause, the correction and the affected check results; batch all actionable findings and verify them locally. Keep required independent gates closed until they pass.

A corrective review within the first two rounds needs concrete evidence of progress; a third full round on the same scope is not allowed. Escalate when the same material finding survives two corrective attempts, the cause remains unknown after investigation, reviewers disagree on the required behavior, or progress requires any other material scope change, weaker guarantees or exceeding Owner's explicit spending/call limit. Report the unresolved decision and a recommendation, not merely a request for another review. Never rotate reviewers, rename units or split scope to search for a pass. The one allowed scope cut is the automatic narrowing after the second failed round, below. Existing frozen-test approval rules still apply. This replaces the fixed review-count stop (owner decision, 2026-11-16). After the second failed review round, narrow the scope automatically: land the part that passed and file the rest ([failed-reviews rule (§7)](skills/lead/reference/failed-reviews.md)). A bounded correction does not override provider retry limits.

Before every child call, update the ledger with unit, phase, attempt, model, task ID when returned, result and actual calls against the current estimate. Include failed, cancelled and quota-rejected calls. Counts and unresolved findings survive compaction, resumed sessions, renamed files, split units and model/provider changes. Reaching an agent-generated estimate is not a reason to ask for approval or omit a required stage.

## Batch the judgment, retain the gates

- Resolve acceptance ambiguities and check the complete AC/test mapping in the main thread before paying for validation. Do not use successive validators to discover missing planned integration tests or settle an unwritten contract.
- Consolidate compatible units sharing an acceptance contract into one validation batch where practical. Each unit still needs an explicit verdict before implementation. Separate validators need a stated scope or dependency reason in the budget; parallelism alone is not a reason.
- Ask the initial validator for all material findings in one report, not a first-finding loop. The main thread applies the whole correction batch and runs the affected deterministic checks before requesting a corrective review under the progress rule above.
- Use a fresh reviewer for the recheck with the normal authorized context bundle, an explicit changed-test/dependency manifest and AC scope. Keep author analysis and reasoning excluded. Focus on corrected tests and their dependencies; a changed shared contract requires the affected wider scope, not silent reuse of old approval.
- Reuse accepted verdicts and command receipts only for input-identical bundles. A failed report is not a pass, a command runner is not an independent validator, and a budget limit never permits implementation through a failed gate.
- In the T3 conductor hybrid profile, run deterministic checks directly with existing scripts. Elsewhere, run checks directly when small or group them into one small-tier checker per wave. Do not start one new agent for every command. Keep frontier models for judgment, not command-output collection.
- Final review and product QA run at the planned integration milestone, not after each small test addition. If a mandatory exact-diff gate needs a new verdict, count that call and revise the estimate rather than asking for more call budget or bypassing the gate. An explicit user-set limit still applies.

## Stop on quota or transport failure

A quota/usage-limit failure stops new dispatches to that provider. Preserve completed work and report which stages have no verdict. For an eligible T3 worker stage, use the [one-time matching-tier fallback](model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators); an HTTP 400 on a failed Codex attempt is also a fallback case. Otherwise stop; do not probe other models, switch providers, shrink prompts or restart the wave. An ordinary transport failure also does not authorize an automatic retry.

After a quota or transport failure, if Owner says only "retry", retry one identified failed stage once, keeping the provider and model unless he requests a change. Name that stage before dispatch. Do not replay completed stages or interpret the request as approval to restart the whole wave. Another quota or transport failure means stop and report; do not keep testing whether the limit has reset. Returned review findings follow the corrective-review progress rule above.

## Scope and enforcement

For recurring failures, first ask whether the design can prevent the bad state. Otherwise put the cheapest reliable check before the action (a type, test, lint rule or dispatch gate). Use prose for tradeoffs a check cannot decide. Keep required reviews and approvals; for first-use comprehension, observe a visitor rather than treating a green test as proof. Keep usage monitoring for missed classifications and calls outside the gate.

These checks apply to every orchestration executor and every example in a skill. Follow the host's stricter tool-selection and waiting rules. A host without a dispatch interceptor relies on agent-side preflight; do not claim a Markdown rule is a runtime hook. Keep the task ledger in the project plan, not global memory. This policy does not grant approval for paid services, deployment, secrets, account changes or other permission-sensitive actions.

## Plan, verify and hand off consequential work

When deciding whether a correction belongs in a receipt, the project or shared policy, use the [decision audit's retention and transcript rules](skills/coordinator/decision-audit.md#what-to-retain-after-a-correction).

- **Make a playbook when none fits.** Before dispatching an unusual cross-scope or unattended task, extend its existing brief. Give each phase a deliverable, the evidence needed to proceed, and a stop condition. Mark approval points and what a successor can resume.
- **Separate how from why.** When changing an existing boundary, establish current behavior from code, tests or a reproduction. Find its intent in an ADR, commit or owner decision. If intent is unknown, say so; observed behavior does not prove intent.
- **Keep decision receipts.** As decisions happen on long or unattended work, add `Decision | Why | Evidence | Unverified` entries to the existing task plan. At handoff, summarize the latest material decision in the ledger note and point to the plan if earlier decisions matter. Leave out secrets and raw output. A receipt does not grant approval or replace a verdict.
- **Test the premise before a third fix.** When two fixes share an assumption and fail the same check, state the assumption and what would disprove it. Check it directly with the cheapest decisive evidence. Record the result and apply the corrective-review escalation rules above before dispatching again.
- **Compare proposals or challenge a premise only for a named risk.** For a consequential design choice with plausible alternatives, compare two proposals against the same brief and acceptance criteria. Keep them proposal-only and pick one implementation path. For a high-risk contract ordinary checks cannot settle, ask one independently routed model for the strongest counterexample and a check that would settle it. Count optional calls up front, follow routing and budget rules, and verify the evidence yourself. If no eligible second model is available, record the gap. Neither exercise substitutes for required review.
- **Propose one lasting workflow fix.** After repeatable waste or a recurring mistake, use the receipts to name the cause, target skill or script, proposed change and success check. Keep one-off findings in the task record. Route the proposal through the existing owner decision path; do not auto-edit governing instructions.

Adapted from Lauren Tan's [pstack](https://github.com/cursor/plugins/blob/main/pstack/README.md).

### Review the brief before it is sent

A written plan, and every brief for a build agent (`builder`, `designer`), gets one small-tier review before work starts. A brief is the only stage with no independent check: tests have `test-validator`, finished work has `reviewer`. A flaw caught here costs seconds; caught mid-build it costs the build. (Owner, 2026-11-17: a replay on one brief took 8 seconds and three of its four findings were real. Trial until 2026-12-01.)

- **Input:** the plan or brief text only. No tools, no file reads, 250 words back.
- **It answers:** does this make sense; the top problems, ranked, at most four; which part will take longest and whether that part is worth it.
- **Then:** fix what is real, ignore the rest, send. One review per brief, never a loop, and its time estimates are not used.
- **Skip** for inline edits, read-only lookups and a re-send of a brief already reviewed.
- **Size the checking in the brief itself:** a small change gets a unit test and one browser pass. More needs a named risk.
- **During the trial,** tell the user how many findings each review made and how many were real, so the rule can be kept or dropped on its hit rate.
