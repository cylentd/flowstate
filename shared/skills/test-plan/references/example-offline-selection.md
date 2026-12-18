# Example: classifying an offline test command

demo-app at commit `5af46ed34` (#1233), read from source on 2026-12-03. No test, browser or network request was run for this page.

```text
npm run test:journeys:offline
```

It runs `node --import ./tests/support/no-network.ts --test` on three files, then `python game/scripts/test_journeys_selection.py`.

## What each file does

| File | Folder says | Behavior says | Doubles and real parts | Tests |
|---|---|---|---|---|
| `tests/unit/journeys-selection.test.ts` | unit | unit | No doubles. Literal diff strings into the pure selector | 20 |
| `tests/integration/land-journeys.test.ts` | integration | integration | Real git in an owned temp repo, real PowerShell running the extracted `RunJourneys`, real selector. Fakes: `npm.cmd`, dependency install, the journey runner; `node` itself in 6 failure cases | 9 |
| `game/tests/integration/rumble-return-contract.test.ts` | integration, named contract | component: one surface in a controlled VM | Reads two real browser scripts; `node:vm` and a mini DOM stand in for the browser | 1 |
| `game/scripts/test_journeys_selection.py` | no layer folder | unit | No doubles. Pure `select()` with fixed IDs | 3 methods |

Counted from source: 33. demo-app reported 33 passed in an earlier run.

## Plan rows this supports

| Scenario | Oracle | Doubles cannot show | Residual risk |
|---|---|---|---|
| A diff selects journeys | Exact `needed` and `only` per diff | That Git emits those bytes | Covered in part by the integration file |
| Land passes the selection on | The runner command line printed | npm argument passing and the real runner | A journey command that fails only with real npm |
| Rumble shows Back after arrival | Link `href` is `/?from=rumble` | Layout, visibility, clicking, the room reading the marker | A visitor cannot see or use the link: unchecked here |

The last file proves only the side that writes the marker. A contract claim needs the reading side checked against the same value.

## Isolation: configured, not observed

| Process | Guard in source |
|---|---|
| The `node --test` command | `no-network.ts` preload configured |
| git, PowerShell and the selector `node` they or the test start | The preload flag is not on their command lines |
| `python ...test_journeys_selection.py` | None. The code read imports no network module |

No traffic count was supplied. Say "configured with doubles and a guard", never "made no requests".

## Collection traps

- **A broad glob is not a layer.** `test_[bu][ri]*_*.py` matches `test_ui_gate_launch.py` and also its `test_ui_gate_*` siblings. At this commit `test_ui_gate_launch.py` only compares launch option dicts. Siblings such as `test_ui_gate_journey_hero.py` and `test_ui_gate_storybook.py` start Chromium. demo-app's `JOURNEYS.md` records that the pattern opened Chromium during #1228.
- **Name files, classes or methods**, and list the IDs before running anything that could reach a browser.
- **A direct run can pick one class.** The Python file sets `defaultTest`, so check the printed count.

## Receipts and replays

demo-app probed `journeys.main` with doubles and an injected setup failure:

| Receipt field | Value |
|---|---|
| Selected | 1 |
| Result rows | 1, a setup failure |
| `complete` | true |
| Passes | 0 |
| Exit | 1 |
| Journey body calls | 0, counted by the probe |

`complete` means every selected ID has a result row. It says nothing about execution. From the receipt alone the execution count is unknown without start evidence.

A historical replay compared selections only:

| Same 26 changes | Journey 2 only | Full |
|---|---|---|
| Baseline | 0 | 26 |
| Reviewed selector | 7 | 19 |

Browser launches and time saved were not measured.
