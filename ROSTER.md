# Flowstate Roster, Departments & Domain Packs

Owner sets portfolio direction and decides hard gates. Project Orchestrators coordinate work across scopes. Each Lead owns delivery within a scope. Builders commit their work for independent review.

## Command Layer

| Role | Responsibility |
|---|---|
| **Executive Assistant** | Coordinates the portfolio, decides within Owner's delegated priorities and relays hard gates. Projects keep working within their authority when the EA is offline. |
| **Project Orchestrator** | Coordinates one project's goals, resolves operational blockers and reports material events to the EA, or to Owner in a standalone project. |
| **Scope Leads** | Define acceptance criteria, dispatch workers and coordinate review, QA and landing for their scope. |

### Optional Lead Display Names (`flowstate.json`)

Any scope in `flowstate.json` can declare an optional `persona.name` so greeting briefs are easier to scan while staying lean on context:

```json
{
  "scopes": {
    "billing": {
      "title": "Billing and subscriptions",
      "paths": ["src/billing/**"],
      "persona": {
        "name": "Mira"
      }
    }
  }
}
```

With this configuration, `flowstate greet` prefixes billing items with `billing (Mira):`. A missing or blank name leaves the prefix as `billing:`.

---

## Specialist Agents

These profiles live in `claude/agents/` in the source tree. Builders and designers work in separate worktrees and commit their changes. The Lead coordinates landing.

| Agent | File | Role |
|---|---|---|
| **Builder** | `claude/agents/builder.md` | Implements scoped code changes with TDD and a structured self-check. Never self-certifies. |
| **Reviewer** | `claude/agents/reviewer.md` | Rechecks the acceptance criteria and reports fixes in priority order. |
| **Designer** | `claude/agents/designer.md` | Implements UI, layout, CSS, and visual polish against the project's design standards. |
| **Art Director** | `claude/agents/art-director.md` | Writes visual specs, reviews keyframes and directs revisions. |
| **Visual Reviewer** | `claude/agents/taste-reviewer.md` | Judges captures against the taste rubric before a visual decision goes to the Owner. |
| **Test Validator** | `claude/agents/test-validator.md` | Checks newly written tests against acceptance criteria before product code is written. |
| **Planner** | `claude/agents/planner.md` | Breaks a large or unclear request into units with files and checkable outcomes. |
| **Researcher** | `claude/agents/researcher.md` | Read-only codebase and architecture exploration returning bounded summaries. |
| **Backlog Triager** | `claude/agents/scrum-master.md` | Ranks suggestions and maintains board hygiene (`TODO.md` only). |
| **QA Tester** | `claude/agents/qa-tester.md` | Available by opt-in. Independent runtime and browser QA exercising real user flows, desktop/mobile captures, and error checks. Never edits product code. |
| **Release Engineer** | `claude/agents/release-engineer.md` | Available by opt-in. Reports readiness and diagnoses CI failures. The Lead owns landing. |

---

## Departments (Workflows)

Departments group related work. The repository controls which checks run and which ones block a merge.

| Department | Roles and tools | Status |
|---|---|---|
| **V&V & Release** (Verification, Validation & Release) | `test-validator`, `reviewer`, `qa-tester`, `taste-reviewer` for visual work, `release-engineer` | Available by opt-in. Default Lead dispatch does not include `qa-tester` or `release-engineer`. See [landing rules](shared/landing.md). |
| **Design & UX Studio** | `art-director`, `designer`, `taste-reviewer` | Active. Covers visual direction, implementation and capture review. |
| **DevOps & Factory Ops** | `scripts/worktree_sweep.py`, `scripts/ops_watchdog.py` | Worktree cleanup is active. `ops_watchdog.py` is available by opt-in for maintenance and host pressure reports. `install.py` does not schedule it. |
| **Bug Hunters & Triage** *(Planned / Repo-Supplied)* | Project-specific playtesters, defect intake and duplicate detection | Repositories supply their own tools for this workflow. |

---

## Domain Packs & Reference Shelves

List pack names in `flowstate.json`, for example `"domains": ["saas-api", "cli-sdk"]`. The [Lead's proof guide](shared/skills/lead/reference/proof.md) directs the Lead to read each selected pack before writing acceptance criteria.

| Active Domain Pack | Applies to |
|---|---|
| [`game`](shared/skills/lead/reference/domains/game.md) | Games |
| [`web-ui`](shared/skills/lead/reference/domains/web-ui.md) | Pages, dashboards and app screens |
| [`sim`](shared/skills/lead/reference/domains/sim.md) | Simulations, backtests and projections |
| [`poller`](shared/skills/lead/reference/domains/poller.md) | Scheduled jobs, scrapers and watchers |
| [`saas-api`](shared/skills/lead/reference/domains/saas-api.md) | REST and GraphQL services, access controls and migrations |
| [`cli-sdk`](shared/skills/lead/reference/domains/cli-sdk.md) | Command-line tools, libraries and package compatibility |

The [reference shelves](packages/agent-framework/references/domains/index.md) collect libraries and examples by topic. Leads can include relevant shelf paths in worker briefs. The [model routing guide](shared/model-routing.md) covers model selection and escalation.
