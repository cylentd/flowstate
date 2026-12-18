"""Repo contract: `.testsched.json` (SPEC 11), shape-checked on load.

Every key but `docs_only` and `test_skip` is required (use null or [] for "none"), so a missing key is a loud error
rather than a silent default. Commands are argv lists, never shell strings. Placeholders: `{base}` (the ref
a branch is measured from), `{sha}`, `{testing_scripts}` (the testing skill's scripts dir).

  command      ["python", "x.py", "{base}"]
  after_land   command | {"argv": [...], "detached": bool} | null
  branch_checks  [command]; the only condition is `docs_only`, read from the base like this key
  quiet        globs; a changed path matching one cannot change what readers see
  dirty_ok     globs of uncommitted paths that do not block a land; "untracked:<glob>" only
               matches untracked files, a glob with no wildcard also matches everything under it
  docs_only    optional: {"paths": globs no test reads, "branch_checks": [command], at least one}.
               A diff only in those paths runs these checks and no test step
  test_skip    optional command, run on the top of the stack. Exit 0 means this diff cannot reach the test
               step, so it has none; any other exit runs it, so a crash costs time, never coverage
"""
import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, replace
from typing import Optional, Tuple

from testsched.gitproc import run_process

FILENAME = ".testsched.json"
PLACEHOLDERS = ("base", "sha", "testing_scripts")
KEYS = ("test", "test_full", "branch_checks", "quiet", "dirty_ok", "pre_build", "build",
        "after_land", "record", "env", "never_cache", "declared")
DOCS_ONLY = "docs_only"     # optional, so a repo or a base that predates it runs everything
TEST_SKIP = "test_skip"     # optional, the same reason
_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
# The files that define or run the land gate. A diff touching one is never quiet, whatever the quiet
# globs say, so changing the gate always needs --yes. `.testing-backlog.json` is not one: its own
# check refuses growth, and fixing a tolerated violation should stay a quiet change.
GATE_FILES = (".testsched.json", ".testing.json", "scripts/land.py", "scripts/land.ps1", "tests/.frozen.json")
# The required keys load_gated takes from the base (it takes optional `docs_only` and `test_skip` too); the rest of a
# branch's config stays its own.
GATED_KEYS = ("test", "test_full", "branch_checks", "quiet", "dirty_ok")


class ConfigError(ValueError):
    """A bad config. `key` names the offending key; the message starts with it."""

    def __init__(self, key, message):
        super().__init__(f"{key}: {message}")
        self.key = key


@dataclass(frozen=True)
class Command:
    argv: Tuple[str, ...]
    detached: bool = False

    def render(self, **values):
        """The argv with placeholders filled; a placeholder without a value raises."""
        def fill(m):
            name = m.group(1)
            if values.get(name) is None:
                raise ConfigError("render", f"no value for placeholder {{{name}}}")
            return str(values[name])
        return [_PLACEHOLDER.sub(fill, a) for a in self.argv]


@dataclass(frozen=True)
class RepoConf:
    test: Command
    test_full: Command
    branch_checks: Tuple[Command, ...]
    quiet: Tuple[str, ...]
    dirty_globs: Tuple[str, ...]
    pre_build: Optional[Command]
    build: Optional[Command]
    after_land: Optional[Command]
    record: Optional[Command]
    env: Tuple[str, ...]
    never_cache: Tuple[str, ...]
    declared: dict
    digest: str
    docs_paths: Tuple[str, ...] = ()
    docs_checks: Tuple[Command, ...] = ()
    test_skip: Optional[Command] = None

    def is_docs_only(self, paths):
        """True when the diff is non-empty, touches no gate file, and every path is a docs path."""
        paths = list(paths)
        return bool(paths) and not set(paths) & set(GATE_FILES) and all(
            any(_match(g, p) for g in self.docs_paths) for p in paths)

    def is_quiet(self, path):
        if path in GATE_FILES:
            return False
        return any(_match(g, path) for g in self.quiet)

    def all_quiet(self, paths):
        """True when the diff is non-empty and every path is quiet (no -Yes needed)."""
        paths = list(paths)
        return bool(paths) and all(self.is_quiet(p) for p in paths)

    def dirty_ok(self, porcelain_line):
        """True when one `git status --porcelain` line is build output the land may ignore."""
        status, path = porcelain_line[:2], porcelain_line[3:]
        for glob in self.dirty_globs:
            only_untracked = glob.startswith("untracked:")
            if only_untracked and status != "??":
                continue
            if _match(glob.removeprefix("untracked:"), path):
                return True
        return False

    def unfinished(self, porcelain_lines):
        """The status lines that block a land: not blank, not ignorable build output."""
        return [ln for ln in porcelain_lines if ln.strip() and not self.dirty_ok(ln)]


