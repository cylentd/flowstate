#!/usr/bin/env python3
"""Land gate: cheap checks by default; mutation only on explicit request.

    land_gate.py [--repo PATH] [--base origin/main] [--full] [--only a,b] [--skip a,b]

milestone.py runs mutation at a milestone; --only mutate or --full ask for it here and reuse its result
on identical inputs. Mutation needs a green suite.
Exit 0 every selected check passed,
1 a check failed, 2 usage, git or config error, or a check crashed or is not installed.

The `test-first` check: passes when no source changed, a test changed, or a branch commit carries
a `Test-Exempt: <reason>` line. Optional `.testing.json` at the repo root overrides `source`,
`tests` and `ignore` globs (a key given replaces that key's defaults); every other check reads its
own block of the same file. A `!glob` entry in any of the three lists excludes matching paths from that
list (`ignore: ["**/*.md", "!shared/skills/**/*.md"]`). The file is read as committed at `--base`, not from the working tree, so a
branch cannot loosen its own gate; its changes apply once it lands. A base with no file uses the
working tree's.
"""
import argparse
import importlib
import json
import os
import re
import subprocess
import sys

from git_metadata_guard import add_builder_attempt, verify_builder_metadata

DEFAULTS = {
    "tests": [
        "**/tests/**", "**/test/**", "**/__tests__/**", "**/test_*.py", "**/*_test.py",
        "**/*_test.go", "**/*.test.*", "**/*.spec.*", "**/conftest.py",
    ],
    "source": [
        "**/*.py", "**/*.js", "**/*.mjs", "**/*.ts", "**/*.tsx", "**/*.jsx", "**/*.java",
        "**/*.go", "**/*.ps1", "**/*.sh",
    ],
    "ignore": [
        "dist/**", "build/**", "**/*.md", "docs/**", "**/*.json", "**/*.css", "**/*.html",
        "**/*.min.js",
    ],
}
KEYS = tuple(DEFAULTS)
EXEMPT = re.compile(r"\s*Test-Exempt:[ \t]*(\S.*)$", re.IGNORECASE)
# Commit size cap (#1687, Owner 2026-12-14): soft warn at 1,200 handwritten lines, hard fail above 2,500.
SIZE_WARN_LINES = 1200
SIZE_FAIL_LINES = 2500
NUMSTAT_FIELDS = 3  # git diff --numstat emits added, deleted, path
SIZE_GENERATED_GLOBS = (
    "dist/**", "build/**", "**/*.min.js", "**/*.min.css", "**/*.map",
    "**/package-lock.json", "**/yarn.lock", "**/pnpm-lock.yaml",
    "**/bun.lock", "**/bun.lockb", "**/Cargo.lock", "**/poetry.lock",
    "**/uv.lock", "**/tests/.frozen.json",
)


def normalise(path):
    """Forward slashes, no leading ./ ."""
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


_cache = {}


def _translate(pattern):
    """Glob to regex: `**/` spans zero or more directories, `*` and `?` stay in one segment."""
    p = normalise(pattern)
    out = []
    i = 0
    n = len(p)
    while i < n:
        c = p[i]
        if c == "*":
            if p.startswith("**", i):
                j = i
                while j < n and p[j] == "*":
                    j += 1
                at_seg_start = i == 0 or p[i - 1] == "/"
                if at_seg_start and j < n and p[j] == "/":
                    out.append("(?:.*/)?")
                    i = j + 1
                    continue
                if at_seg_start and j == n:
                    out.append(".*")
                    i = j
                    continue
                out.append("[^/]*")
                i = j
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = p.find("]", i + 2)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = p[i + 1:j]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


def glob_match(pattern, path):
    rx = _cache.get(pattern)
    if rx is None:
        rx = _cache[pattern] = _translate(pattern)
    return rx.match(normalise(path)) is not None


def parse_config(data):
    """Defaults, with each key present in `data` replacing that key's list."""
    if not isinstance(data, dict):
        raise ValueError(".testing.json must be an object")
    cfg = {k: list(v) for k, v in DEFAULTS.items()}
    for key, value in data.items():
        if key not in KEYS:
            continue
        if not (isinstance(value, list) and all(isinstance(x, str) for x in value)):
            raise ValueError(f".testing.json: '{key}' must be a list of glob strings")
        cfg[key] = value
    return cfg


