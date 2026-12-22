# Generated mesh to VRM 1.0, and three-vrm at runtime

A pipeline that turned a Tripo VRM-spec rig into a game-ready VRM 1.0 played in three.js
(2026-12-18). Blender 5.2 headless (`-b --factory-startup`) with the VRM add-on; three-vrm v3.

## Choosing between Tripo and Direct3D-V3

Keep Tripo for animated characters on systems with 8 GB VRAM and 32 GB RAM. This pipeline
starts with a rig. [PixelArtistry's Direct3D-V3 1.1 workflows](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3-1.1)
refine a coarse mesh and leave rigging and skin weights to a separate step.

In the author's single run on a dwarf, workflow 03 Low VRAM peaked at 7.0 GB VRAM and
33.4 GB system RAM with VecShape, 6 GB mode, Remesh and textures off. Workflow 04 with
watertight processing and textures peaked at 10.0 GB VRAM and 51.3 GB RAM. The author
used an RTX 5080 with 16 GB VRAM and 48 GB RAM and reported paging to disk.
Neither run establishes performance on an 8 GB card with 32 GB RAM.

Revisit when memory use falls or more memory is available. Start with a static prop to
isolate mesh quality. For a character, use the same reference image and compare facial
likeness, joint deformation and time to a working VRM at the same face count.

Checked 2026-12-22 against the author's December 16 benchmarks. No local generation test.

## Build steps (one command, each step cached and logged)

| Step | Does | Lesson |
|---|---|---|
| prep | Weld UV-seam verts, decimate to ~50k faces, orient (faces -Y, left +X, Z up), scale to height, add bust bones | Cache the welded, decimated base; rebuilding it is the slow part |
| tex | Smart UV on the low mesh, bake base colour and normal from the raw multi-million-face mesh with a cage | Cage extrusion ~6 mm and ray distance ~2 cm on a 1.5 m body |
| clean | Paint generator outline strokes out of skin UV regions | Write a debug image of what was painted; check it never touches the face |
| export | Add glute and hair chains, fix weights, map humanoid, springs, colliders, clear custom normals, write .vrm and a test clip as .vrma | Add secondary bones here, not in prep, so new chains need no re-bake |
| check | Re-import the .vrm in a clean scene; fail if humanoid, springs or colliders are missing | Read the file, not the Blender scene: the scene looked right when the file was wrong |

Keep every tunable in a per-character JSON next to the source mesh, with defaults in code.

## Blender gotchas

- **Stale collection references.** `springs.add_spring()` and `add_collider_group()` grow a
  collection, and Python references to earlier items then point at stale memory. Writes through
  them vanish without an error: the bust springs lost their collider groups this way. Re-fetch
  items by name (`for s in spr.springs if s.vrm_name.startswith('Bust_')`) after adding.
- **Order matters:** add bones and weights, then smooth, then cap at 4 influences, then normalise.
- **Custom split normals** from the generator break under decimation; clear them before export.
- Module names can collide with another repo's tools on `sys.path` (a game repo's Blender tools
  already had `tripo_weights`); check a new module name is unused before importing it.

## Springs and colliders in the file

- Bust: 2 joints + end, hit radius scaled to the bust bone length, colliders on both arm segments
  (capsules at ~0.9x the arm's median skin distance) and one capsule across the ribcage just behind
  the resting bust joint. Warn when a joint starts inside a collider: it jitters.
- Glutes and hair: springs with no collider groups.
- Check `VRMC_springBone.springs[].colliderGroups` in the glTF JSON directly when in doubt.

## three-vrm runtime

- Set each joint's `center` to the character's scene root so the sim runs in body space; in world
  space, running at full speed leaves the bust behind until it swings through the back.
- Add a cone limit per joint (`VRMSpringBoneLimitCone`) by bone name: bust 35, glutes 22, hair 38
  degrees. Reset joints after changing settings.
- Frame order: mixer, procedural layers (motion.md), arm clearance, then `vrm.update(dt)`.
- An impulse (poke, landing) is a shift of the joint's current tail without its previous tail, so
  the verlet step reads it as velocity.

## Clips

- Mixamo FBX clips retarget onto the VRM humanoid in Blender and export as .vrma; keep one shared
  clip library for every character and game rather than copies per project.
- Crossfade clip swaps over 0.3-0.5 s (motion.md 6.1).

## Testing without a GPU

- Playwright on Chromium with `--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader`
  renders three.js headless. Expose test hooks on `window` (ready flag, freeze a clip at a time,
  set the camera, probe bone positions) so stills and numbers come from the real player.
- Smoke test every key binding and the console error count; jiggle test records tip travel per
  chain (physics.md); clipping test reports the bust-to-arm gap per clip.
- Stills prove framing and tearing only; the owner judges motion live.
