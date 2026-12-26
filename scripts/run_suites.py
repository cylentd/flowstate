#!/usr/bin/env python3
"""Every agent-config suite outside testsched: hook, script, skill and shell tests. Exit 1 on any failure.

A branch check in `.testsched.json`. testsched's own suite is the land's test step. Both claim their workers
from the machine budget. Suites run side by side; output stays in suite order.

`--base <ref>` runs what that diff selects (scripts/impact.py), unless a `--full` land set FULL_ENV. No base runs
every suite. `--full` then adds testsched's: the nightly full regression, the net for a selection miss."""
import argparse
import ast
import concurrent.futures
from collections import Counter
from datetime import datetime, timezone
import json
from math import ceil
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "testsched"))
sys.path.insert(0, str(ROOT / "shared/skills/testing/scripts"))
from testsched import landtime, runner  # noqa: E402

import impact  # noqa: E402
import land_run  # noqa: E402
from gate_log import git_out, repo_name  # noqa: E402
from platform_ci import evidence  # noqa: E402

FULL_ENV = runner.FULL_ENV
TELEMETRY_ENV = "AGENT_TEST_TELEMETRY"
TELEMETRY_NAME = "test-runs.jsonl"
TELEMETRY_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_LAST_RUN_ONE_WALL = threading.local()
_active_telemetry = None
MAX_WORKERS = 6  # 2026-10-31: 52 suites took 96-108 s on 6 workers, 357-417 s on 1, 0 failures
RAM_PER_WORKER = 0.26  # GB, the highest one suite reached on 2026-10-31 (median 0.05), not the land class's 0.6
PYTHON_SUITES = ("shared/hooks/test_*.py", "claude/hooks/test_*.py", "scripts/test_*.py",
                 "shared/scripts/test_*.py", "shared/skills/**/test_*.py", "packages/**/test_*.py")
SHELL_SUITES = ("scripts/test_*.sh", "git-hooks/test_*.sh")
PYTEST_COMMAND = ("-m", "pytest")
PYTEST_OPTIONS = ("-q", "-rs", "-p", "no:cacheprovider")
PYTEST_FILE_OPTIONS = ("-q", "-p", "no:cacheprovider")
PYTEST_TARGET = len(PYTEST_COMMAND) + 1  # After the Python executable and -m pytest.
MAX_BATCH_FILES = 14  # Keeps safe suites in the process budget: 163 for 340 files, limit 170 (2026-12-25)
PYTEST_TESTS_FAILED = 1  # pytest.ExitCode.TESTS_FAILED, without importing pytest in the runner.
SESSION_PLUGIN = re.compile(r"^pytest_plugins\s*[:=]", re.MULTILINE)
SAFE_CONFTEST_IMPORTS = {"__future__", "os", "pathlib", "pytest", "shutil"}
SAFE_CONFTEST_FROM_IMPORTS = {
    "__future__": {"annotations"},
    "os": {"linesep", "name", "pathsep", "sep"},
    "pathlib": {"Path"},
    "pytest": {"fixture"},
}
SAFE_FIXTURE_ARGS = {"monkeypatch", "request", "tmp_path", "tmp_path_factory"}
PURE_CALLS = {"Path", "all", "any", "bool", "int", "len", "max", "min", "next", "str"}
PURE_METHODS = {
    "endswith", "exists", "get", "is_dir", "is_file", "items", "lower", "lstrip",
    "partition", "resolve", "rpartition", "rsplit", "rstrip", "split", "startswith", "strip", "upper",
}
MONKEYPATCH_METHODS = {"chdir", "delenv", "setenv", "syspath_prepend"}
PYTEST_CONFIG_FILES = ("pytest.ini", ".pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")
DYNAMIC_IMPORT_NAMES = {
    "__import__", "exec_module", "import_module", "module_from_spec", "reload", "spec_from_file_location",
}
FORBIDDEN_BODY_NODES = tuple(filter(None, (
    ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom,
    ast.Global, ast.Nonlocal, ast.Delete, ast.With, ast.AsyncWith, ast.Try,
    getattr(ast, "TryStar", None), ast.Raise, ast.Yield, ast.YieldFrom, ast.Await, ast.Lambda,
)))
PYTEST_STYLE = re.compile(r"^(?:def test_|class Test)", re.MULTILINE)
MAIN_GUARD = ast.dump(ast.parse('__name__ == "__main__"', mode="eval").body)
TEST_CASE_BASE_NAMES = {"TestCase", "IsolatedAsyncioTestCase"}
TEST_CASE_BASES = {
    ast.dump(ast.parse(base, mode="eval").body)
    for name in TEST_CASE_BASE_NAMES
    for base in (name, f"unittest.{name}")
}
OUTPUT_TAIL = 2000  # characters of a failed suite's output, enough for its failing cases
NAMED_WIDTH = 200  # characters of one FAILED line, so about nine fit inside OUTPUT_TAIL
SLOWEST_RECORDED = 10  # #1118: retain ten pytest durations per suite for ranking test cuts
PYTEST_DURATIONS_BLOCK = re.compile(
    r"^=+ slowest \d+ durations =+\n(?:\d+\.\d+s (?:call|setup|teardown)[ \t]+[^\n]+\n)*",
    re.MULTILINE,
)
SHARDED_SUITES = frozenset({
    "scripts/test_land.py",
    "scripts/test_land_safety.py",
})
# Timing-sensitive land suites: their subprocess limits assume an idle machine, so they run on one
# worker after the parallel batches finish, never beside other suites.
SERIAL_LAND_SUITES = frozenset({
    "scripts/test_git_land.py", "scripts/test_land.py", "scripts/test_land_safety.py",
})
if os.name == "nt":
    # Hosted Windows competes for process starts and loopback replies under six-way load.
    SERIAL_LAND_SUITES |= {"scripts/test_devserver.py", "scripts/test_install_jobs.py", "scripts/test_install_removal.py"}
STANDALONE_SUITES = SHARDED_SUITES | SERIAL_LAND_SUITES | {"shared/skills/testing/scripts/test_land_queue_store.py"}
MAX_SHARDS_PER_SUITE = 3  # Cap per-suite shards to balance speedup against Git Bash/Windows process-spawn contention.
SHARD_SUMMARY_COUNTS = re.compile(r"(\d+)\s+(passed|failed|error|errors|skipped|xfailed|xpassed|deselected)\b")
SHARD_SKIP_LINE = re.compile(r"^SKIPPED \[(\d+)\] (.+)$")


