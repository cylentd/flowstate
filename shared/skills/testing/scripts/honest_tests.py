#!/usr/bin/env python3
"""Find the patterns that let a test pass while proving nothing.

    honest_tests.py <path>... [--diff BASE]
    honest_tests.py <path>... --write-backlog

Codes: SLEEP (fixed wait), SKIP (skip with no reason), FOCUS (.only/fit left in),
NOASSERT (test with no assertion), TAUTOLOGY (assertion that cannot fail), COND_ASSERT
(Python only: an assertion inside an if/for/while/try/match body of a test; one outcome per
test, so parametrize), LITERAL_URL (hardcoded URL), OVER_BUDGET (test body over the line limit),
COMMENTED_CODE (disabled code), RAW_LOCATOR (literal CSS or XPath in UI tests),
BIG_EQUAL (JS only: a Node assert equality on a three.js or DOM lookup; own backlog key
"lint-big-equal", so existing findings can be seeded once),
SYNTAX (the file does not parse; no opt-out).
Python (pytest, unittest), JS/TS (jest, vitest, mocha, playwright) and Java (JUnit).

One line per finding: `path:line: CODE message`. Exit 0 clean (prints `clean: N test files`),
1 findings, 2 usage or git error, or no test files found in a full scan (a wrong glob must
not pass vacuously). With --diff, zero changed test files is normal and exits 0.
Opt out on the finding's line (or the comment line above it), reason required:
`# honest: allow CODE reason` in Python, `// honest: allow CODE reason` elsewhere.
Directories are walked for test files (the `tests` globs of land_gate.py).

The land gate's `lint` check is `gate_check(root, base, config)` below: it scans `lint.paths` of
`.testing.json` (globs or directories; default every test file `git ls-files` lists) and compares
the findings with "lint" in `.testing-backlog.json`. With lint.authoring enabled on the base,
it checks literal URLs, test length, disabled code and raw UI locators against "lint-4.11". A backlog entry is
`path::test_name::CODE`: repo-relative path, the enclosing test function (the `it("title")` for
JS, `<module>` outside any), no line number; findings of one code in one test are one entry. A
finding the backlog lacks fails; a backlog entry that no longer fires also fails ("fixed: remove
from .testing-backlog.json"), so the backlog only shrinks. Seed it once with
`honest_tests.py tests --write-backlog`: it rewrites the lint entries for the files it scanned
(other files' entries and other checks' keys stay) and exits 0.

The checks live in honest_python.py (Python) and honest_text.py (JS/TS and Java); the
finding shape and text scanning helpers in honest_core.py. This file holds opt-outs,
the file walk and the command line.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backlog  # noqa: E402
import land_gate as gate  # noqa: E402
from honest_authoring import AUTHORING_CODES, authoring_findings  # noqa: E402
from honest_core import Finding, MESSAGES  # noqa: E402,F401  (re-exported)
from honest_python import check_python  # noqa: E402
from honest_text import check_java, check_js  # noqa: E402

SKIP_DIRS = {"node_modules", ".git", "dist", "build", "__pycache__", ".venv"}
LANG = {".py": "py", ".js": "js", ".mjs": "js", ".cjs": "js", ".jsx": "js", ".ts": "js",
        ".tsx": "js", ".java": "java"}
JS_TITLE = re.compile(r"""\b(?:it|test|specify)(?:\.\w+)*\s*\(\s*(['"`])(.+?)\1""")
JAVA_METHOD = re.compile(r"\bvoid\s+(\w+)\s*\(")
ALLOW = re.compile(r"(?:#|//|/\*)\s*honest:\s*allow\s+([A-Z_]+(?:,[A-Z_]+)*)[ \t]+\S")
LINT_KEY = "lint"
AUTHORING_KEY = "lint-4.11"
BIG_EQUAL_KEY = "lint-big-equal"


# ------------------------------------------------------------------ one file


def allowed(lines, finding):
    """A same-line, or comment-line-above, `honest: allow CODE reason` for this finding."""
    for no in (finding.line, finding.line - 1):
        if 1 <= no <= len(lines):
            text = lines[no - 1]
            if no == finding.line - 1 and not text.lstrip().startswith(("#", "//", "/*")):
                continue
            for m in ALLOW.finditer(text):
                if finding.code in m.group(1).split(","):
                    return True
    return False


def text_owner(lines, line, lang):
    """The test a JS/Java finding sits in: the nearest title or method above it, else <module>."""
    rx = JS_TITLE if lang == "js" else JAVA_METHOD
    for text in reversed(lines[:line]):
        m = rx.search(text)
        if m:
            return m.group(m.lastindex)
    return "<module>"


def check_text(name, text, *, authoring=False):
    lang = LANG.get(os.path.splitext(name)[1].lower())
    if lang is None:
        return []
    found = {"py": check_python, "js": check_js, "java": check_java}[lang](name, text)
    if authoring and not any(f.code == "SYNTAX" for f in found):
        found += authoring_findings(name, text, lang)
    lines = text.splitlines()
    kept = {f for f in found if f.code == "SYNTAX" or not allowed(lines, f)}
    if lang != "py":
        kept = {f._replace(func=text_owner(lines, f.line, lang)) for f in kept}
    return sorted(kept, key=lambda f: (f.line, f.code))


# ------------------------------------------------------------------ files and command line


def find_root(path):
    d = os.path.abspath(path if os.path.isdir(path) else os.path.dirname(path))
    while True:
        if os.path.exists(os.path.join(d, ".testing.json")) or os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def is_test_file(rel, cfg):
    return os.path.splitext(rel)[1].lower() in LANG and gate.list_match(cfg["tests"], rel)


def walk_tests(arg):
    """Test files under arg (a file is always checked): [(display path, absolute path)]."""
    arg = os.path.abspath(arg)
    if os.path.isfile(arg):
        return [(arg, arg)] if os.path.splitext(arg)[1].lower() in LANG else []
    root = find_root(arg)
    cfg = gate.load_config(root)
    base = root if root else os.path.dirname(arg)
    found = []
    for d, dirs, files in os.walk(arg):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            full = os.path.join(d, f)
            if is_test_file(gate.normalise(os.path.relpath(full, base)), cfg):
                found.append((full, full))
    return found


def diff_tests(paths, base_ref):
    """Test files changed in base...HEAD that sit under one of paths."""
    first = os.path.abspath(paths[0])
    start = first if os.path.isdir(first) else os.path.dirname(first)
    root = gate.toplevel(start)
    cfg = gate.load_config(root)
    bounds = [os.path.normcase(os.path.realpath(p)) for p in paths]
    found = []
    for rel in gate.changed_paths(root, base_ref):
        full = os.path.join(root, rel)
        real = os.path.normcase(os.path.realpath(full))
        under = any(real == b or real.startswith(b + os.sep) for b in bounds)
        if under and os.path.isfile(full) and is_test_file(rel, cfg):
            found.append((full, full))
    return found


# ------------------------------------------------------------------ the land gate's lint check


def entry(rel, f):
    """The backlog entry for a finding: `path::test_name::CODE`, no line number."""
    return f"{rel}::{f.func or '<module>'}::{f.code}"


def scan(root, files, *, authoring=False):
    """[(repo-relative path, Finding)] for [(shown, absolute path)] under root."""
    out = []
    for _, full in files:
        with open(full, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        rel = gate.normalise(os.path.relpath(full, root))
        out += [(rel, f) for f in check_text(full, text, authoring=authoring)]
    return out


def lint_paths(config):
    paths = (config.get("lint") or {}).get("paths") if isinstance(config, dict) else None
    if paths is None:
        return None
    if not (isinstance(paths, list) and all(isinstance(p, str) for p in paths)):
        raise ValueError(".testing.json: lint.paths must be a list of globs or directories")
    return paths


def authoring_enabled(config):
    return (config.get("lint") or {}).get("authoring") is True


def lint_files(root, config):
    """[(shown, absolute path)] the gate lints: git's tracked and unignored files under lint.paths,
    else the test files by the `tests` globs."""
    cfg, paths = gate.parse_config(config), lint_paths(config)
    listed = gate.git(root, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    out = []
    for rel in sorted({gate.normalise(p) for p in listed if p}):
        full = os.path.join(root, rel)
        if os.path.splitext(rel)[1].lower() not in LANG or not os.path.isfile(full):
            continue
        if paths is None:
            ok = is_test_file(rel, cfg)
        else:
            ok = any(gate.glob_match(p, rel) or gate.glob_match(p.rstrip("/") + "/**", rel)
                     for p in paths)
        if ok:
            out.append((rel, full))
    return out


def gate_check(root, base, config):
    """land_gate interface: (code, lines). New findings fail; so do backlog entries no longer found."""
    try:
        files = lint_files(str(root), config)
        authoring = authoring_enabled(config) and authoring_enabled(gate.read_json_at(root, base, fallback=False))
        keys = lint_keys(authoring)
        known = {item for key, entries in backlog.load(root).items() if key in keys
                 for item in entries if backlog_key(item) == key}
    except (gate.GitError, ValueError) as exc:
        return 2, [str(exc)]
    if not files:
        return 2, ["no test files found; check lint.paths in .testing.json"]
    found = scan(str(root), files, authoring=authoring)
    new, stale = backlog.partition({entry(rel, f) for rel, f in found}, known)
    fresh = set(new)
    lines = []
    for rel, f in found:
        if entry(rel, f) in fresh:
            lines.append(f"{rel}:{f.line}: {f.code} {f.message}")
    if lines:
        lines.append("Fix: fix the test, or add `# honest: allow CODE <reason>` on the line "
                     "(`// honest: allow CODE <reason>` in JS and Java).")
    lines += [f"fixed: {e} no longer fires; remove from .testing-backlog.json" for e in stale]
    if lines:
        return 1, lines
    return 0, [f"ok: {len(files)} test files, {len(known)} backlogged"]


def lint_keys(authoring):
    return (LINT_KEY, BIG_EQUAL_KEY) + ((AUTHORING_KEY,) if authoring else ())


def backlog_key(item):
    code = item.rsplit("::", 1)[-1]
    if code == "BIG_EQUAL":
        return BIG_EQUAL_KEY
    return AUTHORING_KEY if code in AUTHORING_CODES else LINT_KEY


def write_backlog(files, root, *, authoring=False):
    """Replace the scanned files' lint entries, seeding the 4.11 checks under their own key."""
    scanned = {gate.normalise(os.path.relpath(full, root)) for _, full in files}
    now = {entry(rel, f) for rel, f in scan(root, files, authoring=authoring)}
    existing = backlog.load(root)
    for key in lint_keys(authoring):
        kept = [e for e in existing.get(key, []) if e.split("::", 1)[0] not in scanned]
        current = [e for e in now if backlog_key(e) == key]
        if key == LINT_KEY or current or key in existing:
            backlog.write(root, key, kept + current)
    return len(now)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Find tests that pass while proving nothing.")
    ap.add_argument("paths", nargs="+", help="files or directories")
    ap.add_argument("--diff", metavar="BASE", help="only test files changed in BASE...HEAD")
    ap.add_argument("--write-backlog", action="store_true",
                    help="write the findings as the repo's lint backlog and exit 0")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    missing = [p for p in args.paths if not os.path.exists(p)]
    if missing:
        print(f"honest_tests: no such path: {missing[0]}", file=sys.stderr)
        return 2
    try:
        files = diff_tests(args.paths, args.diff) if args.diff else \
            [t for p in args.paths for t in walk_tests(p)]
        root = find_root(args.paths[0])
        authoring = cli_authoring(root, args.diff)
    except (gate.GitError, ValueError) as exc:
        print(f"honest_tests: {exc}", file=sys.stderr)
        return 2
    if not files and not args.diff:
        print(f"honest_tests: no test files found under {', '.join(args.paths)}", file=sys.stderr)
        return 2
    if args.write_backlog:
        if root is None:
            print("honest_tests: --write-backlog needs a git repo or .testing.json above the path",
                  file=sys.stderr)
            return 2
        n = write_backlog(files, root, authoring=authoring)
        print(f"wrote {n} lint entries to {backlog.FILE}")
        return 0
    count = 0
    for shown, full in files:
        with open(full, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        for f in check_text(full, text, authoring=authoring):
            print(f"{gate.normalise(shown)}:{f.line}: {f.code} {f.message}")
            count += 1
    if count:
        return 1
    print(f"clean: {len(files)} {'changed ' if args.diff else ''}test files")
    return 0


def cli_authoring(root, base):
    config = gate.read_json_at(root, base, fallback=False) if base and root else gate.read_json(root)
    return authoring_enabled(config)


if __name__ == "__main__":
    sys.exit(main())
