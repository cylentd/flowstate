# Skin weights on auto-rigged meshes

What went wrong with an auto-rigged (Tripo, VRM-spec) character in dance clips, and the fixes
that worked (2026-12-18). The same checks apply to Mixamo auto-rigs and any mesh weighted by a tool.

## Rules

- **Cap at 4 influences per vertex, then renormalise.** glTF and VRM players keep only 4. A
  vertex with 6 in Blender looks fine there and tears in three.js. Cap in the build, after every
  step that adds bones, so the Blender preview matches the player.
- **Weld UV-seam vertices before decimating.** glTF splits vertices along UV seams; decimating the
  split mesh tears the seams open. Weld at about 1e-5 m first.
- **Smooth the hip seam.** Auto-rigs draw a hard line between hips, spine and thighs, so a deep
  squat creases the outer hip. About 10 passes of weight smoothing at 0.5 on the vertices those
  bones dominate (each pass spreads about one edge ring, ~1 cm on a 50k-face body).
- **Keep the thighs off the lower back.** The auto-rig gave the thigh bones 15-25 % of the lower
  back and upper glutes, up to ~8 cm above the hip joint, and the hips bone almost nothing. In a
  deep squat the thighs swing forward and drag the waistband and flatten the glutes. Fix: hand up
  to 90 % of that thigh weight to the hips, ramping in from 7 cm below the hip joints over 12 cm,
  back half only (the front crease is fine). The glute fold below stays on the thighs.
- **Give the crotch midline some hips weight** (about 40 % of its thigh weight, fading over
  3.5 cm to each side), or spread legs pinch it flat between two thigh rotations.
- **New secondary bones take weight proportionally** from the vertex's existing influences, never
  by overwrite, so the total stays 1 (physics.md).

## Test

- **Probe numbers before pictures:** print the top bones by height in bands along the back
  midline, the side and the inner thigh. A thigh bone above the hip joint on the back is the smell.
- **Worst-case stills:** pose the clip that stresses the area most (for hips: a deep-squat dance;
  for shoulders: arms overhead) and render back, side and three-quarter-back views at the three
  lowest-hip frames (at least 25 frames apart). Ortho camera framed on the hips.
- **Before and after in one sheet:** render old and new weights from the same frames in two
  parallel Blender runs and paste them into one grid. Then repeat the stills in the real player.
- **Colour the weights** for one bone at a time (workbench, vertex colours) to see where a new
  chain reaches: hair chains on the face side painted the cheeks.

## Arms through the body

Stock clips are animated on slim bodies, so on a larger bust the arm paths cross the chest and
raised arms cut through the hair. Weights cannot fix this. A per-frame pass after the clip swings
each upper arm outward about the body's forward axis in 3-degree steps (at most 15 steps) until
the upper and lower arm clear spheres standing in for the bust (radius ~half the breast width)
and the head. Then the bust springs' arm colliders handle the rest.
