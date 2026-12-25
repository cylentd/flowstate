# Test pipeline, solo profile

The principle (agents author tests, execution stays deterministic) is in `SKILL.md`. Every result reaches `main` only through Owner's review at land time.

This file adapts a team pipeline (CI, PR review, tickets, audits) to one developer with small repos. The phases keep their numbers so the source spec still maps onto them.

## 1. Words, mapped to a solo repo

| Team term | Here |
|---|---|
| Human-approved PR | Owner's review of the branch diff at land time |
| CI | The repo's applicable cheap land lane; explicit qualification and milestone lanes are separate |
| Ticket | One line in the repo's STATUS or backlog file |
| Requirement ID | A short slug, e.g. `waiver-sort` |
| `AGENTS.md` sections | The repo's `## Testing` section (SKILL.md section 5) |

## 2. Roles

| Role | Who | Writes | Never |
|---|---|---|---|
| **author** | The main session | Test request, analysis, tests, product code | Grades its own tests for a gating decision |
| **test-validator** | Subagent, `~/.claude/agents/test-validator.md`, fresh context | `validation.json` | Sees the analysis or the conversation; edits any file |
| **triage** | The session (or a scheduled job) that meets a failure | One triage entry per failure | Edits a test while the class is `product_bug` or `environment` |

## 3. Solo profile

| Phase | Status | What runs here |
|---|---|---|
| 1. Context engineering | **now** | The `## Testing` section, 3 named exemplars, building blocks, protected paths |
| 2. Spec-first generation | **light** | Request and analysis for Story- or Epic-sized work only; AC id in the test name only |
| 3. Anti-reward-hacking | **now** | Watch-it-fail; cheap integrity gates at land; mutation floor 75% on a bounded milestone diff, once |
| 4. Independent validation | **now** (Story- or Epic-sized) | `test-validator` subagent; `fail` or any `blocker` stops implementation |
| 5. Triage and maintenance | **light** | Classify each failure by hand or session; quarantine with a reason and a backlog line |
| 6. Agent evals | **later** | Nothing built. One seeded validator check (section 8) stands in |
| 7. Traceability, compliance | **regulated only** | Nothing built. The AC id in the test name is the only trace |

**Story- or Epic-sized** means three or more acceptance criteria, or `risk_level: high`. Smaller work runs the TDD loop in SKILL.md section 2 plus the Phase 3 checks, and skips Phases 2 and 4.

**Light**, concretely:

- **Phase 2:** no metadata-coverage script and no refusal machinery. The author does not write test code before the request and analysis exist.
- **Phase 5:** no triage bot, no dashboard. A failure gets a five-line entry (section 7). Flake history exists only where a repo already keeps it.

## 4. Phases

### Phase 1. Context engineering (now)

- **Trigger:** first test work in a repo with no `## Testing` section, or "set up testing".
- **Steps:**
  1. Detect stack, test commands and the land script from the repo (U1, U2).
  2. Write the `## Testing` section from SKILL.md section 5.
  3. Name 3 exemplars, one line each on why. Cover each layer the repo has, plus one error-path test. Ask Owner if none is obviously approved (U4).
  4. List where fixtures, builders and helpers live. A new building block needs Owner's yes at land.
  5. List protected paths: goldens, approved tests.
  6. Run `honest_tests.py tests --write-backlog` to seed the `lint` backlog; fix none in the same commit.
- **Gate:** every command in the section runs; each exemplar passes.
- **Files:** the repo's AGENTS.md or CLAUDE.md. No `test-exemplars/` folder and no `legacy-tests.txt`: the section names the good tests, so the bad ones need no list.

### Phase 2. Spec-first generation (light)

- **Trigger:** Story- or Epic-sized work.
- **Steps:**
  1. Copy `templates/test-request.yaml`; fill it from the backlog line or Owner's message. Each AC gets `given`, `when`, `then`.
  2. Copy `templates/analysis.md`; fill it before any test code. Map every AC to a test, a layer and a case-design technique (`references/design.md`). The per-behaviour fields follow the `test-plan` skill; a plan that already exists goes into the analysis, not into a separate phase or second file.
  3. **Stop and ask** if the analysis lists any ambiguity or missing building block. Propose the block; never invent it silently.
  4. Put the AC id in each test name only (`test_ac2_rejects_empty_roster`), not in a marker or docstring.
  5. Add a property-based test where an AC states an invariant and the repo already has the library.
- **Gate:** every AC maps to at least one test or is marked not automatable with a reason.
- **Files:** `test-request.yaml` and `analysis.md` in the session scratchpad under `testing/<requirement_id>/`, unless the Testing section names a folder to keep them in.

### Phase 3. Anti-reward-hacking guardrails (cheap land, deep milestone)

