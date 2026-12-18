---
name: build-right
description: Design and set up a new app, module or repo so it can grow without a rewrite. Picks the pattern for its shape, applies the five principles with their failure modes and tie-breaks, sets four test layers under one command, security per boundary, and the day-one files. Also for retrofitting test layers or structure onto an existing repo; writing the tests themselves is the testing skill.
when_to_use: A new app, repo, module, poller or pipeline stage; a new host, retailer or adapter added to an existing poller; "how should I structure this"; "one file or a package?"; a repo with no test layers yet; the first commit of anything unattended or meant to outlive a month; a file passing ~500 lines or a repo passing ~1,000. Not for one-off scripts, code review, or UI styling.
argument-hint: [repo-path or app-type]
---

This skill turns the rules in `<FLOWSTATE_HOME>/shared/architecture.md` into decisions, in the order they come up. That file owns the rules, their failure modes and their enforcement snippets; this one cites it and does not repeat it. The long form of each section is in `references/`, mapped in section 9.

## 1. Scope gate

Three questions. Will it run unattended? Will it outlive a month? Will it pass ~1,000 lines?

All three no: it is a one-off script. Say so in one line, apply architecture.md's exemption, and stop. Any yes: continue. Retrofitting an existing repo starts at section 7.

## 2. The core that scales

Every shape gets the same four directories and one rule. This is what makes "hobby now, enterprise later" a matter of adding, not rewriting.

```
core/        pure domain: functions over plain data. No I/O, no clock, no env, no network.
adapters/    one module per external thing: each HTTP host, the file store, Discord, the browser.
app/         use cases: orchestration that calls core through adapters. CLI and scheduler entry points.
contracts/   the shapes that cross a boundary: JSON schema, dataclass, or shape check. Versioned.
```

Rule: dependencies point inward. `core` imports nothing of ours. `adapters` import `core` and `contracts`. `app` imports all three. Nothing imports `app` except tests and entry points.

What growth costs, per seam, is one additive step:

| Growth | Change | Rewrite avoided |
|---|---|---|
| Real database | New module behind the store adapter | Every caller that read files directly |
| Users and auth | Middleware at the `app` entry point | Auth checks scattered through logic |
| Scale the notifier | A queue behind the notifier adapter | Every call site that posted inline |
| Second team | The package boundary becomes a service boundary; `contracts/` is already the API | Untangling shared state |

These seams are the one exemption from YAGNI in section 4. Each is cheap on day one and a rewrite on day ninety.

## 3. Pick the shape

| Shape | Patterns that pay | Boundary they force | Growth path |
|---|---|---|---|
| Scheduled poller | Adapter per host, strategy per retailer, explicit state machine over a versioned state file, observer sink | Host I/O out of `core`; state transitions pure | More hosts are more adapters; alerting is another sink |
| Data pipeline | Stages as `pure(json) -> json`; repository is the data dir plus a shape check; orchestrator only sequences | Each stage testable on a fixture file | A stage becomes a job; the data dir becomes a table |
| API client | Adapter owns parsing, retry, ETag, backoff; callers see typed rows | Raw response never leaves the adapter | Swap host or add cache without touching callers |
| Page rendered from data | Pure `render(state)`; state has one home; assembler plus contract at injection | Copy, tokens, data in their own files | Static page becomes served page; render is unchanged |
| Notifier | Formatting separate from transport; dry-run mode | Message built and testable without sending | Transport swap; fan-out to a second channel |
| Node or browser tool | Same adapter plus strategy; Playwright as the outer test | Selectors and navigation in one adapter | Headless to service; page objects stay |

Hexagonal-by-the-book, CQRS, event sourcing and microservices start paying above about three teams or independent deploy cadences. Below that they cost more than they return. Refuse them by name when asked; the four directories above are the whole of the ports-and-adapters idea this scale needs. Long form and the per-shape file lists: `references/patterns.md`.

## 4. Principles with judgment

The five conflict. Apply each as a check with a known failure mode, then use the ladder.

| Principle | Check | Failure mode | Break it when |
|---|---|---|---|
| KISS | Fewest moving parts that pass the tests | Under-structure: the third file has nowhere to go | Section 2 seams are not "moving parts"; they are the floor |
| YAGNI | Build for today's callers only | The missing seam is a rewrite, the enterprise case | Section 2 seams and `contracts/` are exempt |
| DRY | A duplicated fact (a formula, a field name, a constant) is a bug | One abstraction over four different prop bags | A duplicated shape is usually fine; see rule of three |
| SRP | The five kinds of file, never mixed | 200 two-function files | A 520-line file that is one honest table |
| SOLID | D and I: dependency direction and small interfaces at the host boundary | Interface-per-class in a solo Python repo | L and O are mostly noise below one team |

Tie-break ladder, top wins:

1. Correct and observable beats elegant.
2. YAGNI beats DRY when removing the duplication needs new machinery: a package, a build step, a cross-repo publish. Across two repos, duplicate and add the test that fails on divergence.
3. DRY beats YAGNI when the duplicate is a fact. A "mirrors X" comment is the tell; ratchet it with a test that counts them.
4. Identical: extract. Merely similar: leave. Four row builders stay four; the copied headshot ternary comes out.
5. Prefer the choice a machine can check.