def _match(glob, path):
    """`*` and `**` match any run of characters, `/` included (PowerShell -like, as land.ps1 used).
    A glob with no wildcard matches that path and everything under it."""
    if "*" not in glob:
        return path == glob or path.startswith(glob.rstrip("/") + "/")
    pattern = "".join(".*" if c == "*" else re.escape(c) for c in glob)
    return re.fullmatch(pattern, path) is not None


def _strings(key, value, what="list of strings"):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(key, f"must be a {what}")
    return tuple(value)


def _argv(key, value):
    if not isinstance(value, list):
        raise ConfigError(key, f"must be an argv list, not {type(value).__name__} (no shell strings)")
    if not value or not all(isinstance(a, str) for a in value):
        raise ConfigError(key, "argv must be a non-empty list of strings")
    for arg in value:
        for name in _PLACEHOLDER.findall(arg):
            if name not in PLACEHOLDERS:
                raise ConfigError(key, f"unknown placeholder {{{name}}} (known: "
                                  + ", ".join("{%s}" % p for p in PLACEHOLDERS) + ")")
    return tuple(value)


def _command(key, value, extras=()):
    """An argv list, or a dict {"argv", plus the allowed extras}."""
    if not isinstance(value, dict):
        return Command(_argv(key, value))
    unknown = set(value) - {"argv", *extras}
    if "argv" not in value or unknown:
        raise ConfigError(key, "object form takes argv" + "".join(f", {e}" for e in extras)
                          + (f"; unknown {sorted(unknown)}" if unknown else ""))
    detached = value.get("detached", False)
    if not isinstance(detached, bool):
        raise ConfigError(key, "detached must be true or false")
    return Command(_argv(key, value["argv"]), detached)


def _optional(key, value, extras=()):
    return None if value is None else _command(key, value, extras)


def _checks(value):
    if not isinstance(value, list):
        raise ConfigError("branch_checks", "must be a list of commands")
    return tuple(_command("branch_checks", v) for v in value)


def _docs_only(value):
    """(paths, checks) from the optional key; nothing set means nothing is docs only."""
    if value is None:
        return (), ()
    if not isinstance(value, dict) or set(value) != {"paths", "branch_checks"}:
        raise ConfigError(DOCS_ONLY, "must be an object with paths and branch_checks")
    checks = value["branch_checks"]
    if not isinstance(checks, list) or not checks:
        raise ConfigError(DOCS_ONLY, "branch_checks must be a list of at least one command")
    return _strings(DOCS_ONLY, value["paths"], "list of globs"), tuple(_command(DOCS_ONLY, c) for c in checks)


def _declared(value):
    ok = isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, list) and all(isinstance(p, str) for p in v)
        for k, v in value.items())
    if not ok:
        raise ConfigError("declared", "must map a glob to a list of tree paths")
    return {k: tuple(v) for k, v in value.items()}