- **Trigger:** every commit that touches tests or source.
- **Steps:**
  1. **Tests first, then freeze.** In a solo session the author writes both tests and code, so the separation is in time: tests are written and validated before the product code. After that, an edit to those tests is a finding to report, and Phase 4 runs again. Once landed, a test is frozen by hash (`freeze.py`). A changed test needs a `Test-Reapproved: <entry> <reason>` trailer. For an edit that only makes the test stricter (an added assert or case, an exact value for a range), the author writes `Test-Tightened: <entry> <what got stricter>` (Owner, 2026-10-30). See the [freeze rule](../SKILL.md) for disclosure and approval.
  2. **Protected paths** in the Testing section are read-only. Needing to change one means stop and ask.
  3. **Watch it fail** at the intended assertion before production changes. Save red/green receipts. For fault sensitivity, break behavior through a controlled product boundary, not the expected value or oracle.
  4. **Static checks:** `honest_tests.py --diff origin/main` before the commit.
  5. **Land gate:** once on final inputs, inside land.ps1 after affected cheap tests: test-first, backlog, lint, magic, freeze and diff-assertions. Worker briefs request focused evidence, not a second gate.
  6. **Milestone mutation:** after full regression, explicitly run land_gate.py --only mutate against the previous successful milestone (first run requires a chosen base). Floor 75%, target 90%; report sample and eligible counts, scope, seed and elapsed time. Do not repeat it at land.
  7. **Existing tests:** provide a scoped before/after behavioral diff, requirement/oracle source and fault or TDD evidence. Hash approval alone is not effectiveness.
  8. **Risk depth:** the validator checks it (`risk_depth_met`). Minimum depth per level: `references/design.md` section 2.
- **Gate:** `land_gate.py` exits 0. The bypasses are the `Test-Exempt`, `Test-Reapproved` and `Test-Tightened` trailers and a reasoned per-line opt-out; the backlog only shrinks. With `freeze.approvals: true`, `Test-Reapproved` and `Test-Tightened` are proven only by Owner's typed `reapprove <token>` in `~/.agent-land/approvals.jsonl`. The proof catches a mistaken or careless trailer, not an agent that deliberately writes to the log.
- **Files:** `.testing.json` (optional blocks per check), `.testing-backlog.json` (shrink-only), `tests/.frozen.json` (written at land).

### Phase 4. Independent validation (now, Story- or Epic-sized)

- **Trigger:** Story- or Epic-sized work, after the tests are written and fail for the right reason, before product code.
- **Steps:**
  1. Dispatch `test-validator` with exactly this bundle: the acceptance criteria (`test-request.yaml`), the test files, the repo's Testing section, the exemplars.
  2. Never pass `analysis.md`, this conversation, or a summary of either. A validator that shares the author's context shares its blind spots.
  3. Name every file passed in the dispatch prompt. That list is the proof the bundle excluded author context.
  4. The validator returns JSON matching `templates/validation.schema.json`; save it as `validation.json`.
- **Gate:** `verdict: fail` or any `blocker` stops implementation. Follow [orchestration budgets](../../../orchestration-budget.md): batch all corrections, run affected static/red checks, then request a fresh corrective review under the policy's progress and escalation rules. Routine corrections within approved work need no new approval; quota/transport failures never trigger an automatic retry. Keep the normal authorized bundle and enumerate changed tests/dependencies for the recheck. A `major` is fixed or named in the land summary with a reason. A `minor` is optional.
- **Files:** `testing/<requirement_id>/validation.json` beside the request.
- **Disagree with a blocker?** Say so to Owner with the evidence. Never re-dispatch with hints until it passes.
- **Later:** an adversarial edge-case agent.

### Phase 5. Triage and maintenance (light)

- **Trigger:** a red land run, a red scheduled run, or a test that fails with no code change.
- **Steps:**
  1. Collect: the failure output, framework artifacts (traces, screenshots), `git log` of product and test code since the last green run, and the test's history where the repo keeps one.
  2. Rerun the failing test alone 3 times on the same commit.
  3. Classify (table below) with a confidence percent and the evidence.
  4. Act only as the class allows.
- **Gate:** no test changes without a class; `test_bug` fixes pass Phase 3, and Phase 4 when the test belongs to Story- or Epic-sized work.
- **Files:** one entry per failure in the session report; a scheduled job writes it to its log.

| Class | Means | May | May not |
|---|---|---|---|
| `product_bug` | The code is wrong; the test is right | Add a backlog line with repro steps and evidence; fix the code on a branch | Touch the test |
| `test_bug` | The test is wrong: renamed selector or field, stale expected value from a changed requirement | Fix the test on a branch, through Phase 3 and 4 gates | Loosen the assertion; take the new expected value from the code |
| `flaky` | Passes and fails on the same commit and environment, cause in the test | Quarantine with the repo's marker plus a reason and a backlog line | Quarantine without a backlog line; retry in the gating run |
| `environment` | Network, disk, browser install, clock, a third-party host | Report to Owner | Change any code or test |

