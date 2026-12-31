---
name: testing
description: Write code test-first and write tests that are accurate, fast and reusable. Runs the TDD loop, picks the layer and depth per behaviour, bans the patterns that let a test pass while proving nothing, and runs the agentic test pipeline (test request, analysis, generate, static checks, fresh-context validation, triage) for feature-sized work. Also sets up a repo's Testing section.
when_to_use: Any code change in a repo with tests (TDD is the default); "add tests", "write a test for", "test this", "why is this test flaky", "this test fails", "write this repo's Testing section", "add a regression suite"; a feature with acceptance criteria; a failing CI or nightly run to triage. Not for scaffolding a new repo's test layers from nothing (build-right), and not for reviewing someone else's diff (code-review).
argument-hint: [feature, file, or "setup"]
---

Agents author tests; execution stays deterministic. No model call ever decides whether a gating run passes. This file is the loop and the interfaces. The standards are in `references/design.md`, the phased pipeline in `references/pipeline.md`, scaffolding a repo's layers in the `build-right` skill (`~/.claude/skills/build-right/references/testing.md`). Cite them; don't repeat them.

## 1. Before the first test

Read the repo's `## Testing` section (AGENTS.md or CLAUDE.md). It names commands, levels, exemplars and building blocks. Read `references/strategy.md` for the TDD-first cadence, reporting contract and protected-expectation review. No Testing section: run section 5 first.

## 2. The TDD loop, per behaviour

1. **State the oracle.** Name the input and observable outcome. For a Story AC, Given is the setup, including environment; When is the action; Then is the assertion. Can't name an observable outcome: ask.
2. **Pick the level and depth, per behaviour.** The cheapest level that can observe the oracle; a component or journey test names the boundary risk a cheaper one cannot see. Fakes and fidelity checks, the one selection marker and data ownership: `framework/strategy.md` section 2. Depth by risk and budgets: `references/design.md` sections 2 and 4. An existing test plan (`test-plan` skill) supplies steps 1 and 2; UI objects follow `framework/POM.md`.
3. **Write the failing test.** Carry the AC ID in the test name when it proves an AC. Where identifiers forbid punctuation, use underscores (`AC-749.1` → `test_AC_749_1_retry_preserves_cart`). Read one exemplar first to load the test checklist. Copy its shape; reuse a building block before writing a new one.
4. **Run it and watch it fail for the right reason.** A test that passes before the code exists proves nothing. A failure on an import error is not the right reason.
5. **Write the least code that passes.** Run the single test, then the repo's while-working command.
6. **Self-review** against the checklist in `~/.claude/rules/tests.md` (it loads by itself when a test file is read). If the install left the house rules out, read `claude/rules/tests.md` in the Flowstate checkout.

A change with no testable behaviour (copy, tokens, docs, a pure rename) gets no new test. Say so in the commit with a `Test-Exempt: <reason>` trailer, which the land gate in section 4 honours.

## 3. Never

- Take an expected value from the code under test. It comes from the requirement or is worked out by hand.
- Fixed sleeps, unseeded randomness, the real clock, the network, or ambient env in any layer but smoke.
- Edit a golden or snapshot file to match new output without reading the diff as the review.
- Pass a large object (a scene or DOM node) to Node's `assert.equal` or `deepEqual`. A failure builds a diff that can exhaust memory. Use `assert.ok(!node)` or compare one field.

`scripts/honest_tests.py` catches the mechanical half of this (section 4). The rest is the validator's job.

## 4. The land gate and the scripts

For landing scope, early preflight, the five-minute checkpoint and experimental acceptance, follow `<FLOWSTATE_HOME>/shared/landing.md`. Wrap the existing repository land command with `scripts/bounded_land.py run`; this does not replace any required final gate.

A repo's land script runs `scripts/land_gate.py [--repo PATH] [--base origin/main] [--full] [--only a,b] [--skip a,b]` once after the affected cheap tests pass. The default runs globs, test-first, size, tdd, backlog, lint, magic, swallow, rule-lint, shape, freeze, diff-assertions, floor, evidence, conformance and verdict, not mutation. At a milestone run `milestone.py run`, which runs the required lanes and one bounded mutation sample. A land on identical inputs reuses that mutation. Never run a worker mutation sweep and then repeat it at land. Exit 0 means every selected check passed, not that omitted milestone lanes ran. Every script reads its block of `.testing.json`.

