# Secondary physics (bust, glutes, hair, cloth)

Springs on bone chains. Tune them by measuring, not by eye: record how far each chain tip moves
relative to its body bone during a reference motion, then change one setting and measure again.
Method from a Tripo-generated VRM character in three.js, reused in Koikatsu (both 2026-12-18).

## Measure

- Pick a reference motion with impacts (a dance, a jump loop) and a 3-6 s window of it.
- Record each tip's position every frame in its body bone's rotation frame; report swing (largest
  distance from the mean or from rest) and span per axis, in cm.
- Runs differ by about 1 cm; compare two runs before believing a change.
- Check stills at the extremes for tearing and for strands entering the face or shoulders.

## Reference numbers

| Part | Koikatsu stock | Koikatsu tuned | VRM (three-vrm) tuned |
|---|---|---|---|
| Large bust tips | 10-11 cm swing (15-18 cm span) | stock | ~20 cm travel |
| Glutes | 4-5 cm | 6-7 cm | 9.5 cm travel |
| Bob hair tips | 5-7 cm | stock (length-capped) | 10-17 cm travel |

## Which setting moves what

| Setting (Unity DynamicBone / VRM spring) | Effect | Learned |
|---|---|---|
| Elasticity / stiffness pulling back to pose | how hard the chain returns | Koikatsu glutes: elasticity x0.4 took them from 4-5 to 6-7 cm; stiffness alone did nothing. VRM hair: stiffness 0.9 -> 0.45 for "looser" |
| Damping / drag | how fast swings die out | VRM hair: drag 0.45 -> 0.3 |
| Inert | share of the body's motion the chain copies rigidly | High inert (0.7) on hair makes it ride along with the head |
| Gravity | droop and weight | VRM hair 0.08 -> 0.15 |
| Swing cap / move limit | max angle from rest | Hair 30 -> 38 degrees; past ~40 a bob reaches the cheeks and shoulders. Glutes 22 degrees, bust 35 |
| Chain length | max travel | Short chains (a blunt bob) stay at 5-7 cm whatever the springs; only longer hair responds |

## Making chains where the rig has none

Generated rigs (Tripo, Mixamo) come with no secondary bones. Add them at export time so the
expensive steps (texture bake) are not redone:

- **Bust:** two bones per side (root behind the breast, tip at the peak) with whole-breast
  weights that fade at the rim and stop at the chest wall.
- **Glutes:** one bone per side from a pivot at the hips' depth to the cheek peak (the median of
  the rear-most 5 % of verts in the cheek band). Weight is a soft ellipse around the peak, taller
  above than below (the thigh owns the fold), fading in from 15 % of the pivot-to-peak depth,
  at most 0.85 (the hips keep the rest).
- **Hair:** chains on angle sectors around the head axis (back, +/-45, +/-90 degrees). Find each
  sector's hair verts (head-weighted, below the strand root), set the chain end and radius from the
  hair actually there, and weight by angle blend x front mask x root ramp x shell depth. Skip
  sectors toward the face (past ~110 degrees from the back): chains there weighted the cheeks.
- Take each new weight proportionally from the vertex's existing influences, then cap at 4
  influences and renormalise (rigging-weights.md).

## Rules

- Multiply the engine's own per-bone values instead of setting absolutes: chains keep their falloff.
- Apply every frame if the engine can reset them (clothes changes, slider changes).
- The bust needs colliders against the arms and ribcage; glutes and hair can do without.
- Run physics in body space with a swing limit, or fast moves fling the chain (three-vrm: set each
  joint's `center` to the character's scene root and give it a cone limit).
- After a collider change, check the exported file still links the colliders to the springs
  (vrm-pipeline.md: a stale reference dropped them silently once).