A race in product code that fails intermittently is a `product_bug`, not `flaky`. Quarantine over 14 days goes to Owner. The flaky rule itself is in `references/design.md`.

**Existing reporting to reuse:** worker-app writes per-test run history and profiling under the Git common directory. Its testlog.py summarizes timing and comparable outcomes. Adapt that data to the source test-reporting.md contract; do not duplicate its runner or treat every revision's red/green pair as a flake. Existing weekly and postland jobs require separate migration; this document does not change them.

**Isolation:** one session, one worktree. Tests own their data (temp dirs, seeded builders), so two sessions run the suite at once without collision.

### Phase 6. Agent evals (later)

Nothing built. It becomes worth building when the validator or this skill changes often enough that a regression would go unnoticed. Then: 10 to 20 golden requests with an approved suite and known-bad variants, scoring validator recall and false-reject rate. Model pinning (U5) waits for the same point.

A product with LLM features of its own tests them with evals in a separately labelled stage. That stage is the only place a model call may sit in a gating run.

### Phase 7. Traceability and compliance (regulated only)

Nothing built. The AC id in each test name (Phase 2) answers "which test covers this AC" with a grep. Traceability reports, provenance metadata, DORA metrics, archived formal runs and an assurance document start only if a repo becomes regulated or audited (U6).

## 5. Order for one feature

```
1. test request     test-request.yaml from the backlog line            author
2. analysis         analysis.md; any ambiguity -> stop and ask          author
3. write tests      failing, AC id in each name                         author
4. run              each fails for the right reason                     author
5. static checks    honest_tests.py --diff origin/main                  script
6. validate         bundle -> test-validator -> validation.json         test-validator
7. implement        least code; tests now frozen                        author
8. run              affected cheap tests; save a reusable receipt          script
9. land gate        land_gate.py, inside land.ps1 if present      script
10. review          Owner reads the diff and the land summary           Owner
11. land            land.ps1 or git land                                author
```

Validation runs before implementation on purpose. Tests judged and frozen before code exists cannot be shaped to fit the code.

The land summary names: the requirement_id, the validator verdict with issue counts, every edit to a pre-existing test, and any `major` left open.

## 6. Global rules

- **Detect before assuming.** Read the repo for stack, commands and land script; record them in the Testing section.
- **No model calls** in a deterministic test path, ever (Phase 6 product evals excepted).
- **Never invent a building block silently.** Propose it in the analysis; Owner approves at land.
- **One phase or task per branch,** with a summary of what it now meets.
- **A phase that doesn't apply** (no UI layer, no scheduled run) is named as skipped in the summary.

## 7. Triage entry

```
test:        tests/test_waivers.py::test_ac2_rejects_empty_roster
class:       test_bug (85%)
evidence:    fails since a1b2c3d renamed `roster_id` to `team_id`; passes after the rename
action:      fixed the field name on branch fix/waiver-field; honest_tests clean
history:     3/3 fails on rerun; red since 2026-10-04 nightly
```

## 8. Seeded self-tests

Each gate keeps one deliberately bad example that must keep failing. The source spec puts these under `ci-selftest/` in every repo; solo, they live once, with the gate.

| Gate | Seeded bad example | Lives |
|---|---|---|
| `honest_tests.py` | One file per code: `SLEEP`, `SKIP`, `FOCUS`, `NOASSERT`, `TAUTOLOGY`, `COND_ASSERT`, `BIG_EQUAL` | Beside the script in this skill, run as its own tests |
| `land_gate.py` | A branch with a source change and no test change, with and without `Test-Exempt` | Same |
| `test-validator` | A test that checks only a status code or page load for a functional AC; must come back `adequate: false` | Run by hand when the validator prompt or model changes |
| A repo's own rule | e.g. worker-app's `tests/test_honest_tests.py` for its browser rules | That repo's test suite |

A repo needs its own `ci-selftest/` only for a gate it adds itself.

## 9. Stop and ask

| When | Ask about |
|---|---|
| **U1** stack, frameworks, build tool not detectable | Which test command and layers to use |
| **U2** no land script and no full-suite command | What counts as the gating run |
| **U3** no backlog line or message states the requirement | The acceptance criteria and a slug |
| **U4** the Testing section names no exemplars and none is clearly approved | Which 3 tests to copy |
| **U5** model pinning | Only when Phase 6 starts |
| **U6** the domain is medical, financial or audited | Whether Phase 7 applies |

Also stop when: the oracle can't be written in one sentence; the analysis has an ambiguity or a missing building block; a protected path or frozen test needs an edit; the validator returns `fail` and the fix would change the requirement.
