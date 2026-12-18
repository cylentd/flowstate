---
name: test-plan
description: Write a short test plan before test code. One row per behavior with its scenario, oracle, cheapest layer and selection marker, owned data and parallel safety, doubles and their fidelity check, and the real-user risk left unproven. Works for UI, API, CLI, data and pipeline changes.
when_to_use: '"Test plan", "plan the tests", "how should we test this", "what layer should this test be", "is this safe to run in parallel", "what do these mocks not prove", "classify these tests"; before tests for a Story, Epic or high-risk change; a review of what a green run proves. Not for writing the tests (testing), browser QA of a finished build, or scaffolding a repo''s layers (build-right).'
argument-hint: [change, requirement, or test files]
---

A test plan says what each test will prove before anyone writes it. It runs nothing and approves nothing.

This skill owns the plan's shape. The rules stay where they are; read them there:

| Question | Owner |
|---|---|
| Levels, selection markers, data ownership | `~/.agents/skills/testing/framework/strategy.md` section 2 |
| Preconditions, setup and steps under test | [Starting state and setup](../testing/framework/strategy.md#starting-state-and-setup) |
| Case techniques, depth by risk, reuse, merge checklist | `~/.agents/skills/testing/references/design.md` sections 2, 5 and 7 |
| Page, component and application objects | `~/.agents/skills/testing/framework/POM.md` (UI only) |

## Steps

1. Read the requirement and the repo's `## Testing` section: commands, layers, how a layer is selected, building blocks.
2. Search existing tests by intent. A behavior already proven gets a row that names the test, not a new one.
3. Write one row per independently meaningful behavior. Give each row its own starting state and setup. Name any cross-boundary journey and the risk it covers.
4. Name the residual risk. Then stop: the `testing` skill writes the tests.

## The plan

| Field | Holds |
|---|---|
| Scenario | Requirement or `VISION.md` ID, required starting state, behavior under test, and outcome |
| Oracle | The exact observable result, from the requirement or worked by hand |
| Layer | The cheapest level that sees the oracle, its selection marker or folder, and the boundary risk if above unit |
| Data and parallel | Setup that creates the starting state, including the reused fixture or isolated test API where applicable. Name shared read-only seeds, who owns mutable data, and how cleanup works on failure. |
| Doubles and fidelity | Each fake, what it cannot show, and the contract check that covers it, or "none" |
| Residual risk | What a real user could still hit with every row green, and who checks it, or "unchecked" |

Put the six fields in one table, or one short block per behavior when cells get long. Add under it:

- **Command:** the repo's real command and the test IDs it should collect. Not run: say "expected".
- **Reused:** the builders, helpers and page objects. A missing one is proposed, never invented silently.
- **Open:** each requirement ambiguity as a question. No oracle means no test yet.
- **Review contract:** the rows are the acceptance list a reviewer checks. End with one explicit out-of-scope / threat-model line (what these tests do not cover); a gap outside it becomes a follow-up ticket, not a review FAIL.

A one-behavior fix needs one row in the reply, not a file.

## Reading a command or a receipt

Classify an existing test by what it does, then note where its folder or name says otherwise. Report the mismatch; moving it is a protected-test change.

| Claim | Evidence it needs | Not evidence |
|---|---|---|
| Selects these tests | A collect or list run that prints the IDs | A glob or a file name |
| Ran | A start record per test | A selected count, or a result row |
| Passed | A pass count | A receipt marked complete |
| Cannot reach the network | The guard, and which processes it covers | A guard on the parent process alone |
| Made no outside request | A counted sink or traffic log from that run | A local URL, a configured proxy or a guard |
| Saves time or launches | Measured runs | A count of tests selected |

A worked, non-UI-heavy example with a mismatch of each kind: `references/example-offline-selection.md`.