def git_bash(windows=os.name == "nt"):
    """Find native Bash on POSIX or the Bash from the selected Git for Windows installation."""
    if windows:
        exec_path = subprocess.check_output(["git", "--exec-path"], encoding="utf-8").strip()
        git_root = pathlib.Path(exec_path).parents[2]
        bash = git_root / "bin" / "bash.exe"
        if bash.is_file():
            return str(bash)
        raise FileNotFoundError(f"Git Bash is required for shell suites: {bash}")
    bash = shutil.which("bash")
    if not bash:
        raise FileNotFoundError("Bash must be on PATH to run the shell suites")
    return bash


def uses_pytest(text):
    """Use pytest for test definitions unless the suite has a module-level main guard.

    Parse the source because guard text inside a string is not a guard.
    """
    legacy_match = bool(PYTEST_STYLE.search(text))
    try:
        body = ast.parse(text).body
        if any(isinstance(node, ast.If) and ast.dump(node.test) == MAIN_GUARD for node in body):
            return False
        return legacy_match or any(
            (isinstance(node, ast.AsyncFunctionDef) and node.name.startswith("test_"))
            or (isinstance(node, ast.ClassDef) and any(ast.dump(base) in TEST_CASE_BASES for base in node.bases))
            for node in body
        )
    except Exception:  # SyntaxError, RecursionError and MemoryError all reach here from a bad file
        # Keep dispatching malformed files so the runner reports their failure by name.
        return legacy_match


