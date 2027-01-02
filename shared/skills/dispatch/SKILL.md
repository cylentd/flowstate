---
name: dispatch
description: Turn a written plan into a multi-agent build. Split it into checkable units, order dependency waves, select explicit models in the parent model's vendor, print the table, then execute with the session's permitted tools. Each code unit runs tests first, independent test validation, then implementation; the build ends with review and product QA. The main thread keeps the spec, wiring, verification list and commit.
when_to_use: '"/dispatch <plan-file>", "implement this plan with agents", "fan this out", "orchestrate this", or a plan in ~/.claude/plans with three or more independent files or outcomes. Not for a single-file change or a plan whose steps are all sequential; do those inline.'
argument-hint: [plan-file]
---

Input: the plan file given as argument; otherwise the newest file in `~/.claude/plans`; otherwise the plan already in context. Read it whole before splitting.

**Standing opt-in.** Owner's instruction to use Workflow for builds of 3+ units (2026-10-07) applies where that tool is available and permitted by the session. It does not override session-specific orchestration rules. No per-build ask is needed once the user says go (section 4). /dispatch plans; the permitted executor runs. On the Workflow path, only the script's final return reaches the main context, units are checked as they finish, and a failed run resumes with finished units cached.

Read [model routing](../../model-routing.md) before assigning units. For Flowstate work, check the [worker routing mode](../flowstate/reference/config.md#worker-routing) first. In normal mode, use the approved T3 hybrid routes where applicable. Outside Flowstate, keep the parent's vendor unless the user or project overrides it. Use the execution tools allowed by the current session. When using Workflow, load `workflow-authoring` before writing the script.

Read [orchestration budgets](../../orchestration-budget.md) before the first child call. Record the full call ceiling and stage attempts in the task plan; this budget also bounds the example below. No automatic quota/transport retries, no retry wave, and no third review of the same unresolved scope without Owner's explicit approval.

Fan-out is one level deep. A subagent executes its own task directly and never dispatches another subagent. Only the main thread delegates, because only the main thread can see the whole wave: it owns which files each unit may write, and that ownership is what keeps concurrent units from colliding. A nested dispatch inherits none of that: the grandchild writes files its grandparent never allocated, its cost and model tier go unnamed, and its result reaches the main thread only as a claim inside a claim. State the no-nesting rule in every agent prompt; a subagent cannot read this file's intent from inside its own task. When a subagent finds work outside its allocated files, it stops and reports; the main thread schedules that as its own unit in a later wave. The script never calls `workflow()`: one script per build.

## 0. Gate

Count the independent units (section 1). Fewer than 3, or every unit depends on the one before it: do the work inline and say so in one line. A conductor instead routes implementation to a worker under its conductor rules. Below that size the per-agent preamble costs more than the parallelism returns.

## 1. Units

A unit is one file, or one outcome a command can check. Record for each:

- **writes**: exact paths. Disjoint across every unit in the same wave. Two units touching one file are one unit, or two waves.
- **reads**: exact paths the agent needs, so it never searches for what a path would tell it.
- **done-condition**: a check, not a feeling. "Runs on X and prints Y." "Every section names its reference file." "Imports nothing outside core/." When a single command proves it, record that command as **check**.
- **plan text**: the paragraph of the plan the unit implements. It goes into the prompt verbatim, never paraphrased.
- **role**: the agent type from `claude/agents/` that fits (builder for code, designer for UI, researcher for read-only digging). Optional.
- **tests** (code units): the test files the unit writes, apart from its source files. They are what the independent validator judges (section 2a).

Also carry the plan's own non-goals ("explicitly not doing") into every prompt.

Disjoint writes are what keeps a wave safe, and nothing enforces them at run time; the split is the one judgment the whole run rests on.

## 2. Waves

Order by dependency. A spec unit, the file the others are written against (a SKILL.md, a schema, a contract, a types module), is wave 0 and the main thread writes it serially before the script runs. The serial cost is small; drift between spec and dependents is the failure it prevents. Every unit with no unmet dependency joins the next wave. The last phases are always the reviewer, then QA (section 5).

## 2a. The builder is never its own tester

A look test round (a new game until Owner says "keep it") skips this section and the Review and QA phases. Its units carry `tests: []`, and Owner plays it instead. Units on saves, money, access, data loss, safety or multiplayer keep all of them. A new repo's day-one setup keeps them too. Rule: `~/.claude/docs/reference/look-tests.md`.

A unit whose builder also writes and grades its tests has no independent check: a "check agent" that re-runs the builder's tests only confirms they pass, not that they prove the requirement. Owner, 2026-10-09: "This way the builder isnt also the one testing. You need an independent reviewer." The testing skill's Phase 4 (`~/.claude/skills/testing/references/pipeline.md`) is the rule; this is how a dispatch build applies it. For multi-unit Epics or ambiguous/high-risk contracts, include the pre-code `test-validator` stage below; single-unit Stories rely on the builder's TDD red-to-green self-check plus the independent post-build `reviewer` (`verdict.py`) audit of test quality:

1. **Tests.** The builder writes only the unit's test files from the plan text and watches each fail for the right reason. No product code yet.
2. **Validate (multi-unit Epics & high-risk contracts).** The `test-validator` agent (frontier model in the selected vendor) gets `RULES` and the Phase 4 bundle containing the plan text as the acceptance criteria, the test file paths, the repo's `## Testing` section and its exemplars. Keep the builder's report and reasoning out of the prompt. Compatible units share one validation batch with an explicit verdict per unit. A `fail` verdict or any `blocker` stops the unit; the main thread batches all corrections, checks them, and requests a fresh corrective review under the orchestration policy's progress and escalation rules. Routine corrections within approved work need no new approval.
3. **Implement.** The builder writes the code with the tests frozen: it may not edit the unit's test files. A test it believes is wrong is reported in `couldNot`, never changed.
4. **Check.** In the T3 conductor hybrid profile, run deterministic commands directly using the existing scripts; send ambiguous failures to the conductor. Outside that profile, one grouped small-tier checker per wave is also allowed. Run the done-condition and `honest_tests.py`; a mechanical pass does not replace independent validation.

After the reviewer, run independent **QA** ([ROSTER.md](../../../ROSTER.md)) on user-facing UI changes and cross-boundary runnable builds where unit/integration tests cannot prove the live journey: start it, do the main job end to end, try the error paths the plan names, record every defect with evidence, and stop everything started. Skip standalone QA (noting why) for docs, skills, config, refactors, internal scripts, and localized fixes proven by deterministic tests.

Mutation runs in fix rounds score what the land gate scores: `mutate.py --gate --max-total N` on the changed lines, never `--files` on whole modules, and the repo's `.testing.json` maps each module to its own tests (`mutate.tests_for`) with slow layers excluded.

## 3. Vendor, then tier

For Flowstate work, check the [worker routing mode](../flowstate/reference/config.md#worker-routing) before every child call, including fixes and retries. In normal mode, use [model routing](../../model-routing.md) to resolve each stage's vendor, model and supported effort. Set the model explicitly and verify it in the active catalog. If unavailable, report and queue the stage, keeping dependent gates closed. Escalate within the stage's vendor and take ambiguity back to the Lead.

For T3 Lead- or Orchestrator-managed work, use the hybrid table for builds and reviews. Select each reviewer from the builder's model and diff risk, across providers at Medium. Outside the hybrid profile, use the Claude-only table below or the OpenAI task matches in the reference, according to the parent vendor.

For visual design and visual builds, including look tests, use the [visual work route](../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators). Set `--kind design` on the Flowstate receipt and role `design` on the T3 dispatch.

| Tier | Model | Unit shape |
|---|---|---|
| small | haiku | Mechanical work and straightforward edits or fixes with an observable repro or clear acceptance criteria. Keep the test gates for builds. A failed Haiku unit escalates to Sonnet. |
| mid | sonnet | Ordinary implementation and any unit Haiku failed. Give the worker a checkable done-condition. |
| frontier | opus | Judgment-heavy work and [hard slices](../../model-routing.md#opus-hard-slices). For implementation, document the bounded diagnosis and fix and assign an independent review. Use the routing doc's Fable rule after a qualifying failed Opus design. |
| main thread | session model | Spec, wiring, the script, verification, commit. Never delegated |

The rule is the one in the shared instructions. Every `agent()` call sets `model`, even though the Workflow docs default to inheriting the session model; the shared tier rule wins. A role (`agentType`) does not replace `model`: `model` on the call overrides the role's frontmatter, so the tier stays visible in the script. Escalation must stay within the selected vendor and the declared call budget; a weak return does not authorize an extra attempt. Fix small review findings in the main thread and batch them before the permitted recheck.

## 4. Print, then stop

One table: wave · unit · role · model · writes · done-condition. Identify the selected vendor and supported effort (or client default) alongside the table. Under it, one line each:

- initial agent count, maximum including permitted rechecks, validation batches, grouped mechanical checks, and which units run in parallel; include final review and applicable QA
- where the user will be asked for input (land, push, anything destructive)

No duration estimates. Stop for "go" unless the user already said go with the plan.

## 5. Run with the session's execution tools

In T3 Code, read the parent configuration, check `orchestrator_capabilities`, and explicitly set `target.providerInstanceId` and `target.model` on every `delegate_task`, including validators and reviewers. Set `reasoningEffort: "medium"` for Codex or `effort: "medium"` for Claude in `target.options` when supported. Follow the [routing policy](../../model-routing.md) for any change in effort. Honor the current session's tool-selection and waiting rules; do not launch Workflow unless requested there, and do not use native agents where the harness prohibits them. Retain the same dependency waves, disjoint writes, tests-first stages and independent validation. If the necessary execution tool is unavailable, report the limitation rather than changing vendors to fit an example.

### Claude Workflow example

The remainder of this section illustrates the existing Claude Workflow path, not a cross-vendor script. Use it only where Workflow is permitted and the selected vendor is Anthropic. Its explicit Claude models preserve the established role policy.

Branch first if the target repo is on main. Write the wave-0 spec. Then call the Workflow tool with the script inline, shaped like the example below:

- `meta` literal first; one `phase()` per wave, titles matching `meta.phases` exactly, then `Review`.
- Each wave is `pipeline(units, ...stages)`: a unit moves to its next stage the moment its last one finishes, not after the whole wave. A code unit (one with `tests`) runs tests → validate → implement → verify (section 2a); any other unit runs build → verify, and one with no check passes through `verify` untouched.
- Each stage is one `agent()` with `model`, `schema`, `label`, `phase`, and `agentType` when it has a role. Builder prompts = plan text verbatim + writes + reads + done-condition + non-goals + `RULES` (the no-nesting line, stop-what-you-started, never commit). The validator prompt includes the section 2a bundle and `RULES`. Keep the builder's report out of it.
- A wave with any failed or `null` unit returns at once. Dependents are never built on a file that was never written.
- In this Claude-only example, the reviewer runs at Medium on the selected judgment model. It reads every file written this run, re-runs each unit's done-condition, checks names and terms across files, and follows cross-references.
- QA is the phase after the reviewer (section 2a), with the plan's verification list and the product's start command; it writes nothing in the repo and returns defects with evidence. Follow the model-routing profile for checklist QA versus QA requiring judgment.
- The script returns only a compact summary: per unit ok/wrote/could-not/still-running and its validator verdict, the reviewer's ordered fix list, QA's defects, and every suggestion. Never file contents.

```js
export const meta = {
  name: 'dispatch-build',
  description: 'Build the plan in 2 waves: tests, independent validation, code, check per unit; then review and QA',
  phases: [
    { title: 'Wave 1', detail: 'api + page, parallel' },
    { title: 'Wave 2', detail: 'wiring' },
    { title: 'Review', detail: 're-runs every done-condition', model: 'opus' },
    { title: 'QA', detail: 'checks defined scenarios', model: 'sonnet' },
  ],
}
const RULES = 'Do the work yourself with the file and shell tools; never dispatch another agent. If you find work outside your listed files, stop and report it instead. One simple shell command per Bash call. Never commit, land or push. Before reporting, stop every browser, server and background shell you started.'
const NON_GOALS = 'Not doing: <plan non-goals, verbatim>'
const TESTING = '<repo CLAUDE.md or AGENTS.md path>, section "## Testing"; exemplars: <3 test files it names>'
const list = { type: 'array', items: { type: 'string' } }
const REPORT = { type: 'object', properties: { wrote: list, check: { type: 'string' }, passed: { type: 'boolean' }, couldNot: list, stillRunning: list, suggestions: list }, required: ['wrote', 'check', 'passed', 'couldNot', 'stillRunning', 'suggestions'] }
const VERDICT = { type: 'object', properties: { passed: { type: 'boolean' }, output: { type: 'string' } }, required: ['passed', 'output'] }
const VALIDATION = { type: 'object', properties: { verdict: { type: 'string' }, blockers: list, majors: list }, required: ['verdict', 'blockers', 'majors'] }
const REVIEW = { type: 'object', properties: { fixes: list, failedChecks: list }, required: ['fixes', 'failedChecks'] }
const QA = { type: 'object', properties: { defects: list, passed: list, notRun: list, stillRunning: list }, required: ['defects', 'passed', 'notRun', 'stillRunning'] }
const WAVES = [
  [
    { id: 'api', role: 'builder', model: 'sonnet', writes: ['src/api.js'], tests: ['test/api.test.js'], reads: ['docs/spec.md'], done: 'node --test test/api.test.js exits 0', check: 'node --test test/api.test.js', plan: '<plan paragraph, verbatim>' },
    { id: 'page', role: 'designer', model: 'opus', writes: ['src/page.html'], tests: [], reads: ['docs/spec.md'], done: 'every section names its data key', check: null, plan: '<plan paragraph, verbatim>' },
  ],
  [
    { id: 'wire', role: 'builder', model: 'sonnet', writes: ['src/main.js'], tests: ['test/main.test.js'], reads: ['src/api.js', 'src/page.html'], done: 'npm test exits 0', check: 'npm test', plan: '<plan paragraph, verbatim>' },
  ],
]
const base = u => [u.plan, 'Reads: ' + u.reads.join(', '), NON_GOALS, RULES]
const writeTests = (u, ph) => agent(['Write ONLY these test files, no product code: ' + u.tests.join(', ') + '. Each test asserts the plan text above; run each and see it fail for the right reason (not an import error). Testing rules: ' + TESTING, ...base(u)].join('\n\n'),
  { label: u.id + ' tests', phase: ph, model: u.model, agentType: u.role, schema: REPORT })
// The validator sees the section 2a bundle and RULES. Keep the builder's report out of its prompt.
const validate = (r, u, ph) => !r ? r : agent(['Acceptance criteria (plan text, verbatim): ' + u.plan, 'Test files: ' + u.tests.join(', '), 'Testing section and exemplars: ' + TESTING, 'Return your verdict; put blocker and major findings in blockers and majors.', RULES].join('\n\n'),
  { label: u.id + ' validate', phase: ph, model: 'opus', agentType: 'test-validator', schema: VALIDATION }).then(v => ({ ...r, validation: v }))
const implement = (r, u, ph) => (!r || !r.validation || r.validation.verdict !== 'pass') ? r : agent(['Write the code. The tests are frozen: never edit ' + u.tests.join(', ') + '; a test you think is wrong goes in couldNot.', 'Writes (only these): ' + u.writes.join(', '), 'Done-condition: ' + u.done + '. Run it; put the command and its output in check.', ...base(u)].join('\n\n'),
  { label: u.id, phase: ph, model: u.model, agentType: u.role, schema: REPORT }).then(b => b && { ...b, validation: r.validation })
const build = (u, ph) => agent(['Writes (only these): ' + u.writes.join(', '), 'Done-condition: ' + u.done + '. Run it; put the command and its output in check.', ...base(u)].join('\n\n'),
  { label: u.id, phase: ph, model: u.model, agentType: u.role, schema: REPORT })
const verify = (r, u, ph) => (!r || !u.check) ? r : agent('Run this command once, write nothing, report pass/fail and its output: ' + u.check + '\n\n' + RULES,
  { label: u.id + ' check', phase: ph, model: 'haiku', schema: VERDICT }).then(v => ({ ...r, verified: v }))
const ok = (r, u) => !!r && r.passed && (!u.tests.length || (!!r.validation && r.validation.verdict === 'pass')) && (!u.check || (!!r.verified && r.verified.passed))
const units = []
for (let i = 0; i < WAVES.length; i++) {
  const ph = 'Wave ' + (i + 1)
  phase(ph)
  const res = await pipeline(WAVES[i], (u) => u.tests.length ? writeTests(u, ph) : build(u, ph),
    (r, u) => u.tests.length ? validate(r, u, ph) : r,
    (r, u) => u.tests.length ? implement(r, u, ph) : r,
    (r, u) => verify(r, u, ph))
  WAVES[i].forEach((u, k) => units.push({ id: u.id, ok: ok(res[k], u), wrote: res[k] ? res[k].wrote : [],
    validation: res[k] && res[k].validation ? res[k].validation : null,
    couldNot: res[k] ? res[k].couldNot : ['no report'], stillRunning: res[k] ? res[k].stillRunning : [], suggestions: res[k] ? res[k].suggestions : [] }))
  const failed = units.filter(x => !x.ok).map(x => x.id)
  if (failed.length) return { stoppedAt: ph, failed, units }
}
phase('Review')
const all = WAVES.flat()
const review = await agent('Review this build. Read every file written: ' + all.flatMap(u => [...u.writes, ...u.tests]).join(', ') +
  '. Re-run each done-condition yourself; never trust a report:\n' + all.map(u => u.id + ': ' + u.done).join('\n') +
  '\nAlso check: names and terms agree across files, every cross-reference resolves, nothing repeats what a cited file says. Return an ordered fix list. Write nothing. ' + RULES,
  { label: 'review', phase: 'Review', model: 'opus', agentType: 'reviewer', schema: REVIEW })
phase('QA')
const qa = await agent('QA this build as its user would. Start it with <start command>, do the main job end to end, then the error paths the plan names: <plan verification list, verbatim>. Open every output it writes. Record each defect with its evidence (screenshot path, output, steps). Write nothing in the repo. ' + RULES,
  { label: 'qa', phase: 'QA', model: 'sonnet', schema: QA })
return { units: units.map(({ suggestions, ...x }) => x), fixes: review ? review.fixes : ['reviewer returned nothing'],
  failedChecks: review ? review.failedChecks : [], qa: qa || { defects: ['QA returned nothing'] }, suggestions: units.flatMap(x => x.suggestions) }
```

**Roles.** `agentType` takes any agent type the Agent tool can use, so a unit can name a role from `claude/agents/` (installed into `~/.claude/agents/`). A role only resolves once installed; if the run errors on an unknown type, drop `agentType` for that unit. `model` stays on every call either way.

**A failed or missing unit.** First distinguish a returned finding from a transport/quota failure; the latter stops dispatch under the orchestration budget and is never automatically retried. The Workflow result carries `runId` and the saved script path. For a budgeted corrective attempt, fix all findings together, edit only the affected unit's call, then resume with `scriptPath` and `resumeFromRunId`. Verify which downstream calls will run live and count them before resuming; cached accepted stages are not new calls. Never restart the whole build. Returned findings follow the orchestration policy's corrective-review progress and escalation rules; review count alone does not require approval. Before diagnosing an empty or odd result, read the run's `journal.jsonl`.

**Apply the fix list** in the main thread, then re-run the reviewer's failed checks.

**Commit by wave** once the run returns, in the main thread: for each wave, a `git -C <worktree> add <that wave's writes>` call, then a separate `git -C <worktree> commit` call. Squash before land.

## 6. Close

Run the plan's own verification list verbatim. Report each item as pass, fail with the output, or not runnable here (a restart, a credential, a human). Name any process a unit reported in `stillRunning`, with its PID, and stop it. Pass the suggestions to the caller verbatim (under the conductor, they go to the scrum-master role). State what now exists as paths, and the one thing waiting on the user, usually the land. No duration, no recap of the process.