def read_json(root):
    """The parsed `.testing.json` at `root`; {} when root is None or the file is absent, ValueError when malformed."""
    if root is None:
        return {}
    path = os.path.join(str(root), ".testing.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as exc:
        raise ValueError(f".testing.json: {exc}") from exc


def read_json_at(root, base, *, fallback=True):
    """`.testing.json` as committed at `base`, so a branch cannot loosen the gate that checks it.
    The working tree's when the base has none, or is not a ref (the checks report that); prints one
    line when they differ. With fallback disabled, absence always returns {}. Any other git failure
    is an error, never a missing file."""
    try:
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    except GitError:
        return read_json(root) if fallback else {}
    if not git(root, "ls-tree", base, "--", ".testing.json").strip():
        return read_json(root) if fallback else {}
    text = git(root, "show", f"{base}:.testing.json")
    try:
        committed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f".testing.json at {base}: {exc}") from exc
    if fallback and committed != read_json(root):
        print(f"gate config: using {base}'s .testing.json; this branch's applies after it lands")
    return committed


def load_config(root):
    """Config for the repo at `root`; defaults when root is None or has no .testing.json."""
    return parse_config(read_json(root))


NEGATE = "!"


def list_match(globs, path):
    """A path is in a list when some glob matches it and no `!glob` entry does: `!shared/skills/**/*.md`
    in `ignore` or `tests` carves skill Markdown out of a broader `**/*.md`. Lists with no `!` entry
    behave as plain any-match, so existing .testing.json files classify unchanged."""
    hit = False
    for g in globs:
        if g.startswith(NEGATE):
            if glob_match(g[len(NEGATE):], path):
                return False
        elif glob_match(g, path):
            hit = True
    return hit


def classify(path, cfg):
    """'ignore', 'test', 'source' or 'other'; checked in that order."""
    for kind in ("ignore", "test", "source"):
        globs = cfg["tests" if kind == "test" else kind]
        if list_match(globs, path):
            return kind
    return "other"


def shadowed(config, paths):
    """[(key, glob, path)]: a `source` or `tests` glob the repo set in `.testing.json` is dead because the
    ignore list (checked first) claims every tracked path it matches; `path` is the first of them. A
    broad glob that still reaches some files is fine (tests/** with an ignored tests/x.json). Default
    globs are exempt: the defaults hide docs/**/*.py from source on purpose."""
    cfg = parse_config(config)
    found = []
    for key in ("source", "tests"):
        for pattern in config.get(key, []):
            if pattern.startswith(NEGATE):
                continue
            matched = [p for p in paths if glob_match(pattern, p)]
            if matched and all(classify(p, cfg) == "ignore" for p in matched):
                found.append((key, pattern, matched[0]))
    return found


