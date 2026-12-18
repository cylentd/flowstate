# Day-one scaffolds

Exact files, not a generator. Copy the tree and the seven files for the app type, then adapt names. See SKILL.md section 7 for why there is no `scaffold.py`.

The seventh file and the lifecycle documents are the exception: `scripts/scaffold_docs.py <repo>` writes `AGENTS.md`, its one-line `CLAUDE.md`, and the rest of the set in `lifecycle.md`. Each app type's `AGENTS.md` block below is the commands to put in that file's Build, Run and Land sections.

Shape to app type: scheduled poller, data pipeline, API client and notifier use python-pipeline; page rendered from data uses page-from-data; node or browser tool uses node-tool.

## python-pipeline

```
core/              pure stage functions: json -> json, no I/O
adapters/          one module per external thing (a host, the file store)
app/               orchestration: sequences stages, CLI entry point
contracts/         need() checks at each boundary
tests/
tests/golden/
tests/fixtures/
scripts/
```

**pytest.ini**, change the marker name to your slow layer.
```ini
[pytest]
testpaths = tests
addopts = -q -p no:cacheprovider
markers =
    slow: needs a real resource; excluded from the default run
```

**tests/conftest.py**, change `FIXTURES` and the env vars to what `app/` reads at import.
```python
"""tests build against tests/fixtures only. pytest --update-golden rewrites tests/golden/*.json"""
import pathlib, socket, time
import pytest

FIXTURES = pathlib.Path(__file__).resolve().parents[1] / "tests" / "fixtures"

def pytest_addoption(parser):
    parser.addoption("--update-golden", action="store_true", default=False)

@pytest.fixture(scope="session")
def update_golden(request):
    return request.config.getoption("--update-golden")

@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """A slipped live call fails loud instead of hanging or hitting a real host."""
    def guard(*a, **k):
        raise RuntimeError("network blocked in tests -- use tests/fixtures instead")
    monkeypatch.setattr(socket.socket, "connect", guard)

# Opt-in: request frozen_clock in a test that reads the clock.
@pytest.fixture
def frozen_clock(monkeypatch):
    fixed = 1_700_000_000.0
    monkeypatch.setattr(time, "time", lambda: fixed)
    return fixed

@pytest.fixture
def fixtures_dir():
    return FIXTURES
```

**tests/test_core_example.py**, replace `core.example.normalize` with the first real function under `core/`.
```python
from core.example import normalize

def test_normalize_trims_and_lowers():
    assert normalize("  Hello WORLD  ") == "hello world"
```

**contracts/example.py**, replace the two keys with the fields your first loader actually reads.
```python
"""Shape check where external data enters. One need() call per loader."""

def need(d, *keys, src):
    missing = [k for k in keys if k not in d]
    if missing:
        raise SystemExit(f"{src}: missing {', '.join(missing)}")

def validate_record(record, src="input.json"):
    need(record, "id", "value", src=src)
    return record
```

**tests/golden/test_golden.py**, replace `app.pipeline.run`; regenerate only with `--update-golden`, never by hand-editing the json.
```python
"""pytest --update-golden after confirming the change is intended -- the diff is the review."""
import json
from app.pipeline import run

def test_output_matches_golden(fixtures_dir, update_golden):
    golden_path = fixtures_dir.parent / "golden" / "output.json"
    result = run(fixtures_dir / "input.json")
    if update_golden:
        golden_path.write_text(json.dumps(result, indent=2, sort_keys=True))
        return
    assert result == json.loads(golden_path.read_text())
```

**scripts/land.py**. Set `GENERATED` to the files the build rewrites in full, or keep it empty.

