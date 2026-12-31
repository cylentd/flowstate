"""Which files, which lines and which tests a mutation run covers, and how it runs them.

Config comes from the repo's `.testing.json` (shared with land_gate.py, whose glob matcher this reuses);
the `mutate` block holds the keys only the mutator reads.
"""
import fnmatch
import os
import pathlib
import random
import re
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import land_gate as gate  # noqa: E402
import mutate_node  # noqa: E402
from mutate_ops import lang_of  # noqa: E402

TIMEOUT_CODE = 124  # a timed-out test process; the scoring loop decides whether it counts
MUTATE_DEFAULTS = {
    "include": None,
    "test_command": {"py": "python -m pytest -x -q -p no:randomly {tests}", "js": "node --test {tests}"},
    "tests_for": None,
    "select_command": None,
    "c6": False,
    "no_baseline": False,
    "coverage_context": False,
    "scaled_timeout": False,
    "floor": 75,       # percent killed below which the gate fails
    "target": 90,      # percent killed the repo aims for; a run below it says so (never lower than the floor)
    "threshold": None,  # deprecated alias of `floor`, used only when `floor` is not set
    "timeout_s": 120,
    "max_mutants": 30,  # per file, before the sample across files
    "max_total": 60,   # mutants run in all: sampled across the changed files, seeded by the HEAD sha
    "budget_s": 600,   # a hang guard, not the bound: max_total is. A run that outlasts it fails the gate
}
NUMBERS = ("timeout_s", "max_mutants", "budget_s")
COUNTS = ("max_total",)  # positive integers
PERCENTS = ("floor", "target", "threshold")  # 0..100 inclusive
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
TEST_NAMES = ("test_*.py", "*_test.py", "*.test.*", "*.spec.*")  # a file in tests/ that matches none is a helper
TAIL_LINES = 20  # how much of a red baseline's output is kept


# ---------------------------------------------------------------- config


