# Domain reference shelves

Curated open-source libraries, tools, and canonical reference repos across ten engineering domains. Open one shelf when choosing a stack, library, or deep reference so agents pick proven building blocks instead of inventing from scratch.

Verified: 2026-12-03. Versions and bundle sizes are not pinned here; check the repo before adding a dependency.

| Domain | Shelf | Local rule / skill owner |
| --- | --- | --- |
| Architecture | [architecture.md](architecture.md) | `shared/architecture.md`, `build-right` |
| TDD | [tdd.md](tdd.md) | `claude/rules/tests.md`, `testing` |
| Test strategy & layering | [test-strategy.md](test-strategy.md) | `testing`, `~/.agents/skills/testing/framework/strategy.md` |
| UI / UX design | [ui-ux-design.md](ui-ux-design.md) | `impeccable`, `frontend-design`, `design-kit`, `unslop`, `shared/skills/lead/reference/domains/web-ui.md` |
| Game dev | [game-dev.md](game-dev.md); new game: [game-brief.md](game-brief.md) | `shared/skills/lead/reference/domains/game.md` |
| 3D and animation craft (rigging, weights, VRM, springs, motion, camera, look) | [3d/README.md](3d/README.md) | Project repos link here for the general rule |
| Statistical models | [statistical-models.md](statistical-models.md) | `shared/skills/lead/reference/domains/sim.md` |
| Security | [security.md](security.md) | `build-right/references/security.md`, `shared/skills/lead/reference/domains/poller.md` |
| DB / Cloud | [db-cloud.md](db-cloud.md) | `shared/skills/lead/reference/domains/poller.md` |
| Performance | [performance.md](performance.md) | `shared/skills/lead/reference/domains/game.md`, `shared/skills/lead/reference/domains/web-ui.md` (prefer native HTML/CSS first) |

## Cross-domain agent skill hubs

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [obra/superpowers](https://github.com/obra/superpowers) | Composable engineering skills (TDD, debugging, planning) | Reviewing or borrowing disciplined agent workflow patterns |
| [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | Spec, plan, build, and test skills | Comparing spec-first and quality-gate skill structure |
| [VoltAgent/awesome-agent-skills](https://github.com/VoltAgent/awesome-agent-skills) | Curated index of vendor and community agent skills | Surveying domain-specific skills before writing a new one |

## Rules that apply to every shelf

- Prefer native platform primitives and the standard library before adding a package.
- Check license and maintenance activity before adopting a repo in a commercial or long-lived project.
- Keep third-party libraries behind an `adapters/` seam when they cross a domain boundary (`build-right`).
