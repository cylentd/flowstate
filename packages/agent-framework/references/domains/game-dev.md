# Game dev library and reference shelf

Starting a new game or minigame? Fill in the [game design brief](game-brief.md) first.

Character rigging, skin weights, VRM, spring physics and animation craft: [3d/README.md](3d/README.md).

Verified: 2026-12-03. Keep simulation state and rules pure inside `core/` (deterministic step function over plain state) and keep rendering, audio, and input behind `adapters/`. Try Canvas 2D before WebGL for simple board or HUD games.

## Engines, rendering, physics, and audio

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [pixijs/pixijs](https://github.com/pixijs/pixijs) | Fast 2D WebGL renderer with sprites, batching, and filters | Custom 2D browser game or tactical canvas needing high sprite throughput |
| [phaserjs/phaser](https://github.com/phaserjs/phaser) | Batteries-included 2D HTML5 game framework (scenes, tilemaps, arcade physics) | Full 2D web game where you want scene, camera, and input plumbing ready out of the box |
| [mrdoob/three.js](https://github.com/mrdoob/three.js) | 3D WebGL / WebGPU rendering engine | Real 3D worlds, lighting, shaders, and skeletal meshes in the browser |
| [pmndrs/react-three-fiber](https://github.com/pmndrs/react-three-fiber) | Declarative React renderer for Three.js | 3D scenes embedded in a React app sharing UI state |
| [godotengine/godot](https://github.com/godotengine/godot) | Open-source 2D and 3D native/web game engine | Desktop, mobile, or full-featured indie games beyond a browser app |
| [bevyengine/bevy](https://github.com/bevyengine/bevy) | Data-driven Rust ECS game engine | High-performance native or WASM games where ECS architecture is central |
| [dimforge/rapier](https://github.com/dimforge/rapier) | Deterministic 2D and 3D rigid-body physics (Rust + JS/WASM) | Accurate collisions, raycasts, or replayable physics simulation |
| [liabru/matter-js](https://github.com/liabru/matter-js) | Lightweight 2D rigid-body physics in JS | Simple 2D physics toys or web games without WASM setup |
| [goldfire/howler.js](https://github.com/goldfire/howler.js) | Cross-browser Web Audio API wrapper with audio sprites | Reliable sound effects, spatial audio, and mobile unlock handling |
| [greensock/gsap](https://github.com/greensock/GSAP) | Tweening and timeline choreography | UI transitions, hit-stop, camera punch, and card/HUD game feel |

## Fluid sprite motion

[Kuuki0318’s demo thread](https://www.reddit.com/r/aigamedev/comments/1yqygqp/i_was_just_vibecoding_all_day_and_it_ended_up/) (read 2026-12-22) describes pixel artwork with a 3D rig. The author chose separate references for the look and the action, and named Alabaster Dawn as a main influence. The thread leaves the sprite angles and rendering method open.

### What to watch in the clip

- **00:02.6–00:02.9** The runner reverses direction. Her ponytail streams left, then right, making the turn readable even at a small scale.
- **00:05.8–00:06.4** A pink arc sweeps up from near the ground. It clears around 00:06.2, revealing the next pose before the second arc appears. Leave a gap between trails so the player can see the change of stance.
- **00:21.3–00:21.9** The fighter dashes left. A pale copy of the starting pose breaks into dots and disappears by 00:21.7. The fighter then dashes right. The solid figure always marks the current position.

### Try one move

1. Pick one short action. From the art reference, sketch the silhouette at game size. From the movement reference, mark when the character prepares, makes contact and settles. Record which part stops last.
2. Try those beats on the current character first. For a landing, plant the feet at contact, let the body dip, then finish the wing fold or ear swing. See [motion and follow-through](3d/motion.md).
3. If turns still look stiff, try driving the parts from a skeleton. Project the joints into screen space and choose a directional drawing for each part. Hold the previous drawing through small reversals near an angle boundary to prevent flicker. Check which arm should pass behind the torso.
4. Compare the same input at normal speed and game size. Check that the landing reads clearly with effects off. Step through contact to catch foot slip, face changes or a one-frame pop in the outline.

For loose fabric, a commenter linked [Sprite Fusion’s Pixel Cloth](https://www.spritefusion.com/game-dev-atlas/pixel-art/pixel-cloth). Pin a small grid to the shoulders, let the hem trail the turn and sample the sprite with nearest-neighbor filtering. Try this separately so you can tell what the body motion contributes.

## Assets, procedural content, VFX, and navigation

Verified: 2026-12-16.

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [zeux/meshoptimizer](https://github.com/zeux/meshoptimizer) | Mesh optimization, with the `gltfpack` glTF compressor | Shrinking 3D assets; after packing, check animation clips, sockets, the runtime decoder, and images separately |
| [Auburn/FastNoiseLite](https://github.com/Auburn/FastNoiseLite) | Portable noise library | Generating procedural noise masks, terrain, or variation |
| [effekseer/Effekseer](https://github.com/effekseer/Effekseer) | Particle effect editor and runtimes | Authoring particle VFX, or studying effect timing |
| [RodZill4/material-maker](https://github.com/RodZill4/material-maker) | Node-based procedural material authoring | Creating tileable textures and PBR materials without hand painting |
| [recastnavigation/recastnavigation](https://github.com/recastnavigation/recastnavigation) | Navigation mesh generation and pathfinding (Recast and Detour) | Agents need to path across 3D level geometry |

## Patterns and agent skills

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [munificent/game-programming-patterns](https://github.com/munificent/game-programming-patterns) | Bob Nystrom's *Game Programming Patterns* (game loop, ECS, spatial partition, object pool) | Designing simulation loops, entity storage, or collision spatial structures |
| [Xyloforge/claude-game-skills](https://github.com/Xyloforge/claude-game-skills) | Agent skills for web games (game feel, camera, audio, balance-testing bots, perf) | Auditing browser game feel, audio, and headless bot balance testing |
| [HermeticOrmus/claude-code-game-development](https://github.com/HermeticOrmus/claude-code-game-development) | Godot, Unity, and Unreal agent plugins and manuals | Working inside a native game engine project |
| [gamedev-skills/awesome-gamedev-agent-skills](https://github.com/gamedev-skills/awesome-gamedev-agent-skills) | Curated index of engine-agnostic game-dev agent skills | Looking for niche genre or engine skills |
| [MengTo/Skills](https://github.com/MengTo/Skills) | Large MIT skill pack (~300 skills, Three.js-first: game systems, combat VFX, 3D scenes, landing pages). Read selectively; many SKILL.md files are 20-line recipes | Polishing 3D web-game combat (`game-combat/game-dev-combat-skill-polish`: stepped-clock filming, blind two-judge scoring, what moved scores); data-driven enemies and movesets (`game-development/build-threejs-enemy-systems`); feel numbers (`pixel-game`); cozy-loop systems (`build-game-inventory`, `-cooking`, `-farming`, `-fishing`, `-monster-system`: atomic transfers, one growth clock, idempotent settlement) |

Verified MengTo/Skills: 2026-12-19. For a stylized Three.js world, `3d/` adds `3d-four-seasons` (one damped season-weight vector, resolved from base values each frame; normal-based snow), `3d-falling-leaves` (instanced tumble, recycled ahead of the camera), `3d-sky-background` (sky, environment map and sun kept separate; never rebuild PMREM per frame) and `3d-retina-resolution` (renderer and composer pixel ratios, quality steps with hysteresis; ignore its 200% default on phones). For a desktop High or Ultra tier, the heavy skills apply: `3d-ultra-realistic-water` (Gerstner waves faded at pixel footprint, sky-matched fog), `3d-sky-rays` (half-res light shafts, 24-48 samples), `3d-underwater-god-rays`, `3d-harbour-water` (buoyancy probes, wake buffer, reflector pass) and `3d-high-resolution-textures` (GPU memory per texture, foliage atlas padding). They target a photoreal look, so pass them through the game's art direction, and keep them out of the phone tiers. For rigged characters: `game-development/image-to-rigged-character` (`references/fixes.md`: Tripo clips start a frame late and don't close, so shift tracks to 0 and append the first key, `fixLoop`; recentre hips after "stay in place"; dark hair metalness 0, roughness 0.42 or more; Tripo rig limit 100k triangles, Smart Mesh overshoots ~15%) and `character-rig` (`references/motion.md`: two-bone IK foot planting, lock thresholds 1-2 cm in and 3-5 cm out, retarget as `targetRest × B × delta × B⁻¹`, report p95 foot slip per limb; plus a symptom table with a first test for each). `game-combat/game-dev-combat-animation` flags bad keys (raise over 100°, flex outside 12-140°). Several character skills assume paid services (Tripo, Meshy, Rokoko, Higgsfield) and cite third-party motion data; check terms before reusing clips. Skip `game-dev-character-model`: it fetches videos through a third-party X proxy. The rest of `3d/` is landing-page props, photoreal materials and Blender pipelines. The deep skills have scripts and references; the short ones (`optimize-threejs-games`, `design-game-encounters`, `ship-web-games`) are generic checklists. Its `author-game-levels` presents one project's flat-world limit as a rule. Reference it only; don't install it, because some `codex` scripts read API keys from `.env`.

## Rules

- **Fixed timestep simulation:** advance game physics and rules with a fixed `dt` accumulator; interpolate only in the renderer. Never tie game speed to `requestAnimationFrame` delta.
- **Seeded determinism:** pass a seeded PRNG into `core/` so balance bots, replays, and regression tests reproduce the exact run.
- **Headless simulation first:** unit tests and balance-testing bots must run `core/` with zero DOM or WebGL dependency.
- **Hot-loop allocation discipline:** reuse vectors/particles via object pools; never allocate inside per-frame tight loops or call `getImageData` every frame.
- **Lifecycle safety:** pause the loop on `document.visibilitychange`, clamp huge `dt` spikes after tab switches, and cap `devicePixelRatio` at 2.
