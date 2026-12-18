---
paths:
  - "**/tests/**"
  - "**/test/**"
  - "**/__tests__/**"
  - "**/test_*.py"
  - "**/*_test.py"
  - "**/*_test.go"
  - "**/*.test.*"
  - "**/*.spec.*"
  - "**/conftest.py"
---

# Test files: rules that load with any test

**Test first, never weaken one.**

- **TDD first, then risk-based cadence.** The strategy is ~/.agents/skills/testing/framework/strategy.md. Run the behavior's failing test before implementation, affected cheap tests while editing, and one cheap final land lane. Full regression and bounded mutation run at explicit milestones, not again per worker, push or land. Preserve mandatory upstream and regulated checks.
- **Receipts, not repeated runs.** Follow test-reporting.md beside the strategy: timing, comparable per-test outcomes, TDD/fault evidence and unmeasured gaps. Reuse only input-identical evidence; cached passes are not new flake samples. Frozen/golden reapproval needs a scoped behavioral diff and independent oracle, not a blanket hash approval.
- **TDD is the default** for any code change in a repo with tests: write the failing test, watch it fail for the right reason, then write the code. A change with no testable behaviour says so with a `Test-Exempt: <reason>` commit trailer.
- **A failing test is a finding.** Never skip, loosen or delete a test to get green; fix the code, or report the test as wrong and stop. Tightening a landed test (an added assert or case, an exact value for a range) needs no yes; say what got stricter in a `Test-Tightened: <entry> <what>` commit trailer. Require Owner's typed token only when the repo enables `freeze.approvals: true`. When false, provide the repo's required disclosures and review; do not ask for a token.
- Agents write tests; runs stay deterministic. The `testing` skill holds the loop, the standards and the pipeline; the repo's `## Testing` section holds its commands.
- **Plan, then check.** The `test-plan` skill plans non-trivial tests. Before a merge request, run the checklist in ~/.agents/skills/testing/references/design.md section 7.

Run this checklist on every test before you call it done.

**Accurate**
- Asserts an exact expected outcome taken from the requirement, not from the code.
- One behavior, Arrange-Act-Assert, a name that states behavior and condition.
- Seen to fail for the right reason, then passes 10 runs in a row.
- Error cases assert the error type and message, not just "it failed".

**Efficient**
- Lowest layer that can catch the defect; no duplicate coverage higher up.
- Set up through fixtures or APIs that are safe in parallel.
- State each test's level once, using the marker or folder the runner selects on (strategy.md section 2). Feature, risk and `journey` are metadata. Keep existing selection for unmarked tests.
- Shared seeds are read-only. What a test mutates is unique per worker or test, owned or leased; cleanup runs on failure and touches only its owner's resources.
- Expensive setup (a git repo, a browser, a render) runs once per suite. Each test copies it or owns only what it changes.
- A slow runner or subprocess is real in one end-to-end test per feature; the rest stub it.

**Reusable**
- Reused an existing builder, fixture or helper before writing a new one. Keep UI actions realistic and safe in parallel. Use stable scoped locators (framework/POM.md beside the strategy).
- Near-identical tests are parameterized; no copied locators or setup.

**Simple** (clean-code rules apply to test code; the `shape` land check enforces the numbers on Python tests)
- KISS: a test or helper fits in 15 lines, with at most 6 asserts and 3 patches. No logic in a helper that a reader must trace to know what the test does.
- YAGNI: no builder option, fixture parameter or case that no test uses today. A helper used once gets inlined.
- DRY: share setup, never the input or the expected value; both stay visible in the test. Abstraction starts at the third use.
- SOLID: one reason to fail per test. Inject the boundary (clock, network, runner); never patch internals.

**Never**
- Take an expected value from the code under test.
- Use fixed sleeps. Wait on a condition.
- Put an assert inside an `if`, loop or `try`. Parametrize the cases instead.
- Retype a value that lives in a copy, token or constants file. Read it from that file (`words(key)`, the constant).
- Hand-copy a list that lives in code, or pin a magic count of it. Import the list; assert the property the count stood for.
- Edit a landed test to make it pass. It is frozen. A change that needs `Test-Reapproved: <entry> <reason>` requires Owner's typed token only when `freeze.approvals: true`. Otherwise, the author writes the disclosure and the independent landing reviewer checks it.
- Loosen a landed test without disclosing it for review. An added assert or case, or an exact value for a range, lands with `Test-Tightened: <entry> <what got stricter>` (Owner, 2026-10-30). With `freeze.approvals: true`, it needs Owner's typed token too (Owner, 2026-10-31). A loosened value, a skip, a deletion or a rename still needs `Test-Reapproved`.

Full standards: `~/.claude/skills/testing/references/design.md`. The loop: `/testing`.