```python
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ()  # Example: ("dist/output.json",)


def run(*argv):
    return subprocess.check_output(argv, cwd=ROOT, text=True).strip()


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--base", default="main")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    if run("git", "branch", "--show-current") in {"", args.base}:
        parser.error("run this from the task branch")
    if args.dry_run:
        print("Plan: test, build generated output if configured, then land.")
        return
    if not args.yes:
        parser.error("pass --yes for an authorized land")
    if run("git", "status", "--porcelain"):
        parser.error("commit the task changes first")
    subprocess.run([sys.executable, "-m", "pytest"], cwd=ROOT, check=True)
    if GENERATED:
        subprocess.run([sys.executable, "scripts/build.py"], cwd=ROOT, check=True)
        if run("git", "status", "--porcelain", "--", *GENERATED):
            run("git", "add", "--", *GENERATED)
            run("git", "commit", "--amend", "--no-edit")
    env = dict(os.environ, LAND_VIA="land.py")
    subprocess.run(["git", "land", args.base], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    main()
```

**AGENTS.md**, fill in the real commands.
```markdown
# <repo>

Build: `python app/main.py`
Test:  `python -m pytest` (`-m "not slow"` for the fast set)
Land:  `python scripts/land.py --yes`

Global rules: `<FLOWSTATE_HOME>/shared/architecture.md`.
```

## page-from-data

Adds the five-kinds-of-file split for the page; `core/render` stays pure.
```
core/              pure render(state) -> html, no I/O
adapters/          fetch or read the data source(s)
app/               assemble.py (joins parts) + build.py (injects data, writes output)
contracts/         need() checks on each injected data block
design/src/
  shell.html         structure: static markup, template slots
  css/tokens.css      style: colour/spacing/type tokens, no literals elsewhere
  css/*.css           style: one concern per file
  js/*.js             behaviour: one concern per file
  content.json        copy: every user-facing string, key -> text
tests/
tests/golden/
tests/fixtures/
scripts/
```

**pytest.ini**, same as python-pipeline's, plus a browser marker.
```ini
[pytest]
testpaths = tests
addopts = -q -p no:cacheprovider
markers =
    render: needs a Chromium via Playwright; `-m "not render"` for the sub-second set
```

**tests/conftest.py**, same `no_network` / `frozen_clock` / `update_golden` fixtures as python-pipeline's `conftest.py` above, plus:
```python
import os, pathlib, sys

REPO = pathlib.Path(__file__).resolve().parents[1]
os.environ["APP_DATA"] = str(FIXTURES / "data")   # set before build.py is imported anywhere
sys.path.insert(0, str(REPO / "app"))

@pytest.fixture(scope="session")
def built():
    import build
    return build.render()
```

**tests/test_core_example.py**, replace `core.render.format_row` with the page's first pure formatter.
```python
from core.render import format_row

def test_format_row_handles_missing_status():
    assert format_row({"name": "A", "status": None})["status"] == "--"
```

**contracts/example.py**, same `need()` as python-pipeline's, plus a null-passthrough: a block may be `None` (source unavailable) but if present must be whole.
```python
def validate_block(name, obj):
    if obj is None:
        return
    need(obj, "updated", "rows", src=name)
```

**tests/golden/test_golden.py**, compares computed styles in a real browser; regenerate with `--update-golden` after an intended visual change, the diff in that commit is the review.
```python
import json
import pytest

@pytest.mark.render
def test_render_matches_golden(built, update_golden, page):
    page.goto(f"file://{built.page_path}")
    computed = page.evaluate("() => window.__collectStyles && window.__collectStyles()")
    golden_path = "tests/golden/render.json"
    if update_golden:
        with open(golden_path, "w") as f:
            json.dump(computed, f, indent=2, sort_keys=True)
        return
    with open(golden_path) as f:
        assert computed == json.load(f)
```

**scripts/land.py**, identical to python-pipeline's above, with `GENERATED = ("index.html",)`
and the build step run unconditionally, not gated on `$generated.Count`.

**AGENTS.md**
```markdown
# <repo>

Build: `python app/build.py`
Test:  `python -m pytest` (`-m "not render"` for the fast set)
Land:  `python scripts/land.py --yes`

Global rules: `<FLOWSTATE_HOME>/shared/architecture.md`.
```

## node-tool

node-tool has eight day-one files. `tests/e2e/smoke.spec.ts` is the smoke layer, which python-pipeline runs from `land.py`.