def parse(data, digest=""):
    """Shape-check a decoded config and return the RepoConf."""
    if not isinstance(data, dict):
        raise ConfigError(FILENAME, "must be a JSON object")
    for key in data:
        if key not in (*KEYS, DOCS_ONLY, TEST_SKIP):
            raise ConfigError(key, "unknown key (known: " + ", ".join((*KEYS, DOCS_ONLY, TEST_SKIP)) + ")")
    for key in KEYS:
        if key not in data:
            raise ConfigError(key, "missing (use null or [] for none)")
    docs_paths, docs_checks = _docs_only(data.get(DOCS_ONLY))
    return RepoConf(
        test=_command("test", data["test"]),
        test_full=_command("test_full", data["test_full"]),
        branch_checks=_checks(data["branch_checks"]),
        quiet=_strings("quiet", data["quiet"], "list of globs"),
        dirty_globs=_strings("dirty_ok", data["dirty_ok"], "list of globs"),
        pre_build=_optional("pre_build", data["pre_build"]),
        build=_optional("build", data["build"]),
        after_land=_optional("after_land", data["after_land"], ("detached",)),
        record=_optional("record", data["record"]),
        env=_strings("env", data["env"], "list of variable names"),
        never_cache=_strings("never_cache", data["never_cache"], "list of globs"),
        declared=_declared(data["declared"]),
        digest=digest,
        docs_paths=docs_paths,
        docs_checks=docs_checks,
        test_skip=_optional(TEST_SKIP, data.get(TEST_SKIP)),
    )


def load(path):
    """Load `.testsched.json` from a file path or a repo directory."""
    if os.path.isdir(path):
        path = os.path.join(path, FILENAME)
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ConfigError(path, f"not valid JSON ({exc})") from exc
    return parse(data, hashlib.sha256(raw).hexdigest())


def load_tree(worktree, fallback):
    """A branch's own config: its worktree's `.testsched.json`, else the `fallback` checkout's. The land
    uses `load_gated`, which overrides the gating keys with the base's."""
    own = os.path.join(str(worktree), FILENAME)
    return load(own if os.path.isfile(own) else str(fallback))


def load_gated(worktree, fallback, base_ref):
    """`load_tree`, but the keys that decide what runs and whether a land needs -Yes (`test`,
    `test_full`, `branch_checks`, `quiet`, `dirty_ok`, `docs_only`, `test_skip`) come from `.testsched.json` as
    committed at `base_ref`, so a branch cannot swap a test for a no-op or make itself quiet. A check the branch
    adds runs after the base's. Only those keys are read, so a key the base file predates is no
    error. No such file at the base (first-time setup): the branch's own config. A malformed one at
    the base raises ConfigError."""
    own = load_tree(worktree, fallback)
    raw = _base_file(worktree, base_ref)
    if raw is None:
        return own
    where = f"{base_ref}:{FILENAME}"
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ConfigError(where, f"not valid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ConfigError(where, "must be a JSON object")
    for key in GATED_KEYS:
        if key not in data:
            raise ConfigError(key, f"missing in {where}")
    checks = _checks(data["branch_checks"])
    added = tuple(c for c in own.branch_checks if c not in checks)
    docs_paths, docs_checks = _docs_only(data.get(DOCS_ONLY))
    return replace(own, test=_command("test", data["test"]), test_full=_command("test_full", data["test_full"]),
                   branch_checks=checks + added, quiet=_strings("quiet", data["quiet"], "list of globs"),
                   dirty_globs=_strings("dirty_ok", data["dirty_ok"], "list of globs"),
                   docs_paths=docs_paths, docs_checks=docs_checks,
                   test_skip=_optional(TEST_SKIP, data.get(TEST_SKIP)))


def _base_file(worktree, base_ref):
    """`.testsched.json` as committed at `base_ref`, or None when the ref has no such file. A ref
    that cannot be read at all is an error, not a missing file."""
    wt = str(worktree)
    tree = run_process(["git", "-C", wt, "ls-tree", base_ref, "--", FILENAME],
                       default=subprocess.run, capture_output=True)
    if tree.returncode != 0:
        raise ConfigError(base_ref, "cannot read the base ref: " + tree.stderr.decode(errors="replace").strip())
    if not tree.stdout.strip():
        return None
    return run_process(["git", "-C", wt, "show", f"{base_ref}:{FILENAME}"],
                       default=subprocess.run, capture_output=True, check=True).stdout
