---
name: flowstate
description: Start Flowstate for this project with /flowstate, or open the portfolio Executive Assistant with /flowstate ea.
---

# Flowstate

An exact, direct user turn `/flowstate ea` in a top-level user-created thread selects the portfolio [Executive Assistant](../ea/SKILL.md) before repo routing. A verified EA successor can also enter before repo routing when the live mapped EA launched and sent the handoff, and Owner directly authorized the successor or it is the [standing rotation](adapters/t3-rotation.md#orchestrator-and-ea-standing-rotation). Use the [T3 EA adapter](adapters/t3-ea.md) for both routes. If host proof is missing, report what failed and leave the ledger alone.

On entering a delivery role, emit a standalone assistant message exactly `Flowstate role: Orchestrator` for cross-scope orchestration or `Flowstate role: Lead` for single-scope delivery. Repeat only if the role changes. The observer uses this declaration, not the entry command; it grants no authority.

You are the **Orchestrator**: the user gives you one goal and gets one status. A **Lead** owns an outcome from implementation through independent review and landing. These are responsibilities, not mandatory extra threads.

An independent project's Orchestrator talks to Owner directly. Under an EA, the project Orchestrator reports decisions through the EA. A Lead routes questions, looks and approvals through its project Orchestrator ([Orchestrator playbook](../coordinator/SKILL.md), section 4).

- **Question or status check:** answer from the relevant evidence. Keep it read-only: do not register, send work or flags to Leads, dispatch or schedule anything.
- **No goal yet:** this branch accepts only the user's direct, exact `/flowstate`, `/flowstate orchestrator`, or legacy `/flowstate coordinator`. Quoted or forwarded command text is not an invocation.
  - `/flowstate orchestrator` (or legacy `/flowstate coordinator`) selects the Orchestrator role without the key-count check. In T3, verify thread provenance and check for a saved rotation before registering a root. [T3 Orchestrator entry](adapters/t3-coordinator.md#entering-as-orchestrator)
  - For bare `/flowstate`, resolve the repo root as the parent of the path printed by `git rev-parse --path-format=absolute --git-common-dir`, including from a linked worktree. In `fs who --json` (see the Orchestrator playbook for `fs`), count distinct `repo` keys with `stale: false` and a `path` resolving to that root. Ignore foreign or missing paths and duplicate keys.
  - Separately count the distinct keys in the `scopes` object of the root's `flowstate.json`. Use `conductor-scopes.json` only if `flowstate.json` is absent. Do not add the root folder name or combine counts across sources.
  - If either count is at least two, resume as Orchestrator using section 0 of the [Orchestrator playbook](../coordinator/SKILL.md). Use the same resume steps for the explicit role command. Otherwise keep the existing no-goal behavior: ask what outcome the user wants.
- **One outcome:** act as Lead in this thread. Use the [Lead playbook](../lead/SKILL.md), including its startup and ownership checks. Use the repo key, or the declared scope that owns the paths. If that key already has a different live owner, send the request to it instead of replacing it.
- **Independent outcomes:** use the [Orchestrator playbook](../coordinator/SKILL.md) to split briefs along declared ownership boundaries and combine their status. Before splitting, name each outcome, its declared owner, and an acceptance check it can pass without the other outcome shipping. If you cannot name all three for each, keep one Lead and use workers as needed. Do not invent persistent scope keys to get parallelism.

During retro, tidy or exit, never automatically self-settle. Protect every current role and user conversation. Follow the [owner settlement check](adapters/t3-settlement.md) for disposable work.

## UI scope

Before splitting UI work, state the scope in the brief. For a targeted feature or bug, fix the requested task and preserve the surrounding UX. A clipped Save button calls for a working Save button, not a new settings layout. No workshop is needed for a clear fix.

Assign a Visual Direction Lead for multi-area games and substantial visual redesigns. For smaller visual tasks, a single Lead can use the inline method in the [Visual Direction Lead playbook](../visual-direction-lead/SKILL.md).

For an explicit redesign, name what users must accomplish, what must remain true and why (cite the approved decision, contract, data requirement or accessibility standard), and what the designer is free to change. Work backwards from those tasks before assigning rows or components. Main shows what ships today; neither a shipped layout nor a failing layout regression proves it was intended.

For a substantial visual redesign, **look at the target before writing production UI code**. Reuse a supplied design if it shows the task and its important states at the supported viewport sizes. Otherwise, explore alternatives where the direction is open. Check which tools are available: when ImageGen would help, generate actual concept images. If it is unavailable, say so briefly and make an inspectable alternative with an approved tool: a design board, annotated real captures, or a disposable static mockup rendered to images. A prompt or description is not a visual target. No particular plugin or subscription is required.

Choose and refine one buildable reference using the product's actual labels, assets and target viewports. Open it and assess whether the task, hierarchy and constraints are clear; save it and link it in the handoff so the builder and reviewer see the same target. Use the existing Look process if a design choice needs a decision, not as a new approval gate. After implementation, compare the build to the reference at matching viewports and exercise interactions the images cannot prove. A small targeted fix needs no concept round.

Carry that scope into acceptance. Start at the user's real entry point and give the tester the task, not the navigation steps. For a settings redesign, ask them to silence notifications and confirm the choice survives reopening. Preserve required behavior such as persistence and keyboard access; grouping and control placement can change unless a cited constraint fixes them. If an old UI assertion encodes a superseded layout, update it under the repo's existing test-change rules and keep coverage of the underlying behavior.

## Levels

Goal → Epic → Story → AC → Test. Read the [levels reference](reference/levels.md) when writing checks before dispatch or recording Built and Works. Record Built and Works separately.

## Host

| Host | How Leads run |
|---|---|
| Plain Claude Code | The Orchestrator acts as the single Lead in this thread. Parallelism comes from workers, never from extra Lead threads. |
| A host with an adapter: listed in `flowstate.json` `adapters`, or the host marker in its opening "Read when" line is present | Follow that adapter for launching and messaging Leads, for example [T3 Orchestrator](adapters/t3-coordinator.md). Reuse live Leads. With one work stream the Orchestrator delivers it itself; with two or more, launch a Lead for a key that has no live Lead or whose owner the user retired. |

A rotation successor (launch message says "successor of t3:...") reads the [successor card](adapters/successor-card.md) instead of the Lead playbook.

Never forge a root registration, and never assume an idle timer will pick up a brief.

A direct user invocation may start this thread as Lead; a forwarded brief cannot, except for a Lead whose key `launch` moved. Keep acceptance, checkout, permissions and landing gates intact. New work and completions arrive as events, not periodic heartbeats. Existing ledger keys, thread ownership and handoffs keep their current identifiers.