def check_globs(root, base, config):
    """The `globs` check: (code, lines). Fails when a configured source or tests glob is dead because the
    ignore list claims every file it would match first (demo-app #333: *.html source under the default
    **/*.html ignore). Reads HEAD's own config and tree, not the base's: the branch that adds a dead glob
    must fail and the branch that fixes one must pass. This loosens nothing, since it only finds dead
    globs; every other check still reads the base's config."""
    del base, config
    try:
        names = git(root, "ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0")
        paths = [normalise(p) for p in names if p]
        own = json.loads(git(root, "show", "HEAD:.testing.json")) if ".testing.json" in paths else {}
        if not isinstance(own, dict):
            raise ValueError(".testing.json must be an object")
        dead = shadowed(own, paths)
    except GitError as exc:
        return 2, [f"git error: {exc}"]
    except json.JSONDecodeError as exc:
        return 2, [f".testing.json: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    if not dead:
        return 0, ["no configured glob is shadowed by the ignore list"]
    return 1, ([f"FAIL: {key} glob '{pattern}' never applies: the ignore list claims {path} first"
                for key, pattern, path in dead]
               + ["Fix: give .testing.json its own `ignore` list without the pattern that hides them."])


class GitError(Exception):
    pass


def git(repo, *args, raw=False):
    try:
        text_options = {} if raw else {"encoding": "utf-8", "errors": "replace"}
        proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, **text_options)
    except OSError as exc:
        raise GitError(f"cannot run git: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace") if raw else proc.stderr
        raise GitError(stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def toplevel(repo):
    return os.path.normpath(git(repo, "rev-parse", "--show-toplevel").strip())


def changed_paths(root, base):
    """Paths added, copied, modified or renamed in base...HEAD (deletions need no test)."""
    try:
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    except GitError as exc:
        raise GitError(f"unknown base ref '{base}' (fetch it, or pass --base)") from exc
    out = git(root, "diff", "--name-only", "-z", "--diff-filter=ACMRT", f"{base}...HEAD")
    return [normalise(p) for p in out.split("\0") if p]


def exemption(root, base):
    """The first non-empty `Test-Exempt:` reason in base..HEAD commit messages, or None."""
    log = git(root, "log", f"{base}..HEAD", "--format=%B")
    for line in log.splitlines():
        m = EXEMPT.match(line)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def check_test_first(root, base, config):
    """The `test-first` check: (code, lines). Source changed with no test and no exemption fails."""
    try:
        cfg = parse_config(config)
        paths = changed_paths(root, base)
        kinds = {p: classify(p, cfg) for p in paths}
        source = [p for p, k in kinds.items() if k == "source"]
        tests = [p for p, k in kinds.items() if k == "test"]
        if not source:
            return 0, ["no source changes"]
        if tests:
            return 0, [f"ok: {len(source)} source and {len(tests)} test files changed"]
        reason = exemption(root, base)
    except GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    if reason:
        return 0, [f"Test-Exempt: {reason}"]
    return 1, ([f"FAIL: {len(source)} source files changed, no test files changed:"]
               + [f"  {p}" for p in source]
               + ["Fix: add a test, or a Test-Exempt: <reason> trailer to a commit message."])


def parse_size_config(config):
    """Return (warn_lines, fail_lines, ignore_globs) from optional `.testing.json` `size` block."""
    block = config.get("size", {})
    if not isinstance(block, dict):
        raise ValueError(".testing.json: 'size' must be an object")
    warn = block.get("warn", SIZE_WARN_LINES)
    fail = block.get("max", SIZE_FAIL_LINES)
    extra = block.get("ignore", [])
    if isinstance(warn, bool) or not isinstance(warn, int) or warn < 1:
        raise ValueError(".testing.json: 'size.warn' must be a positive integer")
    if isinstance(fail, bool) or not isinstance(fail, int) or fail < warn:
        raise ValueError(".testing.json: 'size.max' must be an integer >= size.warn")
    if not (isinstance(extra, list) and all(isinstance(x, str) for x in extra)):
        raise ValueError(".testing.json: 'size.ignore' must be a list of glob strings")
    return warn, fail, [*SIZE_GENERATED_GLOBS, *extra]


def handwritten_added_lines(root, base, ignore_globs):
    """Total added lines across non-binary, non-generated files in base...HEAD."""
    try:
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    except GitError as exc:
        raise GitError(f"unknown base ref '{base}' (fetch it, or pass --base)") from exc
    out = git(root, "diff", "--numstat", "--no-renames", "-z", f"{base}...HEAD")
    total = 0
    for entry in out.split("\0"):
        if not entry:
            continue
        parts = entry.split("\t", 2)
        if len(parts) < NUMSTAT_FIELDS or parts[0] == "-":
            continue
        path = normalise(parts[2])
        if list_match(ignore_globs, path):
            continue
        total += int(parts[0])
    return total


def check_size(root, base, config):
    """The `size` check: (code, lines). Soft warning at 1,200 handwritten lines; hard FAIL above 2,500."""
    try:
        warn, fail, ignore_globs = parse_size_config(config)
        total = handwritten_added_lines(root, base, ignore_globs)
    except GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    if total > fail:
        return 1, [
            f"FAIL: {total} handwritten added lines exceeds hard cap of {fail}",
            f"Fix: split into smaller focused commits (soft warning at {warn}, hard cap {fail}).",
        ]
    if total >= warn:
        return 0, [
            f"WARN: {total} handwritten added lines (soft warning at {warn}, hard cap {fail}); "
            "keep commits focused",
        ]
    return 0, [f"ok: {total} handwritten added lines (warn {warn}, max {fail})"]


# Available checks in order: (name, module, function, slow). Each function takes
# (root, base, config) -- the repo's top level, the base ref, the parsed `.testing.json` ({} when
# absent) -- and returns (code, lines): 0 pass, 1 fail, 2 error, plus the lines to print. A check
# reads its own block of the config and its own key of `.testing-backlog.json` (backlog.py). A slow
# check is skipped once a cheaper one has failed. A new check is one row here; land scripts call
# this file once and never change.
CHECKS = [
    ("globs", "land_gate", "check_globs", False),
    ("test-first", "land_gate", "check_test_first", False),
    ("size", "land_gate", "check_size", False),
    ("tdd", "tdd_receipt", "gate_check", False),
    ("backlog", "backlog", "gate_check", False),
    ("lint", "honest_tests", "gate_check", False),
    ("magic", "magic_numbers", "gate_check", False),
    ("swallow", "swallow_check", "gate_check", False),
    ("rule-lint", "rule_lint", "gate_check", False),
    ("shape", "shape_check", "gate_check", False),
    ("freeze", "revamp", "freeze_check", False),
    ("diff-assertions", "revamp", "assertions_check", False),
    ("floor", "milestone", "floor_check", False),
    ("evidence", "evidence_check", "gate_check", False),
    ("conformance", "doctor", "gate_check", False),
    ("verdict", "verdict", "gate_check", False),
    ("mutate", "milestone", "mutate_gate_check", True),
]
NAMES = tuple(c[0] for c in CHECKS)


def resolve(module, func):
    """The check function, or None when its module or function is not installed."""
    if module == "land_gate":
        return globals()[func]
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        mod = importlib.import_module(module)
    except ImportError:
        return None
    return getattr(mod, func, None)


def run_checks(root, base, config, checks):
    """Run `checks` [(name, fn, slow)] in order, printing each; the worst code."""
    worst, failed, results = 0, [], []
    for name, fn, slow in checks:
        if fn is None:
            code, lines = 2, ["not installed: update the testing skill"]
        elif slow and failed:
            print(f"[{name}] skipped: {', '.join(failed)} failed first")
            continue
        else:
            try:
                code, lines = fn(root, base, config)
            except Exception as exc:  # a crashing check must stop the land, not pass it
                code, lines = 2, [f"crashed: {type(exc).__name__}: {exc}"]
        print(f"[{name}] {('PASS', 'FAIL', 'ERROR')[code]}")
        for line in lines:
            print(f"  {line}")
        results.append((name, code))
        if code:
            failed.append(name)
        worst = max(worst, code)
    print("land gate: " + (f"FAIL ({', '.join(failed)})" if failed else "PASS"))
    try:
        import gate_log

        gate_log.log_run(root, results)
    except Exception:  # noqa: BLE001 - logging must never change the gate result
        pass
    return worst


def names(text):
    picked = [n.strip() for n in text.split(",") if n.strip()]
    unknown = [n for n in picked if n not in NAMES]
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown check {', '.join(unknown)}; known: {', '.join(NAMES)}")
    return picked


def main(argv=None, checks=None):
    ap = argparse.ArgumentParser(description="Run cheap land checks; mutation is opt-in at milestones.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--base", default="origin/main", help="base ref (default: origin/main)")
    ap.add_argument("--full", action="store_true", help="include mutation (explicit milestone run)")
    ap.add_argument("--only", type=names, help="comma-separated checks to run, nothing else")
    ap.add_argument("--skip", type=names, default=[], help="comma-separated checks to leave out")
    add_builder_attempt(ap)
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        print(verify_builder_metadata(args.repo, args.builder_attempt))
        root = toplevel(args.repo)
        config = read_json_at(root, args.base)
        if not isinstance(config, dict):
            raise ValueError(".testing.json must be an object")
    except GitError as exc:
        print(f"land_gate: git error: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"land_gate: {exc}", file=sys.stderr)
        return 2
    if checks is None:
        selected = [entry for entry in CHECKS
                    if entry[0] != "mutate" or args.full or args.only is not None and "mutate" in args.only]
        checks = [(n, resolve(m, f), slow) for n, m, f, slow in selected]
        if not any(entry[0] == "mutate" for entry in selected):
            print("[mutate] not scheduled: milestone only (--only mutate or --full)")
    checks = [c for c in checks if (args.only is None or c[0] in args.only) and c[0] not in args.skip]
    return run_checks(root, args.base, config, checks)


if __name__ == "__main__":
    sys.exit(main())
