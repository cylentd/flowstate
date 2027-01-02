# Visual work pipeline: spend tokens where judgment is

For any agent work whose result is judged by looking: 3D and shader art, UI, game feel, captures. Read before writing a brief for such work. The general rule it applies is "Token-aware pipelines" in `instructions.md`. (Owner, 2026-11-19.)

## Why this exists

On 2026-11-19 a game art unit ran on Fable and used 28% of a five-hour limit in 18 minutes:

| Fact | Number |
|---|---|
| Tool calls in one unit | 199 (61 file reads, 30 screenshots viewed) |
| Context at the end | 350k, from 61k at the start |
| Largest single read | ~5k tokens |
| Context reloaded on resume after a rate limit | 215k on every later call |

No single read was big. Every read and every screenshot stayed in context and was re-read on each later call. A full-frame 1500x920 screenshot costs about 1,800 tokens. The remedy is structural: keep the expensive model's context small and text-only.

## The cost model, in one line

Cost of a unit ~= calls x average context x model price. Halving any factor halves the cost. Images and early exploration inflate average context for the rest of the run, so they are the first things to move out.

## Roles

| Step | Model | Sees images | Returns |
|---|---|---|---|
| 1. Map | Haiku researcher | no | Files, functions and constants to touch, 15 lines max |
| 2. Build | Select the visual implementation model for the active mode in [model routing](model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators). | only on request: one reference/result pair when a critique is ambiguous | Code, commits |
| 3. Measure | Script | n/a | Pass/fail numbers: pixel hue in a box, fps, draw calls, triangles |
| 4. Check, mechanical | Haiku (vision) | yes, cropped or downscaled | Yes/no per target in the brief: visible, clipped, overlapping, missing |
| 5. Check, taste | Sonnet (vision) | yes, cropped or downscaled | 10 lines max: what matches the target, what is off, where |
| 6. Final look | Owner | full resolution | Approve or redirect |

Step 1 is skipped when the brief already names the files. Step 4 runs every round. Step 5 runs only when step 4 passes and the target is aesthetic.

**Calibrate a checker** before relying on it in a new domain: give it one known-good and one known-bad capture. It must pass the good one and name the defect in the bad one; a checker that fails everything is as useless as one that passes everything. Missed either: use Sonnet for that step. A checker that is unsure, or disagrees with the builder twice on the same point, escalates to the next tier (Haiku to Sonnet, Sonnet to Owner) instead of triggering another rebuild.

## 5-Stage Feature Pipeline

