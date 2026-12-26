# Model routing for dispatch and subagents

**In `plans` mode, ignore the route tables below.** `modes.plans` in `routing.json` is the only list of routes. Run `flowstate.py route <job>` before each dispatch and use what it prints. For a nonvisual build, ask the cloud before `route build`. Hard builds, hard root causes and architecture use `route hard`, where Opus takes the hardest pieces; an Opus build keeps the [hard-slice brief lines](#opus-hard-slices). The rolling target, not a limit, is Claude 40, Codex 40, Gemini 20. Risky reviews and second opinions go to Codex. Checklist QA has no route job and goes to Gemini Neon first. [Plan routing](skills/flowstate/reference/config.md#plan-routing)

Choose the vendor first, then the model for the task. This is a dispatch policy, not a claim that models from different vendors perform equally.

Use [orchestration budgets](orchestration-budget.md) alongside this routing table. A suitable model does not authorize another call: estimate calls, batch corrections, track attempts and follow the corrective-review progress and escalation rules; stop on provider quota failure. Do not downgrade independent judgment to a mechanical tier to fit the budget.

## One routing setting on every machine

The primary machine's routing setting applies to every configured worker host (Owner, #2126). An agent may [copy it to a host](skills/flowstate/reference/config.md#copy-the-routing-setting-to-a-worker-host) without an Owner ask; changing the setting itself stays the Owner's decision.

## Hybrid routing for T3 Leads and Orchestrators

Use this split for Flowstate Lead- or Orchestrator-managed work in T3 (Owner, 2026-11-25, ledger #744 (4a)). Outside that scope, keep the parent vendor by default. More specific project rules and explicit per-task choices still win.

| Stage | Route |
|---|---|
| Repeatable checks or bookkeeping | Run the existing script, no model call. |
| Lookups, log summaries and bounded retrieval | Codex `gpt-6-luna` |
| Straightforward edits and fixes assigned to a Claude worker | Claude `claude-haiku-5-5` with an observable repro or clear acceptance criteria. A failed Haiku build escalates to Sonnet. |
| Ordinary nonvisual Claude implementation, including agent files (skills, hooks, instructions) | Claude `claude-sonnet-5-5` |
| Visual design and implementation, including UI, PixiJS or 3D scenes, animation, and look tests | Claude `claude-sonnet-5-5`, Claude `claude-opus-5-5`, or latest Codex Astra |
| Logic, data layer, scripts, backend, test-heavy builds, multi-file refactors, test writing and checklist QA | Codex `gpt-6.2-sol` |
| Principal-engineer diagnosis and implementation of a qualifying hard slice assigned to Claude | Claude `claude-opus-5-5`. Include the rationale and independent review plan below. |
| Orchestration for Claude sessions, design judgment, ambiguous failures and independent test validation | Claude `claude-opus-5-5` |
| Review of a Sol- or Luna-built diff | Claude `claude-sonnet-5-5`. Use `claude-opus-5-5` for risk conditions (b)–(d) below or a ship verdict on something visitors see. |
| Review of a Claude-built diff, including an Opus hard slice | Latest Codex Astra |
| Last escalation for a qualifying unit | Claude `claude-fable-5-2` under the Fable rules below |

In normal routing, run every review at Medium and cross-provider, including corrective reviews and ship verdicts. Queue the review if the routed model or Medium effort is unavailable. When reserve is active, use its owning policy before any dispatch, retry or fallback. The Claude tiers below describe normal routing.

In reserve, use Luna for scripted QA, lookups, bounded summaries and [builds with a qualifying brief](skills/flowstate/reference/config.md#worker-routing). Use Sol for substantive nonvisual builds and Astra at Medium for independent review and test validation. In reserve, Claude Opus does two visual jobs: the `art-director` directs (spec, keyframe approval, ITERATE direction) and the `taste-reviewer` judges captures. The newest Astra builds, as `--kind design` or `--kind build`. [Receipt rules](skills/flowstate/reference/config.md#worker-routing). Gemini is reserved for Orchestrator work outside explicitly authorized trials.

In `budget` mode (Owner, 2026-12-13, #1642; weekly 5-Stage Feature Pipeline update 2026-12-14, #1687 follow-up, Codex `gpt-6.3-astra` quota reset to 100%)—and for any mode (`budget` or `normal`) declared under `modes` in `shared/routing.json` or `~/.flowstate/routing.json`—dispatch rules are unified and stateless, evaluated directly from `routing.json` without one-use claim/binding receipts:

| Scope / Stage | Route | Effort / Notes |
|---|---|---|
| Orchestrator & all Scope Leads | `antigravity` (`gemini-4-neon`) | `low` — 0 Codex. |
| Stage 1 (Game Design & Loop Brief), Stage 3 (Playable Prototype), Stage 4 (Art, 3D & Juice Pass) | `codex` (`gpt-6.3-astra`, `design` / `implementation`) | `medium` default; `high` effort for hard gameplay physics/feel, hero 3D worlds/shaders/rigs, and complex keyframe-to-code fidelity passes. |
| Stage 2 (Visual Keyframe / Comp) | Imagegen (`ART-PIPELINE.md`) | Visual keyframe / comp generation. |
| Stage 4 Visual Gate (`taste-reviewer`) | `claudeAgent` (`claude-opus-5-5`, `taste-reviewer` / `art-director`) | Opus visual gate, art direction, and visitor-facing ship review. |
| Stage 5 (Wiring, Unit/Component Tests, `verdict.py` Code Reviews, Bug Fixes, Docs, CI, all `flowstate` repo work) | `antigravity` (`gemini-4-neon`, `gemini-4-carbon`) | `medium` — 0 Codex. |

On a provider limit, queue and wait for reset rather than spilling onto disallowed providers.

Classify each stage before dispatch. For each worker set the actual provider instance and model from the active catalog. Cross-provider workers use T3 `delegate_task`, not a native Claude agent. If a brief leaves a material decision open, the Codex worker stops that part and returns the question, evidence and safest next check to the Lead for this outcome, or the Orchestrator for a cross-outcome decision. The worker does not delegate, guess or retry around the ambiguity. The owning role resolves it on the judgment route before reopening the unit.

Use `--kind design` on the Flowstate receipt and T3 role `design` for visual design and visual implementation, including look-test design and builds. Sol is ineligible for this route. In reserve, use Astra, Opus art direction or a Fable escalation with its own grant. [Worker routing](skills/flowstate/reference/config.md#worker-routing)

Run `attempt-fallback` on a failed Codex attempt and on a Claude usage-limit or rate-limit failure (Owner, 2026-11-25, #744; Codex HTTP 400 added by #1012). Exit 0 records the switch. Dispatch that unfinished stage once as a new attempt on the printed target. For a switch to Claude, include `Fallback: <attempt id>` in the brief. Exit 3 means the stage has switched before. Queue it and report. On exit 2, follow normal failure rules for `not-limit` or reconcile the attempt ID for `unknown`. On exit 4 or if the printed target is unavailable, queue the stage and report why.

When a design attempt switches to Codex, `attempt-fallback` selects Astra in either mode. Keep the design kind and role on the new attempt.

For review or validation fallback, pass `--builder-provider`. Review fallback returns exit 4 if the builder's provider is unknown or matches the fallback target. `claudeAgent`, `claudeLead` and `claudeCredits` are one builder, `claude`. For independent test validation, log any `same_family_review: true` exception in the ledger note. Independent validation, reviews and approvals still block dependent work.

Pass `--kind` on every `attempt-start` and close every attempt on the worker's report, including failures. `attempt-split`, `po_observe.py` and the quality flags in `greet` share the closed-attempt checks. They flag Claude builds outside the approved routes and Claude judgment models on checklist QA, lookups or summaries. Check on events (Owner, 2026-11-25, #744 (6a)).

From 2026-12-03 through 2026-12-17, compare Sonnet and Opus review miss rates. The Lead records a miss against the passing attempt if the reviewed branch later needs a fix or turns main red. Follow [attempt receipts](skills/lead/attempt-receipts.md#review-miss-trial) to record evidence and report the rates at the end of the trial.

### Opus hard slices

Use Opus when repeated failures point to a deeper cause or a difficult bug crosses a boundary. Give it the repro or failing checks, the evidence that justifies the tier, the files or boundary it owns, and a done-condition. Opus may diagnose and implement that slice. The Lead assigns an independent review of the authored diff before landing or proceeding with dependent work. Route routine follow-up work at its usual tier.

Use two plain lines in the saved brief and the T3 task text. Start the rationale with `Hard slice: repeated-failure:` or `Hard slice: cross-boundary:`. Name the review route and what it checks on the `Independent review:` line.

```text
Hard slice: cross-boundary: Reconnect and persistence disagree on which revision owns the retry write.
Independent review: Codex Astra at Medium checks the retry diff and the regression test.
```

The local Claude Code PreToolUse adapter checks these lines when `delegate_task` targets Opus in the `implementation` role. It accepts explicit Haiku and Sonnet IDs for that role. Claude `test`, `research` and `general` routes still require Haiku or Sonnet and a `Fallback: <attempt>` marker. A fallback target must also qualify for its role and the active routing mode.

Flowstate `attempt-start` requires and records these lines for Claude Opus builds, including attempts started by Codex. Monitoring flags older Opus build receipts that lack the lines. The Lead judges the rationale and scope and verifies the independent review through the review gate. The lines document intent. The local Claude adapter covers its configured MCP matcher. Codex direct MCP calls rely on caller instructions and the Flowstate receipt step. T3 host admission is a separate boundary and still needs verification.

## Vendor selection and safeguards

1. Identify the parent session's actual model vendor. The app or harness name alone is not the vendor. A GPT parent uses OpenAI models; a Claude parent uses Anthropic models.
2. Apply the approved hybrid stage route where it applies. Otherwise stay in the parent vendor unless the user explicitly requests another vendor or the project explicitly requires one. A Claude example, role frontmatter, or unavailable model is not permission to cross vendors. An Owner message that tells an agent to use a named model or vendor approves it for that one task, with no second question, over this file's routes. It changes no routing file and does not carry to another task. A Fable grant for it is recorded without asking again. Mark that dispatch so the gates honor it: make this the first non-blank line of both the task and the brief, `Owner named model: <model or vendor>; task #<N>; <where the Owner said it>`, with the ledger task number; a retry of task N keeps it. A marked review also needs `--builder-attempt` naming another vendor's build of that task, and `Worker attempt: ID` in its task. Name a concrete model on the dispatch. Report any refusal that remains.
3. Check the active dispatch tool's catalog and schema. Choose a supported concrete model or documented alias; never derive an ID by guessing a version suffix. If the catalog is incomplete, use a verified provider-specific source or report the missing information.
4. Set the model on every child call, including tests, validation, command checks, review and QA. Also set the provider when the tool supports one. Reject a missing, unsupported, or wrong-vendor selection before launching that child. Instructions are not a runtime hook: the calling agent must perform this check.
5. Escalate a weak result within the same vendor. If no suitable model is available there, report the limitation and ask before changing vendors. Honor the execution tool's retry, cancellation and waiting rules.

### Flowstate Lead launches

Default every new standing T3 Flowstate Lead and successor to Codex `gpt-6.2-sol` with `reasoningEffort: "low"` in `modelSelection.options`. Select the provider, model and effort explicitly. Apply this route regardless of the launching thread's vendor or model. Preserve an explicit user override that applies to the launch, including an override for the scope that carries through rotation. A predecessor's current model alone does not establish an override. Verify the selection in the T3 catalog before launch. The Orchestrator owns any change to a live Lead.

Launch a Claude Lead with `modelSelection.instanceId: "claudeLead"`, not the default `claudeAgent`. That T3 provider instance passes `--disallowedTools` for tools Leads never use (PowerShell, Workflow, ScheduleWakeup, AskUserQuestion, ReportFindings). Measured 2026-12-11 on Sonnet 5.5: first turn 54,153 tokens on `claudeAgent`, 43,840 on `claudeLead` (-10.3k, 19%). Do not deny the claude-artifacts MCP there: it raised the first turn to 49,989. The instance lives in `~/.t3/userdata/settings.json`; T3 has no per-thread flags.

For T3 Orchestrators and ticket wakes, use Medium with `reasoningEffort: "medium"` for Codex or `effort: "medium"` for Claude. Start a terminal Claude Lead with `--effort medium`.

Owner, 2026-12-03: “let's move them all back to medium. High is reserve for really complicated tasks.”

Default all other sessions to Medium. In T3 Code, read the parent configuration and call `orchestrator_capabilities` before the first `delegate_task`, following the session's tool instructions. Set `target.providerInstanceId` and `target.model` explicitly. Set `reasoningEffort: "medium"` for Codex or `effort: "medium"` for Claude in `target.options` on every worker dispatch. For other T3 top-level launches use the same Medium setting in `modelSelection.options`. If the catalog does not support Medium, omit the effort option and use the client default.

Choose High only for non-review work under one of the following conditions. The Lead records the condition letter and why it applies in the ledger note.

- (a) A Medium attempt failed and the root cause is still unknown.
- (b) An architecture or contract change spans at least two modules or scopes.
- (c) The unit requires a hard-to-undo call, such as a save-data migration.
- (d) The unit failed review twice and gets one narrowed try: the scope narrows after the second failed round.

Route risky reviews to the model in the review table at Medium. Avoid Max, Ultra and Claude's `ultrathink`. Use the delegation tools allowed by the current harness.

Fable is the last escalation after an Opus design fails Owner's review or Opus at High fails to resolve a hard root cause or architecture call. The live Orchestrator records a new grant for the exact item and attempt before each run. The grant sets the cap in every worker routing mode. Reserve also keeps its one-per-task rule for Fable design. Fable is reserved for escalation workers. [Fable grant commands](skills/flowstate/reference/config.md#fable-grants)

## OpenAI task matches

| Task | Preferred model ID | Starting effort |
|---|---|---|
| Mechanical retrieval, extraction, structured summaries, command-output reporting, focused coding | `gpt-6-luna` | Medium |
| General implementation, debugging, bounded research, repeated multi-step work | `gpt-6.2-sol` | Medium |
| Writing, visual interpretation and supported app interaction, without major design judgment | `gpt-6.1-terra` | Medium |
| Independent verdicts, difficult root causes, architecture, design tradeoffs, demanding end-to-end work | Latest Astra | Medium |

Astra means the newest `gpt-*-astra` in the Codex catalog, with `gpt-6.3-astra` as the floor (Owner, 2026-12-12). The guard resolves the model from `models_cache.json`.

Sol is the default for nonvisual implementation. Terra handles visual interpretation when the task requires no major design judgment. Start reviews, independent test validation, visual design and visual implementation on Astra. Mechanical checks of their output can use Luna. A focused bug fix can start on Luna only when its repro and independent test make success checkable.

Choose the model before effort. More effort spends more time and tokens; it does not turn a small model into a frontier model. This policy does not authorize additional agents or nesting.

## Claude worker tiers outside the hybrid profile

For routine work assigned to Claude outside the hybrid profile, prefix native Agent/Task descriptions with `[routine]` and select `haiku` or `sonnet` using the tiers below. The native hook requires one of those aliases and refuses forks for marked calls. Keep the classification on retries and queue work when an allowed model is unavailable. For generic Opus Agent calls, the hook checks the description for judgment cues such as `root cause`. Typed agents pass that heuristic. The parent applies the hard-slice brief and independent review rules to either path.

For Claude Agent calls, use the supported `haiku`, `sonnet`, or `opus` alias. For a granted Fable attempt, the native hook accepts exactly `fable` or `claude-fable-5-2`. Use the full model ID and the Claude provider instance for a T3 Fable delegate.

- Haiku handles mechanical work and straightforward edits or fixes with an observable repro or clear acceptance criteria. Use the builder role for implementation and retain the normal test gates. Sonnet takes a failed Haiku unit.
- Sonnet handles ordinary implementation, analysis and checklist QA with a checkable done-condition.
- Terminal Claude Leads and Claude Orchestrators use Opus for sizing, routing and decisions. Standing T3 Leads follow [Flowstate Lead launches](#flowstate-lead-launches), including applicable overrides. Choose worker models by stage.
- Opus runs the `art-director` role (visual spec, keyframe approval, per-round direction; [visual pipeline](visual-pipeline.md#art-direction)).
- Opus handles independent verdicts, test validation, judgment-heavy QA, design, and [hard slices](#opus-hard-slices) that need diagnosis and implementation.

Claude-only Leads and Orchestrators run existing scripts for repeatable work. Record why a cheaper tier is insufficient for each Opus worker. Leave routine work queued if no suitable cheaper model is available.

The Haiku implementation trial limits from 2026-11-19 are superseded by the normal worker tiers above (Owner, 2026-12-03, #1236). Local Claude trials remain in `claude/docs/reference/claude-models-2026-10.md`. Verify the active catalog before dispatch.

## Verification and maintenance

- OpenAI task positioning and effort guidance checked November 1, 2026 against [official OpenAI Models documentation](https://learn.chatgpt.com/docs/models).
- T3 hybrid routing and matching-tier IDs checked 2026-11-25 through orchestrator_capabilities, as recorded in ledger #744. Check the current session's catalog before dispatch.
- T3 catalog checked on 2026-12-01. All four GPT models above support Medium.
- T3 catalog checked on 2026-12-02 for `claude-opus-5-5`. Its `effort` option supports Medium and High.
- T3 catalog checked on 2026-12-03 for `claude-fable-5-2`.
- Worker tier enforcement checked offline on 2026-12-03. The Claude settings matcher invokes `claude/hooks/t3-tool-gate.py`. The native Agent/Task gate uses `claude/hooks/agent-gate.py`. No separate host routing gate was identified in the inspected local configuration.
- Refresh this reference when model availability changes; keep vendor inheritance and explicit-selection rules in `shared/instructions.md`. Historical verification dates do not authorize assuming a model remains available.
