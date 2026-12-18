# Modern CSS for motion and 3D

Purpose: what native CSS can do for motion and 3D, and where it stops, so a library is not chosen from memory.

Last verified: 2026-09-21 (web search: modern-css.com, MDN, CSS-Tricks). Learned-in-practice lines are dated.

- Baseline: same-document View Transitions (2025), `@starting-style`, scroll-driven `animation-timeline: scroll()/view()` (2026), trig `sin()/cos()`, `@property`, `offset-path`, individual `translate`/`rotate`/`scale`, `shape()`, `sibling-index()`.
- Cross-document View Transitions: Chrome 134, Safari 18.2 only.
- CSS 3D is real 3D for boxes: `transform-style: preserve-3d` cuboids, six faces each, keyframe-animated joints.
- Limits: no curves or spheres, no lighting or shadows (fake with per-face brightness), z-fighting, and `opacity`/`filter`/`clip-path` on a 3D parent flattens its children.
- 2026-09-27, worker-app: `clip-path` on many small 3D-turned slices is the expensive part (pack edge: 15.8 fps vs 53 without, at 4x throttled CPU). Shape 3D slices by size, not clipping. Measure with CDP `Emulation.setCPUThrottlingRate` before guessing.
- worker-app: a huge ground plane in the same 3D context gets sorted over standing figures. Put ground and standing things in two sibling 3D layers with the same transform.