def python_argv(path):
    """A file that defines tests with no main guard is pytest's: as a script it would define them, exit 0 and
    report a pass with nothing run. Any other file runs its own checks, so it runs as a script."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if uses_pytest(text):
        return [sys.executable, *PYTEST_COMMAND, str(path), *PYTEST_FILE_OPTIONS]
    return [sys.executable, str(path)]


def suite_paths(root):
    """The ordered file inventory shared by execution and impact reader discovery."""
    return [path for pattern in (*PYTHON_SUITES, *SHELL_SUITES)
            for path in sorted(root.glob(pattern)) if path.is_file()]


def suites():
    """(name, argv) for each suite on disk, so a new test file joins without an edit here."""
    paths = suite_paths(ROOT)
    bash = git_bash() if any(path.suffix == ".sh" for path in paths) else None
    return [(path.relative_to(ROOT).as_posix(), [bash, str(path)] if path.suffix == ".sh" else python_argv(path))
            for path in paths]


def is_pytest(argv):
    return tuple(argv[1:1 + len(PYTEST_COMMAND)]) == PYTEST_COMMAND


def child_env():
    # Suites can themselves test a land. Keep those nested runs out of this land's record.
    env = {key: value for key, value in os.environ.items()
           if key not in (land_run.RUN_ENV, land_run.TIMER_ENV, evidence.REPORT_DIR, TELEMETRY_ENV)}
    # Model routing reads the Codex catalog at import: suites get none, so a new Astra cannot move expected ids.
    env["CODEX_HOME"] = str(ROOT / "scripts/no-codex-home")
    # Git tidies a repository in the background after a commit. A test that copies the repository at that moment
    # fails on a lock file that vanishes. Set by environment, so it holds when a test moves HOME.
    index = int(env.get("GIT_CONFIG_COUNT") or 0)
    env.update({"GIT_CONFIG_COUNT": str(index + 1), f"GIT_CONFIG_KEY_{index}": "maintenance.auto",
                f"GIT_CONFIG_VALUE_{index}": "false"})
    return env


def run_child(argv):
    return subprocess.run(argv, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, env=child_env())


def run_one(command, timing=None):
    name, argv = command
    pytest = is_pytest(argv)
    if pytest and "-rs" not in argv:
        argv = [*argv, "-rs"]
    if pytest and timing is not None:
        argv = [*argv, f"--durations={SLOWEST_RECORDED}", "--durations-min=0"]
    report_dir = os.environ.get(evidence.REPORT_DIR)
    if report_dir:
        log = evidence.log_path(report_dir, name)
        log.parent.mkdir(parents=True, exist_ok=True)
        if pytest:
            argv = [*argv, f"--junitxml={evidence.xml_path(report_dir, name)}"]
    started = time.perf_counter()
    done = run_child(argv)
    if report_dir:
        status = "passed" if done.returncode == 0 else f"failed (exit {done.returncode})"
        log.write_text(f"{status}\n{done.stdout}\n{done.stderr}", encoding="utf-8")
    elapsed = time.perf_counter() - started
    if timing is not None:
        slowest = landtime.slowest_tests(done.stdout, SLOWEST_RECORDED) if pytest else None
        land_run.record_suite(timing, name, elapsed, slowest)
    if pytest and done.returncode != 0:
        done.stdout = PYTEST_DURATIONS_BLOCK.sub("", done.stdout)
    _LAST_RUN_ONE_WALL.seconds = elapsed
    return name, done


def immutable_literal(node, containers=()):
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub, ast.Not, ast.Invert)):
        return immutable_literal(node.operand, containers)
    if isinstance(node, ast.Tuple):
        return all(immutable_literal(elt, containers) for elt in node.elts)
    if ast.Set in containers and isinstance(node, ast.Set):
        return all(immutable_literal(elt) for elt in node.elts)
    if ast.Dict in containers and isinstance(node, ast.Dict):
        return all(key is not None and immutable_literal(key) and immutable_literal(value)
                   for key, value in zip(node.keys, node.values))
    return False


def local_target(node, forbidden=()):
    if isinstance(node, ast.Name):
        return node.id not in forbidden
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(local_target(elt, forbidden) for elt in node.elts)
    return False


def simple_parameters(args):
    if args.vararg or args.kwarg or args.posonlyargs or args.kwonlyargs:
        return None
    if args.defaults or any(args.kw_defaults):
        return None
    return [arg.arg for arg in args.args]


def safe_mktemp_call(call):
    if len(call.args) > 2:
        return False
    if len(call.args) == 2 and not (isinstance(call.args[1], ast.Constant) and call.args[1].value is True):
        return False
    for kw in call.keywords:
        if kw.arg == "numbered":
            if not (isinstance(kw.value, ast.Constant) and kw.value.value is True):
                return False
        elif kw.arg != "basename":
            return False
    return True


def safe_function_ast(fn, allowed_globals, pure_helpers=(), *, fixture=False, items_var=None, item_var=None,
                      lookup_tables=()):
    body_module = ast.Module(body=fn.body, type_ignores=[])
    parents = {child: parent for parent in ast.walk(body_module) for child in ast.iter_child_nodes(parent)}
    outer_item_loop = fn.body[-1] if item_var is not None and fn.body else None
    special = {"os", "pytest", "shutil", *SAFE_FIXTURE_ARGS, *lookup_tables, *filter(None, (items_var, item_var))}
    assigned = set()
    for sub in ast.walk(body_module):
        if isinstance(sub, FORBIDDEN_BODY_NODES):
            return False
        if isinstance(sub, ast.Assign):
            if not all(local_target(target, special) for target in sub.targets):
                return False
            assigned.update(n.id for target in sub.targets for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(sub, ast.AnnAssign):
            if sub.target is None or not local_target(sub.target, special):
                return False
            assigned.update(n.id for n in ast.walk(sub.target) if isinstance(n, ast.Name))
        elif isinstance(sub, (ast.AugAssign, ast.NamedExpr)):
            if not local_target(sub.target, special):
                return False
            assigned.add(sub.target.id)
        elif isinstance(sub, ast.For):
            loop_forbidden = special - {item_var} if sub is outer_item_loop else special
            if not local_target(sub.target, loop_forbidden):
                return False
            assigned.update(n.id for n in ast.walk(sub.target) if isinstance(n, ast.Name))
        elif isinstance(sub, ast.comprehension):
            if sub.is_async or not local_target(sub.target, special):
                return False
            assigned.update(n.id for n in ast.walk(sub.target) if isinstance(n, ast.Name))
        elif isinstance(sub, ast.Call):
            if any(isinstance(arg, ast.Starred) for arg in sub.args) or any(kw.arg is None for kw in sub.keywords):
                return False
            if isinstance(sub.func, ast.Name):
                if sub.func.id not in PURE_CALLS and sub.func.id not in pure_helpers:
                    return False
            elif isinstance(sub.func, ast.Attribute):
                recv, attr = sub.func.value, sub.func.attr
                guarded = {"os", "pytest", "shutil", "monkeypatch", "tmp_path_factory", "request", items_var, item_var}
                allowed_call = (
                    (attr in PURE_METHODS and not (isinstance(recv, ast.Name) and recv.id in guarded))
                    or (fixture and isinstance(recv, ast.Name) and recv.id == "monkeypatch"
                        and attr in MONKEYPATCH_METHODS)
                    or (fixture and isinstance(recv, ast.Name) and recv.id == "tmp_path_factory" and attr == "mktemp")
                    or (fixture and isinstance(recv, ast.Name) and recv.id == "request" and attr == "getfixturevalue")
                    or (isinstance(recv, ast.Name) and recv.id == "shutil" and attr == "which")
                    or (item_var is not None and isinstance(recv, ast.Name) and recv.id == item_var
                        and attr == "add_marker")
                    or (item_var is not None and isinstance(recv, ast.Attribute)
                        and isinstance(recv.value, ast.Name) and recv.value.id == "pytest"
                        and recv.attr == "mark" and attr == "skip")
                )
                if not allowed_call:
                    return False
            else:
                return False
    params = {arg.arg for arg in fn.args.args}
    allowed_names = assigned | params | set(allowed_globals) | PURE_CALLS | set(pure_helpers) | set(lookup_tables)
    for sub in ast.walk(body_module):
        if not (isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)):
            continue
        if sub.id not in allowed_names:
            return False
        parent = parents.get(sub)
        if sub.id == "os":
            if not (isinstance(parent, ast.Attribute) and parent.value is sub
                    and parent.attr in SAFE_CONFTEST_FROM_IMPORTS["os"]):
                return False
        elif sub.id == "shutil":
            call = parents.get(parent) if isinstance(parent, ast.Attribute) and parent.value is sub else None
            if not (isinstance(call, ast.Call) and call.func is parent and parent.attr == "which"):
                return False
        elif sub.id == "pytest":
            if not (isinstance(parent, ast.Attribute) and parent.value is sub and parent.attr == "mark"):
                return False
        elif sub.id == "monkeypatch":
            call = parents.get(parent) if isinstance(parent, ast.Attribute) else None
            if not (isinstance(call, ast.Call) and call.func is parent and parent.attr in MONKEYPATCH_METHODS):
                return False
        elif sub.id == "tmp_path_factory":
            call = parents.get(parent) if isinstance(parent, ast.Attribute) else None
            if not (isinstance(call, ast.Call) and call.func is parent and parent.attr == "mktemp"
                    and safe_mktemp_call(call)):
                return False
        elif sub.id == "request":
            if isinstance(parent, ast.Attribute) and parent.attr == "module":
                grand = parents.get(parent)
                if not (isinstance(grand, ast.Attribute) and grand.value is parent and grand.attr == "__name__"):
                    return False
            elif isinstance(parent, ast.Attribute) and parent.attr == "getfixturevalue":
                call = parents.get(parent)
                if not (isinstance(call, ast.Call) and call.func is parent and len(call.args) == 1
                        and not call.keywords and isinstance(call.args[0], ast.Constant)
                        and call.args[0].value == "tmp_path"):
                    return False
            else:
                return False
        elif items_var is not None and sub.id == items_var:
            if not (isinstance(parent, ast.For) and parent.iter is sub):
                return False
        elif item_var is not None and sub.id == item_var:
            if isinstance(parent, ast.Attribute) and parent.attr == "nodeid":
                continue
            call = parents.get(parent) if isinstance(parent, ast.Attribute) and parent.attr == "add_marker" else None
            if not (isinstance(call, ast.Call) and call.func is parent and len(call.args) == 1 and not call.keywords):
                return False
        elif sub.id in lookup_tables:
            in_compare = (isinstance(parent, ast.Compare) and sub in parent.comparators
                          and all(isinstance(op, (ast.In, ast.NotIn)) for op in parent.ops))
            call = parents.get(parent) if isinstance(parent, ast.Attribute) and parent.attr in {"items", "get"} else None
            if not (in_compare or (isinstance(call, ast.Call) and call.func is parent)):
                return False
    return True


def pure_helper_module(path, root):
    """Return proven-pure function names from a local helper module, or None if stateful."""
    try:
        resolved = path.resolve()
        if path.is_symlink() or not path.is_file() or not resolved.is_relative_to(root):
            return None
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    scalars, lookup_tables, functions = set(), set(), {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        if isinstance(stmt, ast.Import) and all(a.name in SAFE_CONFTEST_IMPORTS and not a.asname for a in stmt.names):
            scalars.update(a.name for a in stmt.names)
        elif (isinstance(stmt, ast.ImportFrom) and stmt.level == 0 and stmt.module in SAFE_CONFTEST_IMPORTS
              and all(a.name in SAFE_CONFTEST_FROM_IMPORTS.get(stmt.module, ()) and not a.asname for a in stmt.names)):
            scalars.update(a.name for a in stmt.names)
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            if immutable_literal(stmt.value):
                scalars.add(name)
            elif immutable_literal(stmt.value, (ast.Set, ast.Dict)):
                lookup_tables.add(name)
            else:
                return None
        elif isinstance(stmt, ast.FunctionDef) and not stmt.decorator_list:
            if simple_parameters(stmt.args) is None:
                return None
            functions[stmt.name] = stmt
        else:
            return None
    for fn in functions.values():
        if not safe_function_ast(fn, scalars, set(functions), lookup_tables=lookup_tables):
            return None
    return set(functions)


def local_helper_functions(base_dir, module, root):
    parts = module.split(".")
    package = base_dir
    for part in parts[:-1]:
        package = package / part
        init = package / "__init__.py"
        if (init.exists() or init.is_symlink()) and pure_helper_module(init, root) is None:
            return None
    return pure_helper_module((package / parts[-1]).with_suffix(".py"), root)


def function_fixture_decorator(decorator, direct_fixture):
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    is_fixture = (
        (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
         and target.value.id == "pytest" and target.attr == "fixture")
        or (direct_fixture and isinstance(target, ast.Name) and target.id == "fixture")
    )
    if not is_fixture:
        return False
    if not isinstance(decorator, ast.Call):
        return True
    if decorator.args:
        return False
    for kw in decorator.keywords:
        if kw.arg == "autouse" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, bool):
            continue
        if kw.arg == "scope" and isinstance(kw.value, ast.Constant) and kw.value.value == "function":
            continue
        return False
    return True


def isolated_modifyitems(fn, allowed_globals, pure_helpers):
    """Allow pytest_collection_modifyitems only when it independently marks each item."""
    params = simple_parameters(fn.args)
    if fn.decorator_list or params is None or len(params) != 1 or not fn.body:
        return False
    items_var = params[0]
    loop = fn.body[-1]
    if not (isinstance(loop, ast.For) and isinstance(loop.target, ast.Name)
            and isinstance(loop.iter, ast.Name) and loop.iter.id == items_var and not loop.orelse):
        return False
    item_var = loop.target.id
    if item_var == items_var:
        return False
    for guard in fn.body[:-1]:
        if not (isinstance(guard, ast.If) and not guard.orelse and len(guard.body) == 1
                and isinstance(guard.body[0], ast.Return) and guard.body[0].value is None):
            return False
        if any(isinstance(n, ast.NamedExpr) or (isinstance(n, ast.Name) and n.id == items_var)
               for n in ast.walk(guard.test)):
            return False
    defined = {item_var}
    base_names = set(allowed_globals) | PURE_CALLS | set(pure_helpers)
    for stmt in loop.body:
        if any(isinstance(n, (ast.Break, ast.Continue, ast.Return, ast.AugAssign, ast.NamedExpr))
               for n in ast.walk(stmt)):
            return False
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            if any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in (defined | base_names)
                   for n in ast.walk(stmt.value)):
                return False
            defined.add(stmt.targets[0].id)
        elif isinstance(stmt, ast.If) and not stmt.orelse:
            if any(isinstance(n, (ast.Assign, ast.AnnAssign, ast.For)) for n in ast.walk(stmt)):
                return False
            if any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in (defined | base_names)
                   for n in ast.walk(stmt)):
                return False
        elif isinstance(stmt, ast.Expr):
            if any(isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in (defined | base_names)
                   for n in ast.walk(stmt)):
                return False
        else:
            return False
    return safe_function_ast(fn, allowed_globals, pure_helpers, items_var=items_var, item_var=item_var)


def isolated_conftest(conftest, root):
    """True only when a conftest.py is statically proven free of cross-file state."""
    if conftest.is_symlink() or not conftest.is_file():
        return False
    try:
        text = conftest.read_text(encoding="utf-8-sig")
        if SESSION_PLUGIN.search(text):
            return False
        tree = ast.parse(text)
    except Exception:
        return False
    allowed_globals, pure_helpers, fixtures, direct_fixture = set(), set(), set(), False
    for stmt in tree.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue
        if isinstance(stmt, ast.Import):
            if not all(alias.name in SAFE_CONFTEST_IMPORTS and not alias.asname for alias in stmt.names):
                return False
            allowed_globals.update(alias.name for alias in stmt.names)
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.level != 0 or not stmt.module or any(a.name == "*" or a.asname for a in stmt.names):
                return False
            if stmt.module in SAFE_CONFTEST_IMPORTS:
                allowed = SAFE_CONFTEST_FROM_IMPORTS.get(stmt.module, ())
                if not all(a.name in allowed for a in stmt.names):
                    return False
                allowed_globals.update(a.name for a in stmt.names)
                if stmt.module == "pytest" and any(a.name == "fixture" for a in stmt.names):
                    direct_fixture = True
            else:
                helper_funcs = local_helper_functions(conftest.parent, stmt.module, root)
                if helper_funcs is None or not all(a.name in helper_funcs for a in stmt.names):
                    return False
                pure_helpers.update(a.name for a in stmt.names)
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            name = stmt.targets[0].id
            if name == "pytest_plugins" or not immutable_literal(stmt.value):
                return False
            allowed_globals.add(name)
        elif isinstance(stmt, ast.FunctionDef):
            if stmt.name == "pytest_collection_modifyitems":
                if not isolated_modifyitems(stmt, allowed_globals, pure_helpers):
                    return False
            elif stmt.name.startswith("pytest_") or len(stmt.decorator_list) != 1:
                return False
            elif not function_fixture_decorator(stmt.decorator_list[0], direct_fixture):
                return False
            else:
                params = simple_parameters(stmt.args)
                if params is None or not (set(params) <= (SAFE_FIXTURE_ARGS | fixtures)):
                    return False
                if not safe_function_ast(stmt, allowed_globals, pure_helpers, fixture=True):
                    return False
                fixtures.add(stmt.name)
        else:
            return False
    return True


def has_local_pytest_config(directory):
    for name in PYTEST_CONFIG_FILES:
        cfg = directory / name
        if not (cfg.exists() or cfg.is_symlink()):
            continue
        if name in ("pytest.ini", ".pytest.ini") or cfg.is_symlink() or not cfg.is_file():
            return True
        try:
            if "pytest" in cfg.read_text(encoding="utf-8-sig"):
                return True
        except OSError:
            return True
    return False


def directory_is_batch_safe(directory, root, cache):
    if directory in cache:
        return cache[directory]
    if not directory.is_relative_to(root):
        cache[directory] = False
        return False
    if directory == root and any((anc / "conftest.py").exists() or (anc / "conftest.py").is_symlink()
                                 for anc in root.parents):
        cache[directory] = False
        return False
    if directory != root and not directory_is_batch_safe(directory.parent, root, cache):
        cache[directory] = False
        return False
    conftest = directory / "conftest.py"
    safe = (
        not has_local_pytest_config(directory)
        and (not (conftest.exists() or conftest.is_symlink()) or isolated_conftest(conftest, root))
    )
    cache[directory] = safe
    return safe


def os_path_call(node, attr):
    return (isinstance(node, ast.Call) and not node.keywords and len(node.args) == 1
            and isinstance(node.func, ast.Attribute) and node.func.attr == attr
            and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "path"
            and isinstance(node.func.value.value, ast.Name) and node.func.value.value.id == "os")


def own_dir_expr(node, own_dir_vars):
    if isinstance(node, ast.Name) and node.id in own_dir_vars:
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str":
        return len(node.args) == 1 and not node.keywords and own_dir_expr(node.args[0], own_dir_vars)
    if os_path_call(node, "dirname"):
        arg = node.args[0]
        if isinstance(arg, ast.Name) and arg.id == "__file__":
            return True
        return ((os_path_call(arg, "abspath") or os_path_call(arg, "realpath"))
                and isinstance(arg.args[0], ast.Name) and arg.args[0].id == "__file__")
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = node.value
        if (isinstance(base, ast.Call) and isinstance(base.func, ast.Attribute)
                and base.func.attr == "resolve" and not base.args and not base.keywords):
            base = base.func.value
        if (isinstance(base, ast.Call) and len(base.args) == 1 and not base.keywords
                and isinstance(base.args[0], ast.Name) and base.args[0].id == "__file__"):
            return ((isinstance(base.func, ast.Name) and base.func.id == "Path")
                    or (isinstance(base.func, ast.Attribute) and base.func.attr == "Path"
                        and isinstance(base.func.value, ast.Name) and base.func.value.id == "pathlib"))
    return False


def safe_sys_path_use(node, parents, own_dir_vars):
    parent = parents.get(node)
    if isinstance(parent, ast.Compare) and node in parent.comparators:
        return all(isinstance(op, (ast.In, ast.NotIn)) for op in parent.ops)
    if isinstance(parent, ast.Attribute) and parent.value is node and parent.attr in ("insert", "append"):
        call = parents.get(parent)
        if not (isinstance(call, ast.Call) and call.func is parent and not call.keywords):
            return False
        arg_index = 0 if parent.attr == "append" else 1
        return len(call.args) == arg_index + 1 and own_dir_expr(call.args[arg_index], own_dir_vars)
    return False


def isolated_suite_imports(text):
    """True when a test file does not mutate shared sys.modules or foreign sys.path state."""
    try:
        tree = ast.parse(text)
    except Exception:
        return True
    own_dir_vars = {
        stmt.targets[0].id
        for stmt in tree.body
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name) and own_dir_expr(stmt.value, set())
    }
    sys_names = {"sys"}
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            sys_names.update(a.asname for a in node.names if a.name == "sys" and a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "sys":
            if any(a.name in ("modules", "path", "*") for a in node.names):
                return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in DYNAMIC_IMPORT_NAMES:
            return False
        if isinstance(node, ast.Attribute):
            if node.attr in DYNAMIC_IMPORT_NAMES or node.attr == "syspath_prepend":
                return False
            if isinstance(node.value, ast.Name) and node.value.id in sys_names:
                if node.attr == "modules":
                    return False
                if node.attr == "path" and not safe_sys_path_use(node, parents, own_dir_vars):
                    return False
    return True


def batch_directory(command, cache=None):
    """Only an isolated default single-file command shares a session with its directory peers."""
    name, argv = command
    if name in STANDALONE_SUITES:
        return None
    if tuple(argv[:PYTEST_TARGET]) != (sys.executable, *PYTEST_COMMAND):
        return None
    if tuple(argv[PYTEST_TARGET + 1:]) != PYTEST_FILE_OPTIONS:
        return None
    path = ROOT / argv[PYTEST_TARGET]
    if path.suffix != ".py" or not path.is_file() or path.is_symlink():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if SESSION_PLUGIN.search(text) or not isolated_suite_imports(text):
        return None
    root = ROOT.resolve()
    directory = path.parent.resolve()
    memo = {} if cache is None else cache
    return directory if directory_is_batch_safe(directory, root, memo) else None


def command_batches(commands, workers):
    # Platform CI consumes the standalone logs and xunit2 reports; custom pytest
    # options can change selection or terminate a whole session on one failure.
    commands = list(commands)
    if any(os.environ.get(key) for key in (evidence.REPORT_DIR, "PYTEST_ADDOPTS", "PYTEST_PLUGINS")):
        yield from ([command] for command in commands)
        return
    cache = {}
    target = max(1, min(MAX_BATCH_FILES, ceil(len(commands) / workers)))
    batches = []
    open_batches = {}
    for command in commands:
        directory = batch_directory(command, cache)
        if directory is None:
            batches.append([command])
            continue
        batch = open_batches.get(directory)
        if batch is None or len(batch) == target:
            batch = open_batches[directory] = []
            batches.append(batch)
        batch.append(command)
    yield from batches


def cases_by_file(xml, commands):
    """xunit1 includes file paths even when pytest's root differs from ours."""
    by_file = {pathlib.Path(argv[PYTEST_TARGET]).name: [] for _, argv in commands}
    if len(by_file) != len(commands):
        return None
    for case in ET.parse(xml).iter("testcase"):
        case_file = pathlib.Path(case.get("file", "")).name
        if case_file not in by_file:
            return None
        by_file[case_file].append(case)
    return list(by_file.values()) if all(by_file.values()) else None


