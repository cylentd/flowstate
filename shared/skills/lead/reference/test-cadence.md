# Test cadence (Lead section 2, step 2)

The user, 2026-11-29: "Please dont wastefully run full suite." Every brief to a builder or reviewer carries this rule, so the Lead does not retype it.

The cadence is the testing skill's [strategy](../../testing/framework/strategy.md), sections 1-4. Briefs link it; this page adds the worker rules.

- **Plan the proof.** The brief's `Impact & Test Plan:` names the impact and dependents, the specific risk, the cheapest adequate proof and what widens it. The report separates actual evidence from gaps.
- **Workers run focused checks per edit:** reproduce or write the failing test first, run it, then the affected cheap tests (changed files and their dependents), by direct `pytest` (or the repo's direct runner). Never `scripts/run_suites.py`, never the full suite.
- **Widen on uncertainty or high risk** (saves, money, access, data loss, safety, multiplayer): name the extra dependents or deeper lane and why. A lane the worker may not run is a reported gap.
- **One final gate.** The land owner runs it, in the repo's land lane, including any full-suite fallback its selector requires. Workers keep the scoped self-checks, command inspection and mandatory project checks.
- **Full regression, critical journeys and bounded mutation** wait for milestones or a required gate.
- **After deploy**, only where there is a deployed boundary and the staging target is verified isolated: one authorized deployment smoke, plus targeted real journeys when applicable.
- **Reuse a pass only when its inputs match** (strategy section 4). Do not re-run for reassurance.
- **Reviewers never re-run the suite.** They independently run every cleared done-condition and the affected tests, including dependents, widened on the same risks.

**Hook backstop since 2026-11-29; the rule applies on every host.** Where installed, the PreToolUse hook `block-full-suite.py` (rules in `shared/hooks/suite_check.py`) refuses `run_suites.py`, `npm run check`, `npm test` with no file, and pytest with no file or a directory. Use the repository's land runner for landing checks. The scheduled `full-regression` job and Flowstate's Platform workflow run full suites as automation.

The builder and reviewer agent definitions (`claude/agents/builder.md`, `claude/agents/reviewer.md`) state the same rule, so a brief that omits it is still covered.