Every new player-facing feature, UI surface, or minigame flows through 5 explicit stages (Owner, 2026-12-14, #1687). Small bug fixes, refactors, and pure data work skip Stages 2–4.

1. **Game Loop & Feel Brief** (Design): core loop, controls, and what makes it fun/tactile. For a new game or minigame, fill in `~/.agents/references/domains/game-brief.md`.
2. **Visual Keyframe / Comp** (Art Director / Designer): 1–2 concrete target images (desktop + phone), **approved before gameplay/UI code**.
3. **Playable Prototype** (Gameplay Engineer): real physics, controls, and loop on a live preview URL so it can be played and felt. A new game repeats this stage until Owner says "keep it", without the per-round checks above (`~/.claude/docs/reference/look-tests.md`).
4. **Art & Juice Pass** (Art/2D/3D Specialist): match the approved keyframe, then earn an independent **Opus `taste-reviewer` PASS** inspecting actual PNGs. **Self-graded `GATE.md` L7 passes are banned.**
5. **Wire & Ship** (Scope Lead): tests, journeys, `verdict.py` PASS, and land **ON by default**.

## Visual direction across a journey

Assign a **Visual Direction Lead** for multi-area games and substantial visual redesigns. Smaller visual tasks can use the inline single-Lead method when a continuity pass is useful. The [Visual Direction Lead playbook](skills/visual-direction-lead/SKILL.md) covers both modes.

The Visual Direction Lead owns the shared visual brief, sequence storyboard and continuity across areas, transitions and iterations. The Art Director turns that direction into place or feature specs, keyframes and look changes each round. Implementation Leads build to those specs and supply actual journey captures. The independent `taste-reviewer` judges the captures and seals the round's `taste.json` receipt. Owner gives final taste approval.

## Art direction

Aesthetic targets get a spec before code (#1519). Follow this sequence:

1. art-director spec: the `art-director` agent writes `art-spec.md` from the owner's words and references.
2. keyframes: the Lead gets keyframes or a sketch from the designer.
3. art-director keyframe approval: APPROVE or REJECT against the spec, before any build code.
4. designer build: the designer builds to the spec's Construction field.
5. taste-reviewer: scores the captures against the spec's Checklist.

When another round is allowed, the art-director turns an ITERATE verdict into at most 5 concrete changes for the designer. Skip the art-director for pure layout fixes (spacing, alignment, text) where no look is being invented.

## Unit size

- About 40 tool calls per unit. One visual target per unit, except targets that share the same files and scene, which group into one unit while it stays under 40 calls. Five unrelated targets are five units; splitting alone does not cut calls, the small context does.
- After 2 rounds without convergence, stop polishing and change the method for round 3. Record what stayed off target and what the new method changes.
- Judge a capture by whether it looks good to a visitor at native size, never by "better than last round" or the round count. If rounds plateau on the same flaws, restart through keyframes, not polish.
- After round 3, park the look for Owner regardless of verdict. Include the latest capture, verdict, and any open fixes. A fourth round requires Owner's recorded answer directing another round.
- After a rate limit, a crash or a stall: never resume the old context. The stopped unit's worktree is kept as it is (uncommitted diff included). The fresh unit starts there with a handoff of 10 lines or fewer: what is done, the diff state, capture paths, the hypothesis that failed, the next check.

## Captures that cost little

Image tokens scale with pixel count: roughly width x height / 750. Current Claude models count 28-pixel tiles after their own resizing, so treat the table as ±5%.

| Capture | Size | Tokens |
|---|---|---|
| Full frame | 1500x920 | ~1,800 |
| Full frame, half size | 750x460 | ~460 |
| Crop of the changed area, full detail | 400x400 | ~225 |
| Before/after crops side by side | 800x400 | ~435 |
| Difference heatmap, half size | 750x460 | ~460 |

Putting before and after in one image saves almost no tokens; it saves a message and makes the comparison direct.

1. **Crop at native resolution** for detail (leaves, edges, text). Downscaling the whole frame blurs what is being judged.
2. **Half size** for composition (spread, balance, silhouette).
3. **Never upscale** an image a model will view: it multiplies tokens and adds no information.
4. **Fixed camera, seed and time of day** for every capture, so before and after compare pixel for pixel.
5. **One image per check:** before and after go side by side in one image, not two.
6. **A crop is not the whole truth.** A fixed crop can pass while the change flickers in motion or clashes with the rest of the scene. Each unit's last round adds one half-size full frame from a second viewpoint, and a motion target (sway, flicker, time of day) gets a strip of 3 frames from one sequence.
7. **Full-resolution captures go to disk** for Owner and the repo's UI gate. No model views them unless a check needs a region, which it crops.

The capture tool for a project offers `--crop x0,y0,x1,y1`, `--scale 0.5` and `--diff before.png`. Build that once per project before the first art unit.

## Context hygiene inside a unit

- The map from step 1 goes in the brief, so the builder reads only the files it changes.
- Ranged reads: a file over 300 lines is read by range, not whole.
- Test and build output is capped at the source (`tail -n 40`, a summary flag).
- The builder reports in 15 lines or fewer. The conductor never reads its transcript.

## Running several units

- One wave at a time across all conductors while Owner is away; waves run in parallel only while he is present to watch usage.
- A conductor over 150k context is cleared before it receives new work.
- A unit that hits a rate limit twice is parked for Owner, not retried.

## Prove it on the first units

The savings are a prediction until measured. The first two units under this pipeline record, against the 2026-11-19 baseline: total tokens across all roles, the share of the five-hour limit used, the number of rounds, and whether Owner accepted the look. If Owner rejects more often than before, the image budget is too tight: loosen step 2 first.

## Brief checklist

A visual brief is ready when it names: the one target; the map from step 1; the model for each role; the capture view, crop box and scale; the measurable checks; the 3-round cap; and what goes to Owner at the end.