def suite_result(argv, cases):
    """Build one file's summary and failure details from pytest's own case reports."""
    counts = Counter()
    skips = Counter()
    failures = []
    named = []  # printed last, so they survive the cut to OUTPUT_TAIL
    for case in cases:
        error = next((marker for marker in case if marker.tag in {"error", "failure"}), None)
        skipped = case.find("skipped")
        if error is not None:
            counts["failed" if error.tag == "failure" else "error"] += 1
            reason = (error.get("message") or "").partition("\n")[0]
            named.append(f"FAILED {case.get('name', '')}: {reason}"[:NAMED_WIDTH])
            failures.extend([case.get("name", ""), error.text or error.get("message", "")])
            failures.extend(capture.text for capture in case if capture.tag in {"system-out", "system-err"}
                            and capture.text)
        elif skipped is not None:
            counts["skipped"] += 1
            skips[skipped.text or skipped.get("message", "")] += 1
        else:
            counts["passed"] += 1
    summary = ", ".join(f"{count} {outcome}" for outcome, count in counts.items())
    skip_lines = [f"SKIPPED [{count}] {reason}" for reason, count in skips.items()]
    return subprocess.CompletedProcess(argv, int(bool(failures)), "\n".join([*failures, *skip_lines, *named, summary]), "")