`vitest.config` replaces `pytest.ini`; `tests/setup.ts` replaces `conftest.py`; Playwright replaces the browser golden layer and is also the smoke layer (`tests/e2e/`).
```
core/              pure functions, no I/O
adapters/          one module per external thing (a host, the file store, the browser)
app/               use cases, CLI entry point
contracts/         need() checks at each boundary
tests/
tests/golden/
tests/fixtures/
tests/e2e/         Playwright specs: the smoke layer, runs the real command once
scripts/
```

**vitest.config.ts**, replaces `pytest.ini`'s marker split with an include/exclude glob.
```typescript
import { defineConfig } from "vitest/config";
export default defineConfig({
  test: { include: ["tests/**/*.test.ts"], exclude: ["tests/e2e/**"], setupFiles: ["./tests/setup.ts"] },
});
```

**tests/setup.ts**, replaces `conftest.py`: same network block, frozen clock, fixtures-dir constant.
```typescript
import { beforeEach, vi } from "vitest";
import net from "node:net";
import path from "node:path";

export const FIXTURES = path.resolve(__dirname, "fixtures");

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(net.Socket.prototype, "connect").mockImplementation(() => {
    throw new Error("network blocked in tests -- use tests/fixtures instead");
  });
  vi.setSystemTime(new Date("2023-11-14T00:00:00Z")); // frozen clock
});
```

**tests/test_core_example.test.ts**, replace `normalize` with the first real function under `core/`.
```typescript
import { describe, expect, it } from "vitest";
import { normalize } from "../core/example";

describe("normalize", () => {
  it("trims and lowers", () => {
    expect(normalize("  Hello WORLD  ")).toBe("hello world");
  });
});
```

**contracts/example.ts**, same `need()` shape as the Python skeletons, typed. Replace the two keys with the fields your first loader actually reads.
```typescript
export function need<T extends object>(d: T, keys: (keyof T)[], src: string): void {
  const missing = keys.filter((k) => !(k in d));
  if (missing.length) throw new Error(`${src}: missing ${missing.join(", ")}`);
}
export function validateRecord(record: Record<string, unknown>, src = "input.json") {
  need(record, ["id", "value"], src);
  return record;
}
```

**tests/golden/output.test.ts**, regenerate only with `UPDATE_GOLDEN=1`; same compare-or-write pattern as the Python skeletons.
```typescript
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { run } from "../../app/pipeline";
import { FIXTURES } from "../setup";

const GOLDEN = path.join(__dirname, "output.json");

describe("golden", () => {
  it("matches the pinned output", () => {
    const result = run(path.join(FIXTURES, "input.json"));
    if (process.env.UPDATE_GOLDEN) return fs.writeFileSync(GOLDEN, JSON.stringify(result, null, 2));
    expect(result).toEqual(JSON.parse(fs.readFileSync(GOLDEN, "utf-8")));
  });
});
```

**tests/e2e/smoke.spec.ts**, the smoke layer: runs the built CLI or served page once, end to end.
```typescript
import { test, expect } from "@playwright/test";

test("the real command runs end to end", async ({ page }) => {
  await page.goto("http://localhost:3000");
  await expect(page.locator("body")).toBeVisible();
});
```

**scripts/land.py**, identical to python-pipeline's above, with `npm test` and `npm run build` in place of the `pytest` and Python build calls. Resolve `npm.cmd` on Windows.

**AGENTS.md**
```markdown
# <repo>

Build: `npm run build`
Test:  `npm test` (`npm run test:e2e` for the Playwright smoke layer)
Land:  `python scripts/land.py --yes`

Global rules: `<FLOWSTATE_HOME>/shared/architecture.md`.
```

## If anything is generated

**.gitattributes**
```
# <generated files> are build output: rewritten in full on every build, so two branches that
# both carry a build conflict on a blob that cannot be merged, only chosen.
index.html   -diff merge=ours
# merge=ours needs a driver defined, or git ignores it silently. Configure it before the first land.
```
```bash
git config --local merge.ours.driver true
```
v2 trigger: generate it once the tree has been hand-written three times.
