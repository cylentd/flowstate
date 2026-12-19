# UI / UX design library shelf

Verified: 2026-12-03. Rules and design systems live in `impeccable`, `frontend-design`, `design-kit`, and `unslop`. Check native HTML/CSS first before adding any library below.

## Motion, scroll, and visual effects

Full rules and guardrails: `shared/skills/frontend-design/references/motion-libraries.md`.

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [motiondivision/motion](https://github.com/motiondivision/motion) | Springs, gestures, layout animation, SVG attributes | JS needs physics springs, shared-layout transitions, or drag with inertia |
| [greensock/gsap](https://github.com/greensock/GSAP) | Timeline sequencing, `ScrollTrigger`, `Flip`, SVG morphing | Several animations must run as one choreographed timeline or scroll scene |
| [darkroomengineering/lenis](https://github.com/darkroomengineering/lenis) | Smooth inertial scrolling (pairs with GSAP `ScrollTrigger`) | Persuade or editorial sites where scroll pacing is part of the direction |
| [tengbao/vanta](https://github.com/tengbao/vanta) | Drop-in Three.js / p5.js WebGL ambient backgrounds | A Persuade hero needs a live atmospheric backdrop without custom shaders |
| [ownerhdev/react-bits](https://github.com/ownerhdev/react-bits) | Copy-paste animated React UI components and shaders | A React site needs a specific text, card, or background effect without a heavy UI kit |
| [juliangarnier/anime](https://github.com/juliangarnier/anime) | Lightweight timeline and stagger engine | GSAP-style staggers in a small bundle |
| [pixijs/pixijs](https://github.com/pixijs/pixijs) | 2D WebGL canvas | Thousands of moving sprites or particles where DOM/SVG drops frames |
| [mrdoob/three.js](https://github.com/mrdoob/three.js) | 3D WebGL scenes | Real 3D geometry and lighting; never for flat charts |
| [MengTo/Skills](https://github.com/MengTo/Skills) `web-design/` | ~117 MIT effect and page-style skills; most are one-off "page in style X" recipes | Painterly ambience and transitions (`falling-leaves`, `paper-cinder-transition`), state-glow rules (`beam-glow-states`), raised and pressed tokens (`skeuomorphic-ui`), or a portfolio-site checklist (`build-awwwards-quality-sites`). Verified 2026-12-19. Nothing covers game UI, safe areas or touch targets. Several skills tell the agent to `npm install`; read before following |

## Primitives, styling, icons, and charts

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [mui/base-ui](https://github.com/mui/base-ui) | Unstyled accessible React primitives | Building a custom design system with focus, keyboard, and ARIA behavior solved |
| [radix-ui/primitives](https://github.com/radix-ui/primitives) | Unstyled accessible React primitives | Standard dialog, popover, menu, and tabs primitives in React |
| [shadcn-ui/ui](https://github.com/shadcn-ui/ui) | Copy-paste component code over Radix / Base UI + Tailwind | You want owned component source in the repo rather than an opaque library |
| [tailwindlabs/tailwindcss](https://github.com/tailwindlabs/tailwindcss) | Utility CSS framework | Rapid token-backed styling in component apps |
| [lucide-icons/lucide](https://github.com/lucide-icons/lucide) | Crisp open-source SVG icon set | Clean UI icons; never use emoji as UI icons |
| [observablehq/plot](https://github.com/observablehq/plot) | Concise exploratory and editorial data visualization | Fast, legible charts without D3 boilerplate |
| [apache/echarts](https://github.com/apache/echarts) | Canvas/SVG interactive charts for dense dashboards | Large series, zoomable time-series, or financial charts |

## Rules

- Mode decides what motion can cost: Lenis, Vanta, and showpiece React Bits effects belong in **Persuade** pages, not **Read / Operate** tools.
- Respect `prefers-reduced-motion`: disable ambient WebGL/scroll hijacking and jump transitions to the end state.
- Pause off-screen canvases (`IntersectionObserver`) and cap `devicePixelRatio` at 2.
- Inspect the per-component dependency cost of copy-paste libraries (`react-bits`, `shadcn-ui`) before dropping them into a page.