Every gate run appends one JSON line to `~/.agent-land/gate-log.jsonl` (`$AGENT_LAND_HOME` overrides the dir); `python $HOME/.agents/skills/testing/scripts/gate_report.py [--days 30]` summarises failures per check and per repo.

| Check | Script | Fails when | The way out |
|---|---|---|---|
| `globs` | `land_gate.py` | A `source` or `tests` glob set in `.testing.json` matches only files the ignore list claims first, so it never applies (the defaults ignore `**/*.html`, `**/*.css`, `**/*.json`) | Give `.testing.json` its own `ignore` list without the hiding pattern |
| `test-first` | `land_gate.py` | Source changed and no test did | A commit trailer `Test-Exempt: <reason>` |
| `size` | `land_gate.py` | Handwritten added lines exceed the hard cap of 2,500 (binary, generated, minified, and lockfiles excluded). Logs a soft warning and still passes at 1,200–2,500 lines (`size.warn` / `size.max` / `size.ignore` optional in `.testing.json`) | Split into smaller focused commits |
| `tdd` | `tdd_receipt.py` | Inside `.testing.json` `tdd.scope`: a changed test file has no valid runner-made red and green for its current contents. Outside a scope it reports gaps and passes | `tdd_receipt.py red <test>`, then `green <test>`. `Test-Exempt:`, `Test-External: <reason>`, or `TDD-Compile-Reviewed: <test file> <reason>` for a reviewed compile-red |
| `backlog` | `backlog.py` | `.testing-backlog.json` gained an entry the base lacked | None: the backlog only shrinks |
| `lint` | `honest_tests.py` | A test-file finding not in the backlog, or an active backlog entry that no longer fires. `lint.authoring: true` enables the `lint-4.11` backlog once set on both the base and branch: literal URLs, bodies over 30 lines, commented-out code (not prose), and raw CSS or XPath in Playwright and Selenium tests | Fix the test, or `# honest: allow CODE <reason>` on the line |
| `shape` | `land_gate.py --only shape` | A Python test function the branch adds or changes is over 15 lines, 6 asserts or 3 patches, or a helper is used once | Split it, inject the boundary or inline the helper, or end the `def` line with `# shape: allow <reason>` |
| `magic` | `magic_numbers.py [--repo] [--base] [--json]` | An added source line holds a numeric literal other than 0, 1, -1, 2 or a rounding digit (`round(x, 3)`, `.toFixed(3)`), outside a constants file, an `UPPER_CASE = n` line or an `allow` entry. Dependency files marked `linguist-vendored` or `linguist-vendored=true` in committed Git attributes are excluded from this check only; local and uncommitted markings do not count. Findings only warn before `fail_after` (default 2026-10-15) | Name it in a constants file with a comment saying where it came from, or end the line with `# magic-ok: <reason>` (`//` in JS) |
| `swallow` | `swallow_check.py` | A Python source `except` handler the branch adds has a body of only `pass` or `...` (silent fallback, the recurring design_deviation FAIL). Warns and passes before 2027-01-10 | Log it, re-raise, or end the handler with `# swallow-ok: <reason>` |
| `rule-lint` | `rule_lint.py [--base origin/main]` | A committed additive rule is invalid, matches an added line, or cannot finish scanning within the line-length or time limit | Fix the named rule or added line |
| `freeze` | `freeze.py` | A test, fixture, helper, constant or frozen file in the base's `tests/.frozen.json` changed or was deleted | A trailer `Test-Reapproved: <entry> <reason>`. With approvals off, the author writes the disclosure and the independent landing reviewer checks the behavioral change and any coverage lost. Use `Test-Tightened: <entry> <what got stricter>`, which the agent writes itself when the edit only adds asserts or cases or narrows a value (never for a deletion, skip or loosened value). A constant listed in `freeze.shrink` may shrink without one. With `{"freeze": {"approvals": true}}` (read from the base) a `Test-Reapproved` or `Test-Tightened` also needs Owner's typed `reapprove <token>` (the gate prints it; the `approval-log` hook logs it; the token covers the origin URL and each entry's old and new hash), and `freeze.shrink` comes from the fork point's config. The proof catches a mistaken or careless trailer, not an agent that deliberately writes to the log. Until 2026-11-30 a revamp branch uses `Test-Revamp: <scenario or reason>` (`revamp.py`), never feature work. **Expired on 2026-11-30. This exception no longer applies.** |
| `diff-assertions` | `diff_assertions.py [--repo] [--base]` | A changed test file has a test with fewer assertions than at the merge base (`REMOVED_ASSERT`; a deleted test counts as 0), or gained a skip, xfail or todo marker (`NEW_SKIP`) | A removal: a commit trailer `Assertion-Removed: <reason>`. A new skip has no way out, except a revamp branch's `Test-Revamp:` trailer until 2026-11-30. **Expired on 2026-11-30. This exception no longer applies.** |
| `floor` | `milestone.py` | The branch's committed `mutate.floor` (or the default 75 when it drops the block) is below the base's | Keep the base's floor; only `git land` raises it from a passing milestone |
| `evidence` | `evidence_check.py` | The diff touches `evidence.paths` and a configured capture, ui-gate receipt or GATE.md row is missing, stale or failing, or an added line holds a debug pattern. No `evidence` block passes. Also run before a review: `land_gate.py --only evidence` | Add the evidence, or a commit trailer `Evidence-Exempt: <reason>` |
| `conformance` | `doctor.py` | `flowstate.json` or `land-lanes.json` changed and fast test-strategy conformance reports failing findings (`cheap == full`, shadow-only selector, missing scope lane or UI evidence exemption, serial read-only checks, missing worktree dep reuse or fallback warning) | Apply the reported remediation, or add `Conformance-Exempt: <reason>` |
| `verdict` | `verdict.py check [--repo] [--base]` | A required PASS is missing or stale. `verdict.required: true` in `.testing.json` requires a PASS for source changes. An `Auto-Land:` trailer on a branch commit or `verdict.bind_base: true` in the base ref's `.testing.json` requires a PASS for any diff, valid only on its recorded merge base. | The `reviewer` agent records one: `verdict.py record --verdict pass\|fail --by reviewer\|owner --note "<text>" [--category <key>]`. `--category <key>` is required on FAIL. `--by owner` records Owner's own yes |
| `mutate` (milestone only) | `mutate.py` | A bounded sample scores below the floor, has a red baseline, or is incomplete. `mutate.c6: true` adds source files selected by changed tests, scores explicitly selected pytest nodes, and retries each timed-out selection once. The options below control baseline skipping, coverage selection and timeout scaling | Write the missing test or justify an equivalent mutant; never lower the floor to clear the run |

With C6 enabled, every mutation run fails below the configured floor. Only `git land` raises it, using a passing milestone mutation receipt with the same input fingerprint and sufficient scope. Without a match it reports `floor unchanged: no matching milestone score`.

Shrink-only backlog: a new check lands with the repo's current violations in `.testing-backlog.json` (`{"<check>": [entries]}`, no line numbers in an entry), so it blocks new ones from day one. Seed it once: `honest_tests.py tests --write-backlog`, `pytest -p pytest_limits --limits-write-backlog`.

A PASS matches the origin URL and the normalized `-U3` diff. On the reviewed merge base, HEAD must also have the reviewed tree. A clean rebase that preserves those bytes can reuse an unbound PASS. For a base-bound PASS, a new merge base requires another review even when those bytes are unchanged. If set, `verdict.bind_base` must be a JSON boolean.

`tests/.frozen.json` is written by `freeze.py --update` at land time only, after the gate passed, and folded into the landed commit. A branch never carries it, so a test new on the branch stays free to change until it lands.

| Script | Use |
|---|---|
| `lanes.py [--trigger T] [--target TESTS] LANE` | Runs one `.testing.json` lane through the repo's native runner and stores a receipt. Exit 0 passed or cached, 1 failed, 2 incomplete: a missing tool, a timeout, no native report or an empty selection. It is a wrapper, not a test runner |
| `tdd_receipt.py red\|green\|compile-red TARGET` | Records the phase through the `focused` lane. Refuses a red that fails on setup or import, and a green that does not pass |
| `milestone.py run [--base REF]`, `status` | Required lanes, then one mutation sample under a hard cap on the whole process family. Writes `refs/milestones/*` only when every step completed. The first needs `--base` |
| `quality_report.py show\|import-junit\|import-history\|prune` | Reads receipts and starts no test. Keeps cached, skipped, quarantined and unmeasured evidence apart, and ends with a repair backlog |
| `scaffold_testing.py --stack python\|node` | Writes a new project's fast test-strategy defaults (static-impact `cheap` distinct from `full`, parallel read-only checks, lockfile-matched worktree dep reuse, full-suite fallback warning, fixtures, Testing section). Keeps files that exist |
| `doctor.py [--repo PATH] [--json] [--strict]` | Audits new and existing repos for fast test-strategy conformance (`cheap!=full`, active static selection, scope land lanes and scoped UI evidence exemptions, parallel read-only checks, lockfile-matched worktree dep reuse, fallback warnings) and prints actionable remediations |
| `policy_check.py` | Is the strategy installed where a fresh session finds it. `python install.py --check` runs it |
| `honest_tests.py <path>... [--diff BASE] [--write-backlog]` | Before every commit that touches tests. Prints `path:line: CODE message`; `clean: N test files` when clean; exit 2 when a full scan finds no test files. Codes: `SLEEP` fixed sleep; `SKIP` skip with no reason; `FOCUS` `.only`/`fit`; `NOASSERT` no assertion; `TAUTOLOGY` `assert True`; `COND_ASSERT` an assert inside `if`/`for`/`while`/`try` (Python only; parametrize instead); `SYNTAX` does not parse (no opt-out); `BIG_EQUAL` a Node equality assert on a three.js or DOM lookup (JS only; backlog key `lint-big-equal`); `LITERAL_URL` literal URL; `OVER_BUDGET` test body over 30 lines (last two require 4.11 opt-in) |
| `mutate.py [--files F...] [--gate] [--json]` (`--floor`, `--target`, `--max-mutants`, `--max-total`, `--budget` override the config) | Mutates the changed source lines (`--files`: every line), runs the tests that cover each file, reports the share killed and every survivor as `path:line: OP old -> new`. Below `target` it says so; with `--gate` below `floor` exits 1. A file whose tests fail unmutated (`baseline red`) exits 2. One run per checkout (a lock in the git dir) |
| `pytest -p pytest_limits` (scripts dir on `PYTHONPATH`) | Reports measured test cost by level. Use enforcement in explicit performance/qualification probes, not automatic ten-repeat land runs. Keep collection/setup/execution separate and report machine load; do not treat an over-budget mutant as an assertion kill. Existing CLI flags remain supported. |
| `flake.py [--runs 5] [--seed-base N] [--json] [-- <pytest args>]` | Scoped diagnostic for suspected instability or changed isolation, never a default land step. Reports shuffled seeds and every attempt; a later pass does not clear the first failure. No new recurring job without approval. |

`.testing.json` blocks, every key optional: `lanes` and `milestone` (the headers of `lanes.py` and `milestone.py` show the shape); `strategy` (`selection` active static discovery and `fallback_warning`, `checks.execution: "parallel"`, `worktree_deps` lockfile-matched junction/symlink reuse, `ui_evidence.scoped_exemptions`); `tdd` `{"scope": [source globs where the check enforces]}`; `source`, `tests`, `ignore` (glob lists for test-first; defaults cover Python, JS/TS and Java; a `!glob` entry excludes: a path is in the list when any positive glob matches and no `!` glob does, in any order, unlike gitignore; `mutate.include` reads `!` the same way); `lint` `{"paths": [...]}` (default: the `tests` globs); `magic` `{"allow": [numbers], "constants": [globs, replacing `**/constants*`, `**/config*`, `**/settings*`, `**/tokens*`], "fail_after": "YYYY-MM-DD"}`; `freeze` `{"paths", "files": [whole-file hashes, e.g. a golden], "constants", "shrink"}`; `limits` `{"ms": {"unit": 50, "component": 200, "integration": 1000, "e2e": 15000}, "layers": {"<repo layer>": "<one of those>"}, "suites": {"<name>": {"layers": ["unit", "integration"], "wall_s": 10}}, "factor": 1.0}` (`suite_s` is gone and refused; a test's layer is its `layer` user property, else a marker named in `layers`, else unit; `factor` absorbs parallel-load noise); `flake` `{"runs": 5, "args": [...], "timeout_s": 900}`; `mutate`, below.

The `evidence` block (UI repos). `paths` is required; each of the four parts is optional and may narrow with its own `paths`. `{branch}` is the checked-out branch.

```json
{"evidence": {"paths": ["src/ui/**"],
  "captures": {"viewports": ["390x844", "1500x920"]},
  "ui_gate": {"file": "docs/testing/ui/{branch}/ui-gate.txt", "failing": ["^FAIL "]},
  "debug": {"patterns": ["[?&]perf\\b"]},
  "gate_md": {"file": "docs/testing/ui/{branch}/GATE.md", "rows": ["L1", "L2"]}}}
```

- `captures`: each viewport string must appear in the name of an image under `docs/testing/ui/<branch>/` in the working tree, modified after the author time of the newest branch commit touching those paths.
- `ui_gate`: the receipt must exist and no line may match a `failing` regex.
- `debug`: no added line may match a `patterns` regex.
- `gate_md`: valid UTF-8, with each required id in the first cell of a table row. A row with `Fail` in its `Result` column does not count. **Self-graded `GATE.md` L7 passes are banned** — Stage 4 visual/taste passes require an independent Opus `taste-reviewer` PASS inspecting actual PNGs (`taste-record` receipt).

After a rebase, retake captures if a base commit touched a watched UI path and has a committer date later than the author date of the last branch commit updating the captures or receipt. Captures or a receipt not yet committed count by file modification time. `GATE.md` never sets this date.

The `mutate` block:

| Key | Default | Meaning |
|---|---|---|
| `include` | the `source` globs, `.py`/`.js`/`.mjs`/`.cjs`/`.ts` only | Files that may be mutated |
| `test_command` | `{"py": "python -m pytest -x -q -p no:randomly {tests}", "js": "node --test {tests}"}` | Per language of the selected tests, merged over the defaults; `{tests}` is the selected test files, empty for the whole suite; a leading `python` runs as the current interpreter. On Windows, a `node [--import X]... --test {tests}` command too long for CreateProcess sends the same file list to `node:test` over stdin (`mutate_node.py`); no other command shape is rewritten, and a glob in such a list, or a runner that does not finish the tests, stops the mutation run instead of counting as a kill |
| `tests_for` | test files in any language named after the module (`test_<stem>.py`, `<stem>_test.py`, `<stem>.test.*`, `<stem>.spec.*`) or whose text names its stem | Optional map `{"<source glob>": ["<test file>", ...]}` that wins over the search. Only files named like tests count (a harness script never does). A file nothing names runs its language's whole suite |
| `no_baseline` | `false` | With C6, skip the separate baseline when test selection is known. Unknown selections still run a baseline. An opted-in coverage pass still runs when line coverage is needed. |
| `coverage_context` | `false` | With pytest-cov, use `--cov-context=test` on the original source to find tests that touch each mutated line. Run and score only those tests. If the coverage source is unavailable, report it and use the original selection. |
| `scaled_timeout` | `false` | Give each mutant selection `max(1 second, min(3 × baseline duration, timeout_s))`, including on retry. If C6 skipped the baseline, report that timing is unavailable and keep `timeout_s`. |
| `select_command` | none | Optional command with a `{path}` argument, run from the repo root once per source file, that prints its test files one per line. For a repo that already computes what a change can break, so the pick is not a hand-kept map. Used when no `tests_for` glob matches; its output is final (nothing printed = untested), and a nonzero exit is exit 2 |
| `c6` | false | Enables changed-test expansion, individual pytest test scores when selectors name tests, and timeout retries for any selection (including multiple files or the whole suite). |
| `floor`, `target` | 75, 90 | Percent killed: below `floor` the gate fails; below `target` it says so. `threshold` is the old name of `floor` |
| `max_mutants`, `max_total` | 30 per file, 60 in all | The run is count-bounded: each file keeps at most `max_mutants`, then at most `max_total` are sampled across the files, one per file in turn, seeded by the HEAD sha (a commit scores the same mutants every run; `--max-total` overrides; `max_total` must be a positive integer). The report says `sample: 60 of 214 mutants, seed <sha7>` |
| `timeout_s`, `budget_s` | 120, 600 | `timeout_s` limits each invocation, including a C6 retry. A baseline that hangs is `baseline red`. `budget_s` is a hang guard, not the bound: a run that outlasts it fails the gate with a partial score. An unknown key, a percent over 100, or `floor` above `target` exits 2 |

**Equivalent mutants.** A change that cannot alter behaviour survives forever. Mark its line with a comment `# nomutate: <reason>` (or `// nomutate: <reason>`; the same text inside a string does not count); the reason is required, like an honest_tests opt-out, so the exemption stays visible; one without a reason is reported as `path:line: NOMUTATE ...`, the line is mutated anyway, and `--gate` fails on it. Never lower `floor` to absorb a survivor: read it, then write the missing test or mark it equivalent.

## 5. Set up a repo (pipeline Phase 1)

Add this section to the repo's AGENTS.md (or CLAUDE.md if it has one), filled from the repo, under ~25 lines:

```markdown
## Testing

TDD is the default; standards live in the `testing` skill.

| Do | Run |
|---|---|
| One test | ... |
| One file | ... |
| While working | ... |
| Full suite / milestone | ... (explicit milestone, not every edit or push) |
| Before land (land owner, once) | `python $HOME/.agents/skills/testing/scripts/land_gate.py` |
| Milestone | `python $HOME/.agents/skills/testing/scripts/milestone.py run` (the first needs `--base <ref>`) |
| Test report | `python $HOME/.agents/skills/testing/scripts/quality_report.py show` (reads receipts, runs no test) |

- **Layers:** which exist here, and the marker or folder for each.
- **Exemplars:** 3 test files to copy the shape of, one line on why each.
- **Building blocks:** where fixtures, builders and helpers live.
- **Protected:** paths an implementing agent must not edit (goldens, approved tests).
```

Run `scaffold_testing.py --stack python|node` for fast test-strategy defaults (static-impact `cheap` distinct from `full`, parallel read-only checks, lockfile-matched worktree dep reuse, and full-suite fallback warnings), then run `doctor.py --repo .` to verify conformance. Add a `.testing.json` with a `mutate` block when the defaults do not fit the repo, then run `mutate.py --files <one source file>` once to prove the test command and selection work. Run `honest_tests.py tests --write-backlog` to seed the `lint` backlog. In the land script, after the tests: call `land_gate.py` once, then `freeze.py --update`, and fold `tests/.frozen.json` into the landed commit. Without that fold nothing is ever frozen and the `freeze` check passes on nothing. Fix nothing in the same commit: findings in existing tests are a backlog for Owner to rank, not a licence to rewrite them.

## 6. Story- or Epic-sized work

Three or more acceptance criteria, or risk marked high: run the pipeline in `references/pipeline.md` (solo profile). Its one non-negotiable step here: after the tests are written, dispatch the `test-validator` subagent with only the acceptance criteria, the test files, the repo's Testing section and the exemplars. Never pass it your analysis or this conversation; a validator that shares the author's context shares its blind spots. A `fail` verdict or any `blocker` issue stops implementation.

Story- or Epic-sized work changes the order: run steps 1-4 for every AC, validate, then run step 5 per AC with the tests frozen. Smaller work runs the loop one behaviour at a time.

## 7. Reference map

| File | Holds |
|---|---|
| `references/strategy.md` | Source strategy, run cadence, reporting and cross-repo adoption pointers |
| `references/design.md` | Oracle, case derivation, depth by risk, test levels, determinism, reuse, anti-patterns and checklist |
| `references/pipeline.md` | The seven phases, the solo profile (which run, which are light, which wait), test request and triage formats |
| `templates/` | `test-request.yaml`, `analysis.md`, `validation.schema.json` |
| `~/.claude/rules/tests.md` | The short checklist that loads with any test file |
| `~/.claude/agents/test-validator.md` | The fresh-context validator |
| `~/.agents/references/domains/tdd.md`, `test-strategy.md` | Curated TDD and per-layer testing libraries (property-based, clock freezing, HTTP mocking, a11y, schema fuzzing, mutation, load) |