Long form with worked cases: `references/principles.md`.

## 5. Test layers and budget

These are the day-one folders, not a second level list. `testing/framework/strategy.md` section 2 owns the levels and the choice per behaviour: golden is an assertion technique, and integration, component and journey tests are added when a named boundary risk needs them. A `smoke` run on local resources is a journey; against a deployed dependency it is a live smoke.

| Layer | Lives in | Speed | Proves |
|---|---|---|---|
| unit | `tests/` over `core/` | ms, no I/O | The logic |
| contract | every boundary in `contracts/` | ms | A renamed field fails the build, not the page |
| regression (golden) | `tests/golden/` | under 1 s | Build hash, rendered DOM plus computed styles, CLI stdout unchanged |
| smoke | the real command, once | seconds | It runs end to end |

Determinism: pinned fixtures, seeded random, controlled clock, blocked network and explicit environment. Start new behavior with TDD. Target affected cheap feedback under 10 s and land test/check time around a minute; slow levels run at milestones or on named risk triggers, not automatically at land. Cadence and reporting: testing/references/strategy.md.

Copy, do not re-derive. The copy map (path, what you get, what to change) into a working instance is in `references/testing.md`.

## 6. Security per boundary

- Secrets never in the repo. Env or a credential store. `.gitignore` is not a control.
- Every external input validated in the adapter, not in the caller.
- Injected data escaped where it lands: `</` becomes `<\/` inside a `<script>`.
- `subprocess` with an argument list, never `shell=True`.
- Scheduled jobs run least-privilege and log what they wrote.
- Dependencies pinned.
- A key scraped from a site's JS bundle is not yours. The shared instructions say why.

Land gate runs `/security-review` on the branch diff. UI work also runs `/web-design-guidelines`. Per-item incidents and the checks: `references/security.md`.

## 7. Day one

Pick the app type: `python-pipeline`, `page-from-data`, or `node-tool`. Write the section 2 tree, then these seven files before the first feature:

1. `pytest.ini` (or the node equivalent) with the marker for the slow layer
2. `tests/conftest.py` with the network block and an opt-in frozen clock
3. One unit test over `core/`
4. One contract in `contracts/`
5. One golden skeleton in `tests/golden/`
6. `scripts/land.py` that runs the checks, rebuilds generated files, and lands
7. `AGENTS.md` that says build, test, land, with a one-line `CLAUDE.md` that imports it

Then the lifecycle documents, one per phase, so the next agent reads the design instead of re-deriving it: `VISION.md` (direction and scenarios), `ARCHITECTURE.md` (design and the interface table), `TODO.md`, `docs/TEST-PLAN.md`, `docs/MAINTENANCE.md`, and for a UI project `PRODUCT.md` and `DESIGN.md`. `python ~/.agents/skills/build-right/scripts/scaffold_docs.py <repo>` writes them with item 7; run it before `scaffold_testing.py`. Owner supplies the vision: draft it from his words and ask. What each holds and who reads it: `references/lifecycle.md`.

Plus `.gitattributes` with the merge driver if anything is generated. `node-tool` adds an eighth, `tests/e2e/smoke.spec.ts`, its Playwright smoke layer. Exact skeletons per app type: `references/scaffold.md`. Claude writes them adapted, except the test commands: `python ~/.agents/skills/testing/scripts/scaffold_testing.py --stack python|node` writes the lanes, the network block and the Testing section, then the first behavior starts with a failing test.

Existing repo: run `python scripts/audit.py <repo>` first and fix in the order it prints. The documents, test config, land script and repo setup an agent needs are the `agentic-foundation` skill's audit, not this one. `audit.py` is read-only and reports the worst files, long functions, missing `tests/`, tracked generated files, unpinned deps, colour literals, and obvious secret patterns.

## 8. Land gate

- pytest green in one command under 10 s
- Nothing over budget outside a named backlog dict
- Every boundary has a shape check
- Secrets out of the diff
- `/security-review` run on the branch diff
- Generated files not on the branch
- `AGENTS.md` says build, test, land
- `scaffold_docs.py <repo> --check` exits 0 (add `--ui` for an interface), and the branch updated the document its change belongs to
- Landed by the repo's documented command, such as `python scripts/land.py --yes`

## 9. References and non-goals

| Question | File |
|---|---|
| Which structure for this shape, and what does growth cost | `references/patterns.md` |
| Two principles conflict here | `references/principles.md` |
| Add tests, add a regression suite, what to copy | `references/testing.md` |
| What to check at this boundary | `references/security.md` |
| The exact day-one files for this app type | `references/scaffold.md` |
| Which documents a project carries, and who reads each | `references/lifecycle.md` |
| Proven libraries and reference repos by domain (architecture, security, DB/cloud, performance, game dev, statistical models) | `~/.agents/references/domains/index.md` |
| How bad is this existing repo | `scripts/audit.py` |

architecture.md owns the rules and their failures. This skill decides; it does not restate.

Non-goals: code review (`/code-review`, `/simplify`); vulnerability scanning (`/security-review`); UI design (`frontend-design`, `/web-design-guidelines`); ADR templates; DDD layering; a microservice tree; coverage percentages; one-off scripts.
