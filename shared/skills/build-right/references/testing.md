# Test layers and budget, long form

Separate test levels and run profiles. Start with TDD; use the source strategy linked by the testing skill's references/strategy.md for cadence, budgets and reporting. The historical example below illustrates mechanisms, not current timings or a requirement to run slow levels on every land.

## Four layers

Day-one folders, speeds and what each proves: SKILL.md section 5. Levels and the choice per behaviour: `testing/framework/strategy.md` section 2. This file adds only what each folder must never touch:

| Layer | Never touches |
|---|---|
| unit | Network, clock, filesystem, env |
| contract | Rendering, network |
| regression (golden) | Live data, non-deterministic input |
| smoke | Nothing, this is the one layer allowed to touch the real thing |

## Determinism

Five rules. For each: the mechanism in worker-app's `tests/conftest.py` (or nearest file) where it exists, quoted; where worker-app lacks it, a minimal snippet to add.

**Pinned fixtures, never live data.** Present. `tests/conftest.py:19-22` points the app at `tests/fixtures/` before anything imports it:

```python
os.environ["worker_app_DATA"] = str(FIXTURES / "data")
os.environ["worker_app_HEADS"] = str(FIXTURES / "heads")
os.environ["worker_app_FEED"] = str(FIXTURES / "feed.json")
```

**Seeded random.** Present, but in `tests/test_render.py:44-46`, not `conftest.py`, it seeds the page's JS, not the Python test process, so it lives with the browser fixture that needs it:

```python
SEED = """
(() => { let s = 0x2f6e2b1; Math.random = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; })();
"""
```

**No clock, or a frozen one.** Missing. Nothing in `conftest.py`, `build.py`, or `tests/` freezes time, grep for `freeze|frozen|datetime.now|time.time` in both returns nothing. worker-app's golden fixtures happen not to depend on wall-clock time, so this gap is latent, not yet a flake. To add one:

```python
@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1_757_000_000.0)
```

**Network blocked.** Present, but again in `test_render.py:90`, at the point that actually makes requests, not in `conftest.py`:

```python
page.route(re.compile(r"^https?://"), lambda route: route.abort())
```

The one exception the test itself accounts for: the aborted Google Fonts request logs `Failed to load resource`, which `test_render.py:88-89` explicitly excludes from the console-error assertion rather than treating as a failure.

**No ambient env.** Partial. `conftest.py` overwrites the three env vars the app reads (above), so ambient values of those three specific vars can't leak in, but nothing clears or asserts the rest of the environment. For a repo with more than a couple of env-sensitive vars, prefer an explicit allowlist:

```python
@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("MYAPP_"):
            monkeypatch.delenv(k, raising=False)
```

## Historical small-suite example

Measured 2026-09-10 on worker-app, `python -m pytest -q` over `tests/`:

| Tests | Result | Wall time | Slowest piece |
|---|---|---|---|
| 208 | all passed | 8.0 s | Playwright browser setup for `test_no_console_errors`, 6.05 s |

That is inside the 10 s budget with the render layer included. Without it (`-m "not render"`) the suite is sub-second.

Slow-layer marker, from `pytest.ini`:

```ini
[pytest]
testpaths = tests
addopts = -q -p no:cacheprovider
markers =
    render: needs a Chromium via Playwright (about 4 s); `-m "not render"` for the sub-second set
```

In this historical example the render marker selects the slow tests. Run slow levels at milestones or when a named risk/required CI rule calls for them, not automatically at every land. Preserve an explicit full-suite command and report skipped lanes.

## Copy map

Every path below is absolute under `~/Github/worker-app/` and confirmed to exist by `ls`.

| Path | What you get | What to change for a new repo |
|---|---|---|
| `tests/conftest.py` | Env vars pointed at `tests/fixtures/` before import (lines 19-22); `--update-golden` CLI flag; a session-scoped `built` fixture that does one in-process build; a `page_file` fixture that writes it to a temp file for the browser layer | The three `os.environ[...]` names and the `FIXTURES`/`GOLDEN` paths; swap `import build` for your app's entry module |
| `tests/test_budgets.py` | Ratchet tests: file-line and function-line budgets over `design/src` and `design/*.py`, each with a named backlog dict for what's already over | `PART_LINES`, `FUNCTION_LINES`, the `SRC` path, and the three backlog dicts (`JS_BACKLOG`, `PY_FILE_BACKLOG`, `PY_BACKLOG`), set from your repo's actual current numbers, not worker-app's |
| `tests/test_render.py` | Golden-snapshot layer: seeds JS random, blocks network, drives named UI states through Playwright, diffs DOM + computed CSS props against `tests/golden/render.json` | `STATES` (your nav paths), `PROPS` (the CSS properties a theme change would move), `GOLDEN_FILE` name, and the `SEED`/`PROBE` JS strings if your app doesn't use `Math.random` or CSS classes the same way |
| `design/contract.py` | A `CONTRACT` dict of required keys per injected data block, a `problems()` walker that lists missing fields by dotted path, `validate()` that raises `SystemExit` (non-zero exit, not a caught exception) | The `CONTRACT` dict entirely, your own injected/external data shapes, and the call sites in your build script that call `validate()` per block |
| `pytest.ini` | `testpaths`, quiet output, no cache dir, the `render` marker with its own docstring on why it's slow | The marker name and its docstring if your slow layer isn't a browser; `testpaths` if tests live elsewhere |
| `scripts/land.ps1` | Guards (not on base branch, `merge=ours` driver set, no non-build dirt, exactly one commit ahead), then rebase, `pytest`, rebuild, fold generated files into the commit, `git land` | The `$generated` file list, the build command (`python design/build.py`), and `$Base` if your default branch isn't `main` |

## Ratchets

`test_budgets.py` asserts today's measured numbers as a ceiling, not a target. A function or file already over the general budget (`FUNCTION_LINES = 60`, `PART_LINES = 250`, the 500-line file rule from architecture.md's "Budgets, not vibes") gets one named entry in a backlog dict, `JS_BACKLOG`, `PY_FILE_BACKLOG`, `PY_BACKLOG`, with its size at ratchet time. Anything not already in the dict must fit the general budget; anything in the dict must not exceed its recorded size.

The rule: a ratchet only tightens. Shrinking a backlogged function below budget removes it from the dict, `test_js_backlog_is_still_needed()` (`test_budgets.py:64-68`) fails the build if a now-compliant name is still listed, so the list can't quietly rot into permission to regress. Raising a number in a backlog dict to make a failing test pass is not a valid fix; it is the thing the ratchet exists to catch.

The named backlog dict is the *one* place an over-budget item is allowed to exist without failing the build. Everywhere else, "it's already like that" is not an exemption, see architecture.md, "Contracts fail the build" and "Generated files are not source" for the same shape of rule applied to data shape and build output.
