# Crew: the finders

A finder hunts one lens and returns findings as JSON. It never files an issue and never dispatches anyone.

## Lenses

| Source | Method | Finds |
|---|---|---|
| `deterministic` | A check that returns the same answer on the same build (overlap, hit-test, console error, a11y rule) | Blocks when confirmed |
| `vision` | A model reads a capture | Unconfirmed, P2 at most; filed only after a fresh replay or a passing deterministic check (`confirmation`) confirms it, and it names the `standard` it violates and the user `effect` |
| `journey` | A scripted route through the main flow | Dead ends, lost state |
| `monkey` | A tester that taps, drags and presses at random with a fixed seed, outside any journey | Crashes, dead ends and covered controls a route never visits; the seed goes in `seed` so the run replays; filed like any deterministic finding once replayed |
| `human` | A person's report | Confirmed once replayed |

A project picks its own lenses. Name each finder (`finder`) so triage can score its false-positive rate.

## Blind discovery (`bounty.py discover`)

The built-in finder. It walks the journeys of a journey map (`adapter.md`) with real touch input, runs two generic detectors, then replays each finding twice in fresh contexts.

| Detector | Finds | Default priority |
|---|---|---|
| `partial-cover` | An element partly covering a control | P2; P1 on a `main_route` journey |
| `input-intercepted` | The point where the move input starts is taken by another element | P1 |

Findings carry finder `journey:<id>`, source `blind-journey`, seed `empty-storage`, method `deterministic`. Detector priorities are defaults; the Lead sets the final priority. One covering element yields one finding per covered control, so triage may group them.

`--scope nightly` runs every journey. `--scope changed` runs the journeys the impact map selects, or a bounded critical set when impact is unknown. Without a map a provisional first-visit journey runs. `coverage.json` records per journey `runtime_s`, `model_cost`, `findings`, walk `notes` and `uncovered`, plus totals and any gaps. A budget limit stops the run and says so.

## Finding shape

```json
{
  "project": "myapp", "state": "build-tab-first-visit", "rule": "card-covers-control",
  "controls": ["build-button"], "priority": "P1", "method": "deterministic",
  "source": "screen-sweep", "finder": "sweep-phone", "title": "Welcome card covers Build at 390x844",
  "capture": "/abs/path.png", "measured": {"overlapPx": [50, 30]},
  "steps": ["Open with empty storage", "Dismiss the intro"], "seed": "mock", "viewport": {"width": 390, "height": 844},
  "standard": "a card must not cover a control the user needs", "effect": "the user cannot reach Build",
  "needs_input": false, "clip": null
}
```

`standard` and `effect` are required on a `vision` finding and shown in the issue for any finding that has them. A vision finding with no replay also carries `"confirmation": {"kind": "deterministic-check", "check": "<id>", "ok": true}`; triage rejects it without one.

`state`, `rule` and `controls` form the fingerprint, so name them the same way every run (`rule` from the project's rule list, `controls` as stable element ids, not CSS paths that change).

## Brief for a finder

- The screens to cover (from `bounty.py impact`) and the budget (`max_runs`, `max_seconds`, `max_findings`).
- The evidence-pack rule: every finding carries a boxed capture, measured facts, repro steps from empty storage with seed and viewport, and a clip when the bug needs input or motion.
- Browser rules of the project (an adapter's `launcher`, fresh context, muted).
- Stop at the budget and report incomplete coverage.
- Out of scope: filing, fixing, dispatching.

## Priority guide

Rate by what the user experiences, not by how the code looks. P0 blocks the main task or loses data. P1 is obvious on a first visit or the main route. P2 is noticeable with a workaround. P3 is polish.
