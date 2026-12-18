# Motion and graphics libraries

Verified 2026-12-03. Versions and bundle sizes are not pinned here; check the repo before adding one. Broader UI primitives, icons, and chart libraries live in `~/.agents/references/domains/ui-ux-design.md`.

Try native first: CSS transitions, `@keyframes`, `linear()` springs, View Transitions, and scroll-driven animations cover most micro-interactions with zero bytes (`~/.claude/docs/reference/modern-css-motion.md`). Reach for a library only when the job needs something CSS cannot do.

| Library / Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [Motion](https://github.com/motiondivision/motion) (`motiondivision/motion`) | Springs, gestures, layout animation, SVG attributes | JS needs a real spring on a value CSS cannot tween (SVG `points`, a number count-up), shared-layout transitions, or drag with inertia |
| [GSAP](https://github.com/greensock/GSAP) (`greensock/gsap`) | Timeline sequencing, `ScrollTrigger`, `Flip`, SVG morphing | Several animations must run as one choreographed timeline, scroll-scrubbed scene, or path morph |
| [Lenis](https://github.com/darkroomengineering/lenis) (`darkroomengineering/lenis`) | Smooth inertial scrolling (pairs natively with GSAP `ScrollTrigger`) | Persuade or editorial pages where scroll pacing is part of the direction; never on Read/Operate tools |
| [Vanta](https://github.com/tengbao/vanta) (`tengbao/vanta`) | Drop-in Three.js / p5.js WebGL animated backgrounds | A Persuade hero needs an atmospheric live backdrop without hand-writing shaders |
| [React Bits](https://github.com/ownerhdev/react-bits) (`ownerhdev/react-bits`) | Copy-paste animated React components (text motion, interactive cards, backgrounds, shaders) | A React page needs a specific crafted interaction or shader component without pulling a full UI kit |
| [anime.js](https://github.com/juliangarnier/anime) (`juliangarnier/anime`) | Lightweight timeline + stagger | GSAP-style staggers in a small bundle |
| [PixiJS](https://github.com/pixijs/pixijs) (`pixijs/pixijs`) | 2D WebGL canvas | Thousands of moving sprites or particles where DOM/SVG drops frames |
| [three.js](https://github.com/mrdoob/three.js) (`mrdoob/three.js`) | 3D WebGL | An actual 3D scene; never for a flat chart |

Rules that go with any of them:

- **Mode governs cost:** Read/Operate pages answer a hand or a data change; nothing loops on its own, and skip smooth-scroll hijacking (`lenis`) and ambient WebGL backdrops (`vanta`).
- **Respect `prefers-reduced-motion`:** disable ambient WebGL and scroll smoothing, and jump state transitions to the end state.
- **Pause off-screen and cap DPR:** pause WebGL/canvas loops when out of view (`IntersectionObserver`) and cap `devicePixelRatio` at 2.
- **Inspect copy-paste weight:** when taking a component from `react-bits`, check its transitive dependencies (`three`, `gsap`, `ogl`) and GPU cost under 4x CPU throttling before shipping.
- **Single-file pages (inlined HTML):** a library adds its whole size to every load. A 30-line rAF spring usually beats it.
