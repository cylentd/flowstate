# Motion

The checks that separate alive from rigid, with starting numbers from standard practice
(Thomas and Johnston's 12 principles; Williams, *The Animator's Survival Kit*), tuned on
Koikatsu story renders (2026-12-18). Times in seconds; at 60 fps 0.1 s = 6 frames.
**Must** checks block a take; **should** checks are scored.

## 1. Ease (slow in, slow out)

| # | Level | Check |
|---|---|---|
| 1.1 | must | No linear curve between two different pose values (position, rotation, camera, speed). Allowed: stepped tracks (face patterns, clothes) and the last 0.05 s into an impact |
| 1.2 | must | Every move eases out of its start and into its end: the first and last 20 % of its time cover at most 10 % of its distance each |
| 1.3 | must | No dead stop inside a move: a key the motion passes through has a non-zero tangent (spline, Catmull-Rom speeds). Zero tangents only at real stops and reversals |
| 1.4 | should | Impacts are fast in (last 80 % of the drop in at most 0.05 s), overshoot 5-15 %, settle in 0.1-0.15 s |
| 1.5 | must | Speed changes ease over at least 0.3 s |

Recipe that worked for a bounce cycle: rise 70 % of the cycle, drop 30 % following u^3 (3x the
mean speed into the impact), dip 10 % below the impact 0.045 s after it, back up by 0.13 s;
snap impacts onto nearby cuts.

## 2. Offset, overlap and follow-through

| # | Level | Check |
|---|---|---|
| 2.1 | must | No two body parts start or stop on the same frame. Chain order: hips lead, spine 0.03-0.07 s later, head 0.07-0.1 s after the spine, hands 0.05-0.13 s after the arm root |
| 2.2 | should | Intent moves (a look) run the other way: eyes first, head 0.05-0.1 s later, torso 0.1-0.2 s after |
| 2.3 | must | After the body stops, hair, bust, hands and head keep moving 0.1-0.25 s and settle with shrinking swings |
| 2.4 | must | Secondary physics is on and reacts to each impact (physics.md) |
| 2.5 | should | On impact the body compresses top-down: hips first, spine and head 0.03-0.07 s later, bust 0.05-0.1 s and rebound |

## 3. Moving holds

| # | Level | Check |
|---|---|---|
| 3.1 | must | No visible part frozen for more than 1 s |
| 3.2 | must | Breathing: 3-5 s cycle at rest, 1.2-2.5 s exerted; spine 0.5-1.5 degrees, shoulders 2-5 mm. Inhale about 40 % of the cycle; the neck counter-rotates so the head stays level |
| 3.3 | should | Weight shift on holds over 3 s: hips sway 0.5-1.5 cm over 4-8 s (uneven frequencies, e.g. 0.13 / 0.21 / 0.17 Hz) |
| 3.4 | must | Eyes live: blinks every 2-6 s at uneven gaps, a gaze shift at least every 3 s on a held close-up |
| 3.5 | should | Face changes at least every 3-4 s on a held close-up (pattern or open amount) |

## 4. Arcs

| # | Level | Check |
|---|---|---|
| 4.1 | must | Head and hand paths curve; a part travelling over 10 cm in a straight line fails |
| 4.2 | should | Root translation gets a sideways or forward component of 10-30 % of its main axis |

## 5. Variation

| # | Level | Check |
|---|---|---|
| 5.1 | must | Repeated cycles differ: amplitude 10-25 %, period 5-15 %; no two neighbours match |
| 5.2 | must | Idle noise layers two or more frequencies that don't divide each other |
| 5.3 | should | A stock loop seen more than twice gets speed drift, a pattern change, an overlay or a cut |
| 5.4 | should | Rhythm builds toward the peak of a scene: period shortens (up to 10 %), amplitude grows (up to 12 %) |

## 6. Transitions

| # | Level | Check |
|---|---|---|
| 6.1 | must | A clip swap blends over 0.3-0.5 s or sits under a cut; no bone jumps over 5 cm in a frame |
| 6.2 | must | Position or rotation jumps happen only under a cut |
| 6.3 | should | Anticipation: a small move opposite the new direction (5-10 %) 0.1-0.2 s before |

## 7. Contact

| # | Level | Check |
|---|---|---|
| 7.1 | must | Pinned contacts (hands on props or partners, feet on the floor) neither slide nor pop when an added layer moves the body. Re-probe after every layer change |
| 7.2 | must | Added offsets don't push bodies through each other or the set |
| 7.3 | must | Limbs clear the body's own volume: stock clips made for slim bodies send arms through a larger bust or hair. Push the arm out about the body's forward axis in small steps until it clears stand-in spheres (rigging-weights.md) |

## Additive layers (the pattern that made it work)

Stock clips are rigid but correct. Keep them and add life on top: a per-frame pass after the
animation system and before physics multiplies small rotations onto the bones (breath, sway,
noise, head lag, hand settle, hip follow-through, gaze). Rules learned:
- Tools that set a bone's rotation (FK guides, pose editors) **replace** the clip; they are for
  fixed corrections, not life.
- Never rotate the root, hips or waist: contacts and pins hang off them.
- Skip a hand that holds something (it is pinned).
- Drive every layer from a per-scene schedule file so a scene can opt out.
- In three-vrm the order is mixer, then procedural layers, then `vrm.update` (springs last).

## Judging

Score a take check by check (pass / fail / n/a with the failing time), then compare it side by
side with the previous take. Key-level checks (1, 5, 6.2) can be linted from the keyframes;
everything else needs the video.
