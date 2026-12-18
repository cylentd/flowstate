# Test plan ({{name}})

What is tested, at which layer, and when the slow levels run. The commands are in the `## Testing` section of `AGENTS.md`. The rules are in the testing skill. This file holds only what is specific to this project.

## Scenario coverage

One row per scenario in `VISION.md`. A test names its scenario ID, so searching `tests/` for the ID lists the tests; this table does not repeat them.

| Scenario | Layer | Why this layer | Deferred until |
|---|---|---|---|
| S1 | FILL: unit, contract, golden, smoke or e2e | FILL: the cheapest layer that can see it fail | none |

## Layers in use

| Layer | Lives in | Runs | Budget |
|---|---|---|---|
| unit | `tests/` over `core/` | every edit | under 10 s for the affected tests |
| contract | one per file in `contracts/` | every edit | ms |
| golden | `tests/golden/` | at land | under 1 s |
| smoke | the real command, once | at land | seconds |
| FILL: e2e, or delete this row | FILL | milestones | FILL |

## Risk

| Behaviour | If it is wrong | Extra depth |
|---|---|---|
| FILL: the behaviour that costs the most when wrong | FILL: what the user loses | FILL: a property test, mutation, or a second layer |

## Test data

FILL: where the pinned fixtures live, how the clock is controlled, and which hosts are blocked.

## Milestones

Full regression and bounded mutation run here, not at every land.

- FILL: for example before a release, or after a contract version changes.

## Not tested, and why

- FILL: a gap and its reason, or "none".
