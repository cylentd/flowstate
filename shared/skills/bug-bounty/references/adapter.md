# Adding a project: adapter and repro specs

The skill never imports project code. A project supplies an optional adapter file and one JSON spec per repro.

## Adapter (`--adapter file.py`)

| Function | Purpose |
|---|---|
| `launcher(playwright, base_url)` | Returns a context manager yielding a browser (a project may return its own guarded browser). Omit it to use plain Chromium. |
| `prepare(context)` | Runs on each fresh context before the page loads (offline media stand-ins, feature flags). Optional. |
| `PROJECT_NAME` | The title of the project's board; `bounty.py board` reads it when `--project-name` is not given. The skill names no project. |

A project keeps its worked adapter outside this repo, in the project's own files. An adapter should find the project's own scripts folder in the checkout under test, so a historical replay uses the revision's own guard.

## Repro spec

```
id, viewport {width,height}, touch, is_mobile, reduced_motion, context, init_script, page, steps[], checks[], clip
```

Each of 2 runs uses a fresh context with empty storage. `page` is relative to the base URL. A check is `{id, js}`; `context` holds extra Playwright context options.

Every step has `do` naming the action. `js` strings are evaluated in the page and receive the saved values.

| `do` | Fields |
|---|---|
| `goto` | `url` |
| `wait` | `js` polled until truthy, optional `timeout_ms` |
| `eval` | `js`, optional `save` name to keep the result for later steps |
| `press` | `key` |
| `tap`, `click` | `selector` |
| `touch_drag` | `from` {x,y} or `from_js`, `dx`, `dy`, `save`, optional `measure` JS and `hold_until` JS; drives CDP `Input.dispatchTouchEvent`, lifts the finger in a `finally` |

A **check** is JS returning `{ok, facts, boxes}`. `ok: false` means the defect is present (`reproduced`). `boxes` are rects drawn red on the capture through a top-layer popover, so they show over modal dialogs. `facts` land in the receipt.

Write the check from the requirement (a drag that starts on the pad moves the user), not from the code under test. Wait on a condition, never a fixed sleep. Set `clip: true` when the bug needs input or motion.

## Journey map (`discover --map M.json`)

The map describes ordinary user journeys. Discovery is blind to findings and to control names: the detectors find the controls on their own. The map supplies the places, the movement contract and the setup, and may name a selector for the move input or a place to walk to.

| Field | Meaning |
|---|---|
| `version`, `project`, `page` | `page` is relative to the base URL |
| `viewports[]` | `{id, width, height, touch}` |
| `context`, `init_script` | Extra Playwright context options; JS run before the page loads |
| `places{}` | `{name: {x, z, arrive?}}` world coordinates; `arrive` is the arrival radius when the default is too far (a prompt that only shows within 4 units needs `arrive: 2`) |
| `inputs.move` | How the thumb moves the user's avatar: `selector` for a drawn pad, or `at` `[fx, fy]` viewport fractions plus `surface` for a pad drawn nowhere; `walk_from` `[fx, fy]` starts the walker elsewhere when a prompt covers `at`; `probe` is JS returning the avatar's `[x, z]` |
| `setup[]` | Unobserved steps (same vocabulary as a repro spec) that reach the playable state |
| `journeys[]` | `{id, screen, viewports?, steps, main_route?}`; a `walk_to` step names a place |
| `budgets` | `max_runs`, `max_seconds`, `max_findings`, `max_model_cost` |

`../scripts/journey.py` rejects a map that walks without a usable `inputs.move` (a `selector`, or `at` with a `surface`, and a `probe`). Detectors observe `first-visit` and the state after every step. A walker that cannot move reports `no_response`, `stalled` or `steps` in the coverage receipt instead of failing silently. Each finding is replayed twice in fresh contexts after discovery closes its browser.

Repro specs (`specs/*.json`, kept by the project in its own files) are the older teleport-style form: targeted prevention checks for known bugs, not discovery.

## Historical replay

```
bounty.py history --spec S.json --worktree W --broken REV --fixed REV --server "npx vite --port {port}" --port 5191 --out DIR
```

Use a separate git worktree of the project, never its main checkout. For each revision it checks out, starts the server in its own process group, replays, and kills the group in a `finally`. The receipt has `check`, `broken_rev`, `fixed_rev`, `broken_result` and `fixed_result`, and per revision the resolved SHA, the replay file path and sha256, and the server command. Every per-run record (facts, boxes, provenance) is kept in the replay files.

## Debugging a spec

`BOUNTY_TRACE=1` prints each step to stderr.

## Browser etiquette

Browsers may share a lock with other agents; a run can wait for it. Stop every server and browser you start and report any PID left.
