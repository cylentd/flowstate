# Analysis: <requirement_id>

Written by the author before any test code (pipeline Phase 2). Never passed to `test-validator`.

**Stop rule:** any row under Ambiguities or Missing building blocks means stop and ask Owner. Do not write tests until each is answered.

## Behaviours

One line per behaviour the request implies, in your own words.

-

## AC to test mapping

| AC | Test name | Layer | Technique | Cases |
|---|---|---|---|---|
| AC-1 | `test_ac1_...` | unit | equivalence partitioning | |
| AC-2 | `test_ac2_...` | unit | boundary value analysis | |

Technique comes from `references/design.md` section 2 (equivalence partitioning, boundary value analysis, decision table, state transition, pairwise, negative / error guessing, property-based). An AC that cannot be automated gets a row with the reason under Cases.

## Building blocks used

| Block | Path | For |
|---|---|---|
| | | |

## Missing building blocks

Proposed, not built. Each needs Owner's yes.

| Block | Why no existing one fits |
|---|---|
| | |

## Test data needs

-

## Ambiguities

Each is a question for Owner. Empty means none.

-
