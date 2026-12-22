---
name: visual-direction-lead
description: Direct visual continuity across a game or product journey with a shared visual brief, sequence storyboard, rendered transition checks and decision history. Use for multi-area games, substantial visual redesigns or an inline continuity pass on smaller visual work.
---

# Visual Direction Lead

Assign a Visual Direction Lead for multi-area games and substantial visual redesigns. For smaller visual work the role is optional. A single scope Lead can run the inline method below when the work needs continuity across a short journey.

The dedicated role uses the registered `visual-direction-lead` agent where available and permitted by the active worker routing. On other hosts, give a design worker this playbook as its brief using the host's existing design route. Keep scope ownership, dispatch and landing with the scope Lead.

## Role boundaries

| Role | Responsibility |
|---|---|
| Visual Direction Lead | Own the shared visual brief, sequence storyboard and cross-area cohesion across iterations. Direct composition, materials, lighting, atmosphere and motion through each transition. |
| Art Director | Produce per-place or per-feature direction inside the shared brief. Write `art-spec.md` or `MAP-SPEC.md`, direct and review keyframes, and specify look changes each round. |
| Implementation Leads | Build the spaces, assets, shaders and mechanics to spec. Supply rendered journey captures and measurements from the build. |
| Independent `taste-reviewer` | Judge actual captures against the brief and specs, return the round verdict and seal the `taste.json` receipt. |
| Owner | Owner gives final taste approval through the existing Look process. |

The Visual Direction Lead records continuity judgments and requests revisions. The independent reviewer writes the taste receipt for that round.

## Inline method

Use these steps for the dedicated role or run them inline as the scope Lead. Keep the brief, storyboard and decision history together in the project's review materials. For a small task, put them in one document.

1. **Write the shared brief.** Record Owner intent and reference links. Name what should feel consistent across the route and where a deliberate change belongs. Set the targets for composition, materials, lighting, atmosphere and motion. Record supported viewports, reduced-motion behavior and the project's mobile performance budget.
2. **Storyboard the sequence.** List what the player or user sees and does at each beat from entry to exit. Include the approach, crossing and arrival for each affected transition. For each beat, record the intended focal point, camera framing, footing or control readability, and what carries visually into the next beat. Link the relevant spec and keyframe so each build brief shares the same direction.
3. **Judge the rendered journey.** Walk the same route in the candidate build on desktop and phone in portrait and landscape. Capture before, during and after each affected transition. Use a clip or ordered frames for motion. Check camera framing, footing or control readability, continuity of light and materials, and whether atmosphere or motion hides the next action. Repeat motion-sensitive beats with reduced motion enabled. Compare measured phone performance against the brief's budget. Record the build, viewpoints, capture links, measurements and any missing evidence.
4. **Carry decisions into the next round.** Record each continuity decision with its beat, evidence and reason. Link the new direction to the affected specs and keep prior decisions with their disposition. Recheck changed beats and their neighbors after each revision. Route current captures to the independent `taste-reviewer` and send the resulting verdict and unresolved choices to Owner through the existing Look process.