def record_batch(timing, commands, cases, elapsed, stdout):
    # JUnit measures case wall time across all phases. Split the shared process
    # startup and collection overhead evenly so the suite totals retain it.
    seconds = [sum(float(case.get("time", "0")) for case in group) for group in cases]
    overhead = max(0.0, elapsed - sum(seconds)) / len(commands)
    durations = landtime.slowest_tests(stdout, limit=None)
    for (name, argv), wall in zip(commands, seconds):
        filename = pathlib.Path(argv[PYTEST_TARGET]).name
        slowest = [(duration, node) for duration, node in durations
                   if pathlib.Path(node.split(" ", 1)[1].split("::", 1)[0]).name == filename]
        land_run.record_suite(timing, name, wall + overhead, slowest[:SLOWEST_RECORDED])


def xml_error_files(xml, known_files):
    """Identify files with XML error/failure markers, and whether any failure lacked one."""
    try:
        cases = list(ET.parse(xml).iter("testcase"))
    except (OSError, ET.ParseError):
        return set(), True
    attributed = set()
    unattributed = False
    for case in cases:
        if not any(marker.tag in {"error", "failure"} for marker in case):
            continue
        case_file = pathlib.Path(case.get("file", "")).name
        if case_file in known_files:
            attributed.add(case_file)
        else:
            unattributed = True
    return attributed, unattributed or not attributed


