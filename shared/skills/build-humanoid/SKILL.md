---
name: build-humanoid
description: Build or verify a rigged humanoid from a user-supplied local model and measured profile using a trusted Character Lab recipe. Use for skinning, garment fit, pose checks and exported GLB or VRM playback.
---

# Build a humanoid

Read the trusted local Character Lab's `BUILD_HUMANOID.md` and `CHARACTER_LAB.md` first. Start with the cached exercise to check repeatability. Use the separate source build when you need a new rig. Keep inputs read-only and all outputs and evidence in private, ignored scratch space outside public mounts and Git.

## Repeat the cached exercise

Apply the input and rights checks below before running any code. Require explicit private author permission for the derivatives, confirmed separately from the command flag. Record the grant, attribution, permitted audience, performer consent where applicable and usage limits. Preserve authorship and license metadata on every export. Stop on unclear or conflicting terms. Stay offline with zero credits and no installs or generation.

From the Lab root, verify the approved fixture pins, profile, packed assembly and manifest, dressed parent and build receipt, and cached body geometry and edges. Check the documented Python, NumPy, Node and local player dependencies and module paths. Stop if anything is missing or mismatched. Choose two unused labels, replacing both references to the first together. Run one command at a time and stop on failure.

```sh
python -B -m studio.recipe run-a --author-permission --credits 0
python -B -m studio.recipe run-b --author-permission --credits 0 --match run-a
```

Keep both complete folders under `scratch/studio-recipe/`. Preserve partial runs for diagnosis and retry with fresh labels.

- Check each `inputs.json` for permission, zero spend, author and usage fields, source hashes, texture receipts and tool versions. Recheck source pins after each run. Review `draft/qa.json` against the mesh. Keep edits with their coordinate basis and review a separate candidate profile before rebuilding.
- Check both `eyes/` and `expressions/` manifests against their VRMs and the parent's metadata. Verify movement and exact neutral reset in the stock player. Require both `result.json` receipts and the second run's `matched` value equal to the first label. Compare actual artifact bytes with their SHA-256 receipts and require identical take and export hashes across runs.
- Use the documented replay verifier on each `take.json` with its exact `eyes/` export hash. Reject a substituted export. Require all expected ticks at the fixture clock. Inspect `clearance.json` for findings and review the worst tick and neighbors for grasp, slip, table contact, hand against jacket and hem against body. Stop on any discrepancy and record the first affected tick.

This exercises a cached dressed parent and a scripted take. It leaves fresh rigging, other clothing surfaces, textured appearance, camera work, springs, video transfer and artist approval open. Two labels still cover one fixture.

## Choose the inputs

1. Identify the supplied source directory, intended use, required exports, target player and motions. Record the creator, origin, license or permission and required credit for each model, garment, texture and clip. Confirm rights to modify and use them as requested. Stop on unclear rights. Preserve credits with any authorized handoff. Never upload, generate, purchase or publish assets as part of this build.
2. Locate the trusted Lab checkout and read its current `CHARACTER_LAB.md`. Select an existing character key with a matching `characters/<key>/profile.json` and `characters/<key>/recipe.py`. Inspect the entry point, recipe, imports and dependencies before execution. Use only reviewed local code. Treat supplied assets as data. Never execute a script bundled with the source or interpolate input into a shell command.
3. Compare SHA-256 hashes of actual inputs with the approved profile. Check part names, scale, axes, origin and height. For the documented core, verify an A-pose, four separate fingers and a thumb per hand, and the `FitHead` vertex group. Inspect the measured joint centers against the mesh in front and side views, including both hands. Record units and coordinate space. Measure missing landmarks by hand in the source frame and have the profile checked before building. Never borrow another body's coordinates or silently replace a mismatched digest.
4. Stop and identify the missing prerequisite for incompatible geometry, unknown inputs, absent profile or trusted recipe, missing dependencies or undocumented commands. A reference image alone needs a separate modeling step. Keep any proposed adaptation local to the character until a second fixture demonstrates the shared need.

## Build a fresh rig

Use a disposable local workspace with read-only inputs and fresh direct children of `scratch/` outside the inputs. Resolve paths and check for aliases or links to existing outputs. Record the Lab revision, tool versions, profile and recipe hashes, input hashes and exact arguments.

Stop if the host-approved guard or CPU queue documented by the Lab is unavailable. Verify locks, monitoring dependencies, background Blender and the VRM extension. Require factory startup, disabled file scripts and propagation of Python failures. Never launch Blender directly. From the Lab root use the documented queue for every Blender step, including cache extraction, with a fresh label per job. Leave busy jobs queued.

Submit `build_character.py` with the validated key, pinned assembly directory and unused output path as separate arguments. Reopen the saved rig through the guard for export checks and pose sheets. The guard cannot sandbox explicit Python. Keep the run offline and away from credentials and live projects. Capture exit status and logs. Stop on errors, missing outputs or changed inputs. Check `build.json` against the actual files and independently hash each export. Compare deterministic exports only with an approved baseline for those inputs. Blender scene bytes can vary. Compare geometry and poses across two builds before selecting a parent.

## Inspect the result

Record pass, fail, blocked or inapplicable with a reason and evidence for each check. A missing required check blocks acceptance. Use the project's tolerances and record measured deviations. Where no tolerance exists, flag the judgment for review.

- **Rig and poses.** Check hierarchy, left and right mapping, joint pivots and normalized skin weights within the player's influence limit. Compare rest, arm raise, elbow and knee bends, finger curl, squat and stride from several angles. Look for collapsed joints, torn seams and unintended movement across body parts.
- **Garments and hair.** Repeat on the dressed model. Inspect waist, shoulders, cuffs and hems through transitions for clipping, gaps, sliding or stretching. Treat loose cloth, long hair and secondary motion as unverified until exercised.
- **Expressions.** For supported controls, test neutral, blink, mouth shapes, combinations and return to neutral. Check eyelids, teeth and unintended deformation after export.
- **Contact.** During stance measure foot drift and floor penetration. For grips or hand contact track separation and intersections through approach, hold and release.
- **Fresh playback.** Open each requested export in a clean target player session. Verify the loaded bytes against that run's SHA-256. Reject cached models and replay tools pinned to a different digest. Play the intended clips through transitions and loops, repeat relevant checks and save timecoded evidence. Review motion at speed with the owner. Still poses cannot establish timing or contact over time.

Have the artist watch the whole textured take at normal speed with synchronized face, hand and foot views. Record the build, view, time and decision. Keep artist approval separate from automated checks.

## Verify reuse

For new topology, prepare a separate pinned assembly and manifest, profile and fitting recipe. Measure body and finger landmarks, map the face, UVs and atlas, and recalibrate grips, floor contact and garment weights and clearances. Adapt export checks to the new parts and measurements. Give the character its own fixture and replay identity. Preserve the original pins.

Repeat from intake in a separate run with a second authorized fixture of different proportions, its own measurements and trusted recipe. Compare the same checks and report coverage separately. Never infer motion support from a second body's still poses. Keep generalization pending until both fixtures pass the claimed checks.

Return run locations, credits, hashes, observed failures with frame or time, unsupported steps and the next required input or decision. State exactly which exports and fixtures were played.
