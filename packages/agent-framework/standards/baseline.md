# Baseline engineering rules

Portable rules for any project. Each section has a stable id; configs select by id.

## [test-first] Test first

Write the failing test for a behaviour before the code. Run it and confirm it fails for the right reason.
Never skip, loosen or delete a test to get green; a failing test is a finding.
A change with no testable behaviour says so explicitly.

## [atomic-tests] Atomic tests and starting state

Follow `~/.agents/skills/testing/framework/strategy.md#starting-state-and-setup` (and `POM.md` for UI).
Name the behaviour under test and the preconditions it needs. Give each independently meaningful behaviour its own atomic test that arranges and cleans up its own mutable state.
Use fixtures or isolated test APIs to seed preconditions, and real user interactions for the behaviour asserted.

## [one-authority] One authority per fact

Each rule, value or definition lives in exactly one source.
Everything else is generated from it or links to it. Never hand-copy a fact into a second file.
A generated file is labelled as generated and is never edited by hand.

## [no-nested-delegation] No nested delegation

Only the coordinating agent assigns work. A worker does its task directly and never starts another worker.
Work found outside a worker's assigned files is reported, not done.

## [report-evidence] Report evidence

State the command run and its result, not a claim that it passed.
Say what could not be verified.
