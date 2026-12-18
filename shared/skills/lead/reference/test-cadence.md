# Test cadence (Lead section 2, step 2)

The user, 2026-11-29: "Please dont wastefully run full suite." Every brief to a builder or reviewer carries this rule, so the Lead does not retype it.

- **Workers run only the touched tests:** the failing test plus the tests covering the files they changed, by direct `pytest` (or the repo's direct runner). Never `scripts/run_suites.py`, never the full suite.
- **Broader tests run once, in the repo's land lane,** which its land script runs. Full regression stays at milestones (testing skill `framework/strategy.md`).
- **Reuse an input-identical pass.** Do not re-run for reassurance.
- **Reviewers never re-run the suite.** They run only the touched tests.

**Enforced since 2026-11-29.** The PreToolUse hook `block-full-suite.py` (rules in `shared/hooks/suite_check.py`) refuses `run_suites.py`, `npm run check`, `npm test` with no file, and pytest with no file or a directory. Use the repository's land runner for landing checks. The scheduled `full-regression` job and Flowstate's Platform workflow run full suites as automation.

The builder and reviewer agent definitions (`claude/agents/builder.md`, `claude/agents/reviewer.md`) state the same rule, so a brief that omits it is still covered.