def _is_globs(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def _check_block(block):
    if not isinstance(block, dict):
        raise ValueError(".testing.json: 'mutate' must be an object")
    for key in block:
        if key not in MUTATE_DEFAULTS:  # a typo would otherwise fall back to the default without a word
            raise ValueError(f".testing.json: unknown mutate key '{key}' (known: {', '.join(MUTATE_DEFAULTS)})")
    for key in ("c6", "no_baseline", "coverage_context", "scaled_timeout"):
        if key in block and not isinstance(block[key], bool):
            raise ValueError(f".testing.json: mutate.{key} must be a boolean")
    for key in NUMBERS:
        v = block.get(key, 1)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0.001:
            raise ValueError(f".testing.json: mutate.{key} must be a positive number")
    for key in COUNTS:
        v = block.get(key, 1)
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f".testing.json: mutate.{key} must be a positive integer")
    for key in PERCENTS:  # 0 is allowed: a floor of 0 never fails
        v = block.get(key, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
            raise ValueError(f".testing.json: mutate.{key} is a percent: a number from 0 to 100")
    if "floor" in block and "target" in block and block["floor"] > block["target"]:
        raise ValueError(f".testing.json: mutate.floor ({block['floor']}) cannot be above mutate.target "
                         f"({block['target']})")
    if "include" in block and not _is_globs(block["include"]):
        raise ValueError(".testing.json: mutate.include must be a list of glob strings")
    cmd = block.get("test_command", {})
    if not isinstance(cmd, dict) or not all(isinstance(v, str) for v in cmd.values()):
        raise ValueError(".testing.json: mutate.test_command must map a language ('py', 'js') to a command")
    tf = block.get("tests_for")
    if "tests_for" in block and not (isinstance(tf, dict) and all(_is_globs(v) for v in tf.values())):
        raise ValueError(".testing.json: mutate.tests_for must map a source glob to a list of test files")
    sc = block.get("select_command")
    if "select_command" in block and not (isinstance(sc, str) and "{path}" in shlex.split(sc)):
        raise ValueError(".testing.json: mutate.select_command must be a command string with a {path} argument")


def config_from(data):
    """{"globs": source/tests/ignore, "mutate": the block over its defaults} from a parsed `.testing.json`.

    `mutate.floor` is the number the gate fails below: `floor`, else the deprecated `threshold`, else 75.
    `mutate.target` is never below it. ValueError when malformed."""
    globs = gate.parse_config(data)
    block = data.get("mutate", {})
    _check_block(block)
    merged = {**MUTATE_DEFAULTS, **{k: v for k, v in block.items() if k in MUTATE_DEFAULTS}}
    merged["test_command"] = {**MUTATE_DEFAULTS["test_command"], **block.get("test_command", {})}
    if "floor" not in block and block.get("threshold") is not None:
        merged["floor"] = block["threshold"]
    if "target" not in block:
        merged["target"] = max(MUTATE_DEFAULTS["target"], merged["floor"])
    merged["threshold"] = merged["floor"]  # what the old key reads
    return {"globs": globs, "mutate": merged}


def read_config(root):
    """config_from the repo's `.testing.json` (defaults when absent); ValueError when malformed."""
    return config_from(gate.read_json(root))


def eligible(rel, cfg):
    """May rel be mutated: a supported language, not a test or ignored file, inside `include` (default: source)."""
    if lang_of(rel) is None or gate.classify(rel, cfg["globs"]) in ("ignore", "test"):
        return False
    include = cfg["mutate"]["include"]
    return gate.list_match(cfg["globs"]["source"] if include is None else include, rel)


def sample_total(per_file, cap, seed):
    """{path: mutants} cut to at most cap in all, spread evenly: one per file in turn, so a big file cannot starve
    a small one. Each file's picks are a shuffle seeded by (seed, path), so the same seed (the HEAD sha) picks the
    same mutants and the picks do not depend on the order the files came in. The turn order is a seeded shuffle too:
    in name order, a diff with more files than the cap would never mutate the files late in the alphabet. Kept in
    each file's own order."""
    order = {rel: random.Random(f"{seed}:{rel}").sample(range(len(muts)), len(muts)) for rel, muts in per_file.items()}
    turns = random.Random(f"{seed}:order").sample(sorted(per_file), len(per_file))
    taken = {rel: 0 for rel in per_file}
    left = cap
    while left > 0:
        moved = False
        for rel in turns:
            if left > 0 and taken[rel] < len(order[rel]):
                taken[rel] += 1
                left -= 1
                moved = True
        if not moved:
            break
    return {rel: [per_file[rel][i] for i in sorted(order[rel][:taken[rel]])] for rel in per_file}


# ---------------------------------------------------------------- git: which files, which lines


def toplevel(path):
    return gate.toplevel(str(path))


def _fork(root, base):
    return gate.git(str(root), "merge-base", base, "HEAD").strip()


def _listed(root, *args):
    return [gate.normalise(p) for p in gate.git(str(root), *args).split("\0") if p]


def changed_paths(base, root):
    """Existing paths the branch changed (fork point to working tree), including untracked additions."""
    fork = _fork(root, base)
    names = _listed(root, "diff", "--no-renames", "--name-only", "-z", fork)
    names += _listed(root, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({p for p in names if (pathlib.Path(root) / p).is_file()})


def changed_files(base, root, cfg):
    """Eligible source files among the changed paths."""
    return [path for path in changed_paths(base, root) if eligible(path, cfg)]


def changed_lines(base, path, root):
    """1-based lines of path that differ from the fork point (committed, uncommitted); None when untracked."""
    fork = _fork(root, base)
    if gate.git(str(root), "ls-files", "--others", "--exclude-standard", "--", path).strip():
        return None  # untracked: every line is new
    diff = gate.git(str(root), "diff", "-U0", "--no-renames", fork, "--", path)
    got = set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        got.update(range(start, start + count))
    return got


# ---------------------------------------------------------------- which tests


def _repo_files(root):
    try:
        return _listed(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    except gate.GitError:
        out = []
        for d, dirs, names in os.walk(str(root)):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            out += [gate.normalise(os.path.relpath(os.path.join(d, n), str(root))) for n in names]
        return out


def _is_test_name(path):
    return any(fnmatch.fnmatchcase(os.path.basename(path), g) for g in TEST_NAMES)


def _test_files(root, cfg):
    """Every test file of a supported language, by name: tests/shapes_harness.js is a helper, not a test."""
    return sorted(f for f in set(_repo_files(root)) if lang_of(f) and gate.classify(f, cfg["globs"]) == "test"
                  and _is_test_name(f) and os.path.isfile(os.path.join(str(root), f)))


class SelectError(ValueError):
    """The repo's select_command failed: a config problem, exit 2."""


def selected_by(template, rel, root, timeout):
    """The test files the repo's select_command prints for rel, one per line; SelectError when it fails."""
    argv = [rel if tok == "{path}" else tok for tok in shlex.split(template)]
    if argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    try:
        done = subprocess.run(argv, cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SelectError(f"mutate.select_command for {rel} could not run `{template}`: {exc}") from exc
    if done.returncode != 0:
        tail = " ".join((done.stderr or done.stdout).strip().splitlines()[-3:])
        raise SelectError(f"mutate.select_command for {rel} failed (exit {done.returncode}): {tail}")
    return [gate.normalise(line.strip()) for line in done.stdout.splitlines() if line.strip()]


def tests_for(rel, root, cfg):
    """(files, whole_suite): the config's pick, else the tests naming the stem, else the language's whole suite.

    The config's pick is the `tests_for` map, then `select_command` (whatever it prints is final: nothing printed
    is untested). The named tests may be in any language (a Python test can drive a JS file); they are narrowed to
    one language, the source's own when it has named tests, so one runner takes them all. ([], False) means no
    test of the source's language exists and none names it: the file is untested."""
    given = cfg["mutate"]["tests_for"]
    if given is not None:
        for glob, files in given.items():
            if gate.glob_match(glob, rel):
                return list(files), False
    if cfg["mutate"]["select_command"] is not None:
        return selected_by(cfg["mutate"]["select_command"], rel, root, cfg["mutate"]["timeout_s"]), False
    lang = lang_of(rel)
    stem = os.path.splitext(os.path.basename(rel))[0]
    word = re.compile(r"(?<![\w$])" + re.escape(stem) + r"(?![\w$])")
    every = _test_files(root, cfg)
    by_name = {f"test_{stem}.py", f"{stem}_test.py"}   # also <stem>.test.* and <stem>.spec.*, below
    named = [t for t in every
             if os.path.basename(t) in by_name or os.path.basename(t).split(".")[:2] in ([stem, "test"], [stem, "spec"])
             or word.search(pathlib.Path(root, t).read_text(encoding="utf-8", errors="replace"))]
    langs = [lang_of(t) for t in named]
    if named:
        keep = lang if lang in langs else langs[0]
        return [t for t in named if lang_of(t) == keep], False
    return [], any(lang_of(t) == lang for t in every)


def runner_lang(rel, files):
    """The language whose test command runs these tests: the first test's, else the source's."""
    return (lang_of(test_path(files[0])) if files else None) or lang_of(rel)


def test_path(selector):
    return gate.normalise(selector.partition("::")[0])


def diff_scope(base, root, cfg, select):
    """Changed source lines plus whole files associated with changed tests by the existing selector."""
    changes = changed_paths(base, root)
    targets = {rel: changed_lines(base, rel, root) for rel in changes if eligible(rel, cfg)}
    if not cfg["mutate"]["c6"]:
        return sorted(targets.items())
    changed_tests = {rel for rel in changes if _is_test_name(rel) and gate.classify(rel, cfg["globs"]) == "test"}
    if changed_tests:
        for rel in sorted(set(_repo_files(root))):
            if eligible(rel, cfg) and pathlib.Path(root, rel).is_file():
                files, _ = select(rel)
                if changed_tests.intersection(map(test_path, files)):
                    targets[rel] = None
    return sorted(targets.items())


# ---------------------------------------------------------------- the test command


def run_selections(run, selections, late, *, retry_timeout):
    """Score each selection; None means the budget prevented a complete result."""
    results = []
    for index, selection in enumerate(selections):
        if index and late():
            return None
        code = run(selection)
        if retry_timeout and code == TIMEOUT_CODE:
            if late():
                return None
            code = run(selection)
        results.append(code != 0)
    return results


def build_command(template, files):
    """argv for a command template: `{tests}` as a whole token becomes the files, `python` this interpreter."""
    argv = []
    for tok in shlex.split(template):
        if tok == "{tests}":
            argv += files
        else:
            argv.append(tok.replace("{tests}", " ".join(files)))
    if argv and argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    return argv


def make_runner(mcfg, lang, root):
    """run(files) -> exit code of the language's test command; a hang is TIMEOUT_CODE, a missing tool 127.

    A mutant run keeps no output. run.baseline(files) -> (exit code, the last TAIL_LINES lines of its output)
    is the one run whose output is kept, so a red baseline can say why."""
    template = mcfg["test_command"][lang]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    def go(files, *, extra=(), environment=env, timeout=mcfg["timeout_s"], **io):
        """(exit code, output or None). A long list that cannot be delivered raises, and is never a kill."""
        long = None if extra else mutate_node.long_form(template, files)
        argv, feed = long or ([*build_command(template, files), *extra], None)
        try:
            with mutate_node.stdin_file(feed) as source:
                done = subprocess.run(argv, cwd=str(root), env=environment, timeout=timeout, stdin=source, **io)
        except subprocess.TimeoutExpired as exc:
            return TIMEOUT_CODE, exc.output
        except OSError as exc:
            if long:
                raise mutate_node.TransportError(f"could not start the long Node test command: {exc}") from exc
            return 127, str(exc)
        code = mutate_node.exit_code(done.returncode, done.stdout) if long else done.returncode
        return code, done.stdout

    def run(files, *, timeout=mcfg["timeout_s"]):
        return go(files, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)[0]

    def baseline(files, **options):
        code, out = go(files, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        text = out.decode("utf-8", "replace") if isinstance(out, bytes) else (out or "")
        return code, "\n".join(text.splitlines()[-TAIL_LINES:])
    run.timeout_s = mcfg["timeout_s"]
    run.baseline = baseline
    run.with_timeout = lambda files, seconds: run(files, timeout=seconds)
    if lang == "py" and "pytest" in shlex.split(template):
        run.coverage_baseline = baseline
    return run


def parses(path):
    """Does the file still parse: `compile` for Python, `node --check` for JS/TS (True when node is absent)."""
    p = pathlib.Path(path)
    if p.suffix == ".py":
        try:
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
            return True
        except SyntaxError:
            return False
    node = shutil.which("node")
    return node is None or subprocess.run([node, "--check", str(p)], capture_output=True).returncode == 0
