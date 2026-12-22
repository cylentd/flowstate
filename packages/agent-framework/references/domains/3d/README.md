# 3D and animation craft

What makes a rigged character and an animated shot look alive and well made, independent of the tool.
Each page gives the rule, the numbers that worked, and what failed. Project repos hold the
engine-specific how-to and link back here.

Verified: 2026-12-18. Sources: a Koikatsu CharaStudio video pipeline and a Tripo-to-VRM character
played in three.js (both 2026-12).

| Page | Covers |
|---|---|
| [motion.md](motion.md) | Ease, offset and follow-through, moving holds, arcs, variation, transitions: the motion rubric |
| [camera.md](camera.md) | Shot sizes, angles, continuity, coverage, camera moves, cuts, shake |
| [physics.md](physics.md) | Spring bones for bust, glutes and hair: measure tip travel, tune by numbers |
| [look.md](look.md) | Rim and key light, colour grade, depth of field, sharpening, encode settings |
| [sound-sync.md](sound-sync.md) | Mouth timed to voice from loudness; where sound lives in the pipeline |
| [rigging-weights.md](rigging-weights.md) | Skin weights on auto-rigged meshes: influence caps, seams, pelvis, how to test |
| [vrm-pipeline.md](vrm-pipeline.md) | Tripo vs. Direct3D-V3 for character meshes, VRM 1.0 export in Blender, three-vrm runtime, Mixamo clips, checks |

## Working rules that hold everywhere

- Judge motion on video, never on stills: a frame sheet shows clipping and framing, not timing.
  The owner judges motion; models are weak at it.
- Change one thing, measure it, compare side by side with the old take.
- Prefer additive layers on top of stock animation over replacing it (motion.md).
- Tune physics, weights and light on stills or probes first; record only when the numbers look right.
- Keep project pages engine-specific and link here for the general rule, so nothing is mirrored by hand.