def exit_banners(stdout):
    return [
        banner
        for line in stdout.splitlines()
        if line.startswith("!") and (banner := line.strip("! ").strip())
        and not re.fullmatch(r"Interrupted: \d+ errors? during collection", banner)
    ]


def batch_failure_covered(batch_done, attributed, unattributed, recovered):
    failed_outputs = "\n".join(done.stdout + done.stderr for _, _, done, *_ in recovered if done.returncode != 0)
    if batch_done.stderr.strip() and batch_done.stderr.strip() not in failed_outputs:
        return False
    if any(banner not in failed_outputs for banner in exit_banners(batch_done.stdout)):
        return False
    if attributed and not unattributed:
        by_file = {pathlib.Path(argv[PYTEST_TARGET]).name: done for _, argv, done, *_ in recovered}
        return (all(by_file[file].returncode != 0 for file in attributed)
                and any(done.returncode == batch_done.returncode for _, _, done, *_ in recovered))
    return any(done.returncode == batch_done.returncode for _, _, done, *_ in recovered)


def pytest_batch(commands, timing):
    """Return (per_file_results, None), or (None, batch_failure) to retry independently."""
    first = commands[0][1]
    paths = [argv[PYTEST_TARGET] for _, argv in commands]
    known_files = {pathlib.Path(path).name for path in paths}
    with tempfile.TemporaryDirectory(prefix="suite-batch-") as tmp:
        xml = pathlib.Path(tmp) / "pytest.xml"
        argv = [*first[:PYTEST_TARGET], *paths, *PYTEST_OPTIONS, f"--junitxml={xml}",
                "-o", "junit_family=xunit1", "-o", "junit_logging=all", "-o", "junit_log_passing_tests=false"]
        if timing is not None:
            argv += ["--durations=0", "--durations-min=0"]
        started = time.perf_counter()
        done = run_child(argv)
        elapsed = time.perf_counter() - started
        failure = None
        if done.returncode != 0:
            stdout = PYTEST_DURATIONS_BLOCK.sub("", done.stdout)
            if not (stdout + done.stderr).strip():
                stdout = f"pytest batch exited with code {done.returncode}\n"
            batch_done = subprocess.CompletedProcess(argv, done.returncode, stdout, done.stderr)
            attributed, unattributed = xml_error_files(xml, known_files)
            failure = batch_done, attributed, unattributed
        if done.returncode not in (0, PYTEST_TESTS_FAILED) or done.stderr:
            return None, failure
        # JUnit has no independent test result for a non-strict unexpected pass.
        if re.search(r"\bx(?:failed|passed)\b", done.stdout.rstrip().rpartition("\n")[2]):
            return None, failure
        try:
            cases = cases_by_file(xml, commands)
        except (OSError, ET.ParseError):
            return None, failure
    if cases is None:
        return None, failure
    seconds = [sum(float(case.get("time", "0")) for case in group) for group in cases]
    overhead = max(0.0, elapsed - sum(seconds)) / len(commands)
    walls = [wall + overhead for wall in seconds]
    results = [(name, argv, suite_result(argv, group), wall)
               for (name, argv), group, wall in zip(commands, cases, walls)]
    if any(result.returncode for _, _, result, _ in results) != bool(done.returncode):
        return None, failure
    if timing is not None:
        record_batch(timing, commands, cases, elapsed, done.stdout)
    return results, None


