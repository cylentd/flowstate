# Game speed and loading

At phone size, measure draw calls, triangles, shader count and compile time, bytes downloaded before play, and frame times. Target the largest measured cost. Change one thing at a time and compare the same scene before and after. Get approval for any change to the look.

## Browser speed tests

- Time the first playable frame on a fast connection and at 1.6 and 24 Mbps. Start each run with a cold cache.
- Record the actual graphics renderer.
- On a Mac, pass `--use-angle=metal --enable-gpu --ignore-gpu-blocklist` only to the Chromium test process.

On 2027-01-01, two Grid Blaze runs used the same Mac and build in headless Chromium with a 390 × 844 viewport at device pixel ratio 2. Each measured gaps between `requestAnimationFrame` callbacks while the page was visible.

| Mac flags | Phase | Gaps | Median | Renderer |
|---|---|---|---|---|
| Without | Near entry | 10 | 279 ms | Unknown |
| With | Idle | 300 | 16.7 ms | ANGLE Metal, Apple M4 |

These intervals include more than GPU work. Different phases and sample sizes prevent a controlled speed comparison.

## Options

Choose only techniques that address the measured cost. For profiling tools, see `~/.agents/references/domains/performance.md`. Sources checked 2027-01-01.

| Technique | What it does | When to use | Cost or risk |
|---|---|---|---|
| [Frustum culling](https://threejs.org/docs/pages/Object3D.html) | Skips off-camera objects | Large scenes | Bad bounds cause popping |
| [Occlusion culling](https://docs.godotengine.org/en/stable/tutorials/performance/optimizing_3d_performance.html) | Skips hidden objects | Walls hide large areas | Visibility checks cost time |
| [Level of detail (LOD)](https://docs.godotengine.org/en/stable/tutorials/performance/optimizing_3d_performance.html) | Simplifies distant models | Many distant triangles | Visible switches, extra assets |
| [Billboard impostors](https://docs.godotengine.org/en/stable/tutorials/performance/optimizing_3d_performance.html) | Replaces models with flat images | Far scenery | Looks flat up close |
| [Batching](https://threejs.org/docs/pages/BatchedMesh.html) | Combines draws sharing a material | Many different meshes | Setup and memory overhead |
| [Instancing](https://threejs.org/docs/pages/InstancedMesh.html) | Draws copies of one mesh together | Repeated props | [Group culling](https://docs.godotengine.org/en/stable/tutorials/performance/using_multimesh.html) can draw hidden copies |
| [Shared trim textures](https://wiki.frozenbyte.com/index.php/3D_Asset_Workflow%3A_Tile_Textures_and_Trimsheets) | Reuses strips across models | Modular surfaces | UV constraints, visible repetition |
| [Baked lighting](https://docs.godotengine.org/en/stable/tutorials/performance/optimizing_3d_performance.html) | Precomputes light into textures | Static scenes | Larger download, fixed shadows |
| Fake light cones ([material](https://threejs.org/docs/pages/MeshBasicMaterial.html), [shape](https://threejs.org/docs/pages/ConeGeometry.html)) | Draws beams as transparent unlit cones | Decorative beams | Overdraw, no light on surfaces |
| Fewer shader variants ([renderer](https://threejs.org/docs/pages/WebGLRenderer.html), [variants](https://docs.unity3d.com/6000.0/Documentation/Manual/shader-variants.html)) | Compiles fewer programs at startup | Compilation stalls | Less material variety |
| [Mesh quantization](https://github.com/KhronosGroup/glTF/blob/main/extensions/2.0/Khronos/KHR_mesh_quantization/README.md) | Stores vertex data in fewer bits | Heavy geometry | Precision loss, loader support |
| [Tree shaking](https://webpack.js.org/guides/tree-shaking/) | Removes unused code | Large bundles | Incorrect settings can drop initialization code |
| [Procedural generation](https://docs.godotengine.org/en/stable/tutorials/3d/procedural_geometry/index.html) | Builds geometry from code | Large repeatable landscapes | Startup CPU time |
| [Synthesized audio](https://developer.mozilla.org/en-US/docs/Web/API/BaseAudioContext/createOscillator) | Generates sound in code | Simple effects | Limited realism |
| [Defer nonessential assets](https://developer.mozilla.org/en-US/docs/Web/Performance/Guides/Lazy_loading) | Fetches only what starting play requires | Large downloads | Later waits or pop-in |
| [Object pooling](https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Pool.ObjectPool_1.html) | Reuses objects | Frequent spawning | Retained memory, stale state |