def run_batch(commands, timing):
    failure = None
    if len(commands) > 1:
        results, failure = pytest_batch(commands, timing)
        if results is not None:
            return [(name, argv, done, wall, 0) for name, argv, done, wall in results]
    retry_count = 1 if failure is not None else 0
    retries = []
    for command in commands:
        _LAST_RUN_ONE_WALL.seconds = None
        name, done = run_one(command, timing)
        wall = _LAST_RUN_ONE_WALL.seconds
        retries.append((name, command[1], done, 0.0 if wall is None else wall, retry_count))
    if failure is None:
        return retries
    batch_done, attributed, unattributed = failure
    recovered = [
        (name, argv, batch_done if pathlib.Path(argv[PYTEST_TARGET]).name in attributed and done.returncode == 0
         else done, wall, count)
        for name, argv, done, wall, count in retries
    ]
    if batch_failure_covered(batch_done, attributed, unattributed, recovered):
        return recovered
    batch_name = f"batch ({', '.join(name for name, _ in commands)})"
    return [(batch_name, batch_done.args, batch_done, 0.0, 0), *recovered]


def should_shard(name, argv, workers):
    """Shard slow configured single-file pytest suites across the existing worker pool."""
    if workers <= 1 or name not in SHARDED_SUITES:
        return False
    if any(os.environ.get(key) for key in (evidence.REPORT_DIR, "PYTEST_ADDOPTS", "PYTEST_PLUGINS")):
        return False
    return tuple(argv[:PYTEST_TARGET]) == (sys.executable, *PYTEST_COMMAND) and len(argv) > PYTEST_TARGET


def collect_nodeids(argv):
    """Collect pytest item nodeids for a single-file suite, or None to fall back unsharded."""
    target = argv[PYTEST_TARGET]
    marker = f"{pathlib.Path(target).name}::"
    done = run_child([*argv[:PYTEST_TARGET], target, "--collect-only", "-q", "-p", "no:cacheprovider"])
    if done.returncode != 0:
        return None
    nodeids = [line.strip() for line in done.stdout.splitlines() if marker in line]
    return nodeids if len(nodeids) > 1 else None


def shard_nodeids(nodeids, workers, max_shards=MAX_SHARDS_PER_SUITE):
    """Partition nodeids into balanced round-robin shards."""
    count = max(1, min(workers, max_shards, len(nodeids)))
    return [nodeids[index::count] for index in range(count)]


def run_shard(argv, nodeids, timing):
    shard_argv = [*argv[:PYTEST_TARGET], *nodeids, *argv[PYTEST_TARGET + 1:]]
    if "-rs" not in shard_argv:
        shard_argv = [*shard_argv, "-rs"]
    if timing is not None:
        shard_argv = [*shard_argv, f"--durations={SLOWEST_RECORDED}", "--durations-min=0"]
    started = time.perf_counter()
    done = run_child(shard_argv)
    finished = time.perf_counter()
    return started, finished, done


def merge_shard_results(name, argv, shard_runs, timing):
    """Merge shard subprocess outcomes into one deterministic suite result."""
    started = min(run[0] for run in shard_runs)
    finished = max(run[1] for run in shard_runs)
    elapsed = max(0.0, finished - started)
    if timing is not None:
        all_slowest = [entry for _, _, done in shard_runs
                       for entry in landtime.slowest_tests(done.stdout, SLOWEST_RECORDED)]
        all_slowest.sort(key=lambda item: item[0], reverse=True)
        land_run.record_suite(timing, name, elapsed, all_slowest[:SLOWEST_RECORDED])
    returncode = next((done.returncode for _, _, done in shard_runs if done.returncode != 0), 0)
    counts = Counter()
    skips = Counter()
    for _, _, done in shard_runs:
        if done.returncode != 0:
            continue
        lines = [line.strip() for line in PYTEST_DURATIONS_BLOCK.sub("", done.stdout).splitlines() if line.strip()]
        for line in lines[:-1]:
            match = SHARD_SKIP_LINE.match(line)
            if match:
                skips[match.group(2)] += int(match.group(1))
        if lines:
            for qty, label in SHARD_SUMMARY_COUNTS.findall(lines[-1]):
                counts[label] += int(qty)
    skip_lines = [f"SKIPPED [{qty}] {reason}" for reason, qty in skips.items()]
    if returncode != 0:
        out_parts, err_parts = [], []
        for _, _, done in shard_runs:
            if done.returncode != 0:
                cleaned = PYTEST_DURATIONS_BLOCK.sub("", done.stdout).strip()
                if cleaned:
                    out_parts.append(cleaned)
                if done.stderr.strip():
                    err_parts.append(done.stderr.strip())
        return subprocess.CompletedProcess(argv, returncode, "\n".join(out_parts), "\n".join(err_parts)), tuple(skip_lines), elapsed
    summary = ", ".join(f"{qty} {label}" for label, qty in counts.items())
    summary_line = f"{summary} in {elapsed:.2f}s ({len(shard_runs)} shards)" if summary else f"{len(shard_runs)} shards passed"
    return subprocess.CompletedProcess(argv, 0, "\n".join([*skip_lines, summary_line]), ""), (), elapsed


def run_land_batches(commands, workers):
    """Run parallel batches, then run timing-sensitive land suites on one worker."""
    commands = list(commands)
    parallel = [command for command in commands if command[0] not in SERIAL_LAND_SUITES]
    serial = [command for command in commands if command[0] in SERIAL_LAND_SUITES]
    failed = run_all(parallel, workers)
    if serial:
        failed.extend(run_all(serial, 1))
    return failed


def run_all(commands, workers=1):
    """Run every (name, argv) on `workers` threads and return the names that failed."""
    failed = []
    commands = list(commands)
    timing = land_run.suite_run(ROOT)
    sink = _active_telemetry
    batches = list(command_batches(commands, workers))
    plan = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        collected = {}
        for idx, batch in enumerate(batches):
            if len(batch) == 1:
                name, argv = batch[0]
                if should_shard(name, argv, workers):
                    collected[idx] = (name, argv, pool.submit(collect_nodeids, argv))
        shard_plans = {}
        for idx, (name, argv, future) in collected.items():
            nodeids = future.result()
            if nodeids is not None:
                shard_plans[idx] = (name, argv, shard_nodeids(nodeids, workers))
        for idx, batch in enumerate(batches):
            if idx in shard_plans:
                name, argv, shards = shard_plans[idx]
                futures = [pool.submit(run_shard, argv, items, timing) for items in shards]
                plan[name] = ("sharded", name, argv, futures)
            else:
                entry = ("batch", pool.submit(run_batch, batch, timing))
                plan.update((name, entry) for name, _ in batch)
        completed = {}
        for name, _ in commands:
            entry = plan[name]
            if name in completed:
                batch_results = [completed.pop(name)]
            elif entry[0] == "sharded":
                _, name, argv, futures = entry
                shard_runs = [f.result() for f in futures]
                done, sibling_skips, wall_s = merge_shard_results(name, argv, shard_runs, timing)
                batch_results = [(name, argv, done, sibling_skips, wall_s, 0, len(shard_runs))]
            else:
                batch_results = []
                for suite, argv, done, wall_s, retries in entry[1].result():
                    result = (suite, argv, done, (), wall_s, retries, 1)
                    if suite in plan:
                        completed[suite] = result
                    else:
                        # An unrecovered batch failure is reported before its member suites.
                        batch_results.append(result)
                batch_results.append(completed.pop(name))
            for name, argv, done, sibling_skips, wall_s, retries, shards in batch_results:
                if sink is not None:
                    outcome = "fail" if done.returncode != 0 else ("flake" if retries > 0 else "pass")
                    sink.append({
                        "name": name,
                        "wall_s": round(max(0.0, wall_s), 3),
                        "outcome": outcome,
                        "retries": retries,
                        "shards": shards,
                    })
                print(f"{'ok  ' if done.returncode == 0 else 'FAIL'} {name}", flush=True)
                if done.returncode != 0:
                    if sibling_skips:
                        print("\n".join(sibling_skips), flush=True)
                    print((done.stdout + done.stderr)[-OUTPUT_TAIL:], flush=True)
                    failed.append(name)
                elif is_pytest(argv):
                    lines = done.stdout.strip().splitlines()
                    report = [line for line in lines[:-1] if line.startswith("SKIPPED ")] + lines[-1:]
                    if report:
                        print("\n".join(report), flush=True)
    return failed


def select_commands(commands, base, *, full=False):
    """Return (kept, lane, fallback_reason) for this run, printing selection reasons when narrowed."""
    if full or base is None or os.environ.get(FULL_ENV):
        return commands, "full", None
    pick = impact.selection_for(base)
    matched = [c for c in commands if impact.chosen(c[0], pick)]
    kept = matched or commands
    print(f"selected {len(kept)} of {len(commands)} suites", flush=True)
    for line in pick["why"]:
        print(f"  {line}", flush=True)
    fallback = pick.get("fallback")
    if pick.get("all") or fallback:
        reason = fallback["reason"] if isinstance(fallback, dict) and fallback.get("reason") else (
            "; ".join(pick.get("why", ())) or "fallback")
        return kept, "full-fallback", reason
    if commands and not matched:
        return kept, "full-fallback", impact.REASON_EMPTY_SELECTION
    return kept, "impacted", None


def narrow(commands, base):
    """The commands `base`'s diff selects, with the reasons printed. No base, or a full land: all of them."""
    kept, _, _ = select_commands(commands, base)
    return kept


def telemetry_path():
    override = os.environ.get(TELEMETRY_ENV)
    if override is not None:
        return pathlib.Path(override) if override else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return pathlib.Path.home() / ".agent-timelog" / TELEMETRY_NAME


def _repo_metadata():
    try:
        repo = repo_name(str(ROOT))
    except (OSError, subprocess.SubprocessError):
        repo = ROOT.name
    try:
        branch = git_out(str(ROOT), "rev-parse", "--abbrev-ref", "HEAD") or "HEAD"
    except (OSError, subprocess.SubprocessError):
        branch = "HEAD"
    return repo, branch


def write_telemetry(record):
    """Append one structured JSONL test-run record; fail open with a stderr warning."""
    path = telemetry_path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
    except (OSError, TypeError, ValueError) as error:
        print(f"run_suites: telemetry write failed ({path}): {error}", file=sys.stderr)


def testsched_suite(workers):
    return impact.TESTSCHED, [sys.executable, *PYTEST_COMMAND, "testsched/tests", *PYTEST_OPTIONS,
                              "-n", str(workers)]


def main(argv=()):
    global _active_telemetry
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", help="run only what this ref's diff selects")
    ap.add_argument("--full", action="store_true", help="every suite, testsched's included")
    ap.add_argument("--completion-file", type=pathlib.Path, help="write the completed full run's exit status here")
    args = ap.parse_args(list(argv))
    if args.completion_file and not args.full:
        ap.error("--completion-file requires --full")
    claim, workers = runner.claim_workers("land", "run_suites", cpu=MAX_WORKERS, ram_per_worker=RAM_PER_WORKER)
    run_started = time.perf_counter()
    suite_records = []
    previous_sink = _active_telemetry
    _active_telemetry = suite_records
    completed = False
    try:
        all_commands = suites()
        commands, lane, fallback_reason = select_commands(all_commands, None if args.full else args.base, full=args.full)
        print(f"{len(commands)} suites on {workers} workers", flush=True)
        failed = run_land_batches(commands, workers)
        if args.full:      # after the rest: it fills every worker on its own
            if not commands:
                print("FAIL no standalone suites discovered", flush=True)
                failed.append("suite discovery")
            failed += run_all([testsched_suite(workers)], 1)
        completed = True
    finally:
        _active_telemetry = previous_sink
        if claim:
            claim.release()
        try:
            land_run.sweep_orphaned_suite_files()
        except OSError:
            pass
    if completed:
        repo, branch = _repo_metadata()
        extra = 1 if args.full else 0
        write_telemetry({
            "ts": datetime.now(timezone.utc).strftime(TELEMETRY_TIME_FORMAT),
            "repo": repo,
            "branch": branch,
            "base": args.base,
            "lane": lane,
            "fallback_reason": fallback_reason,
            "suites_run": len(commands) + extra,
            "suites_total": len(all_commands) + extra,
            "passed": not failed,
            "total_wall_s": round(max(0.0, time.perf_counter() - run_started), 3),
            "suites": suite_records,
        })
    status = 1 if failed else 0
    print(f"{len(failed)} suite(s) failed" if failed else "all suites passed", flush=True)
    if args.completion_file:
        # The path is specific to this invocation and isn't passed to child suites.
        with args.completion_file.open("x", encoding="ascii") as marker:
            marker.write(str(status))
        # Diagnostic for #1486: the nightly saw marker 0 yet process exit 1; this line shows what Python meant to exit with.
        print(f"run_suites: returning exit {status}, marker {status}", flush=True)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
