"""CLI integration fixture. Keep cwd, home, configuration and all writes per test."""
from collections import namedtuple
import contextlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from unittest.mock import patch

import pytest


SCRIPT = Path(__file__).resolve().with_name("agent_storage.py")
TEMP_KEYS = ("TMP", "TEMP", "TMPDIR", "AGENT_SCRATCH")
GIB = 1024**3
NORMAL = 150 * GIB
TOTAL = 200 * GIB
COMMAND_NOT_FOUND = 127  # Conventional shell status for a missing executable.
CHILD_TIMEOUT_SECONDS = 10  # Bound a stalled stream probe on slower CI hosts.
DiskUsage = namedtuple("DiskUsage", "total used free")
MARKER_CHILD = "from pathlib import Path; Path('ran').write_bytes(b'child ran')"
CLI_WRAPPER = """
import json, os, sys
from pathlib import Path
from unittest.mock import patch
sys.argv.pop(0)
free = json.loads(sys.argv.pop(0))
sys.path.insert(0, os.path.dirname(sys.argv[0]))
from agent_storage_fixture import disk_usage, invoke_script
readings = {Path(key): value for key, value in free.items()}
with patch("shutil.disk_usage", lambda path: disk_usage(readings, path)):
    sys.exit(invoke_script())
"""
UNAVAILABLE = re.compile(
    r"command unavailable|invalid choice|(?:unknown|unsupported|unrecognized|invalid) (?:sub)?command"
    r"|unrecognized arguments?"
    r"|(?:command|subcommand) (?:not found|is required)", re.I)
DELETE_ADVICE = re.compile(
    r"\b(?<!not )(?:safe(?:ly)?[\s_-]+(?:to[\s_-]+)?(?:delete|remove|purge)|(?:deletion|removal) is safe"
    r"|(?:can|may) be (?:deleted|removed)|deletable|safe[\s_-]+for[\s_-]+(?:deletion|removal))\b", re.I)


def disk_usage(readings, path):
    free = readings[Path(path)]
    if free is None:
        raise PermissionError("volume unavailable")
    return DiskUsage(TOTAL, TOTAL - free, free)


def explanation(stderr):
    # Ignore usage text and wrapped argument lists wherever the parser puts them.
    return re.sub(r"(?im)^[ \t]*usage:.*(?:\n[ \t]+.*)*", "", stderr).strip()


def check_review(result):
    assert not DELETE_ADVICE.search(result.stderr), result.stderr
    assert not DELETE_ADVICE.search(result.stdout), result.stdout
    if result.returncode:
        return
    report = json.loads(result.stdout)
    assert set(report) == {"outcomes", "manual_review", "protected"}
    assert isinstance(report["outcomes"], dict)
    assert isinstance(report["manual_review"], list) and isinstance(report["protected"], list)
    entries = report["manual_review"] + report["protected"]
    assert all(set(item) == {"path", "reason"} for item in entries)


def invoke_script():
    if not SCRIPT.is_file():
        print(f"command unavailable: {SCRIPT.name}", file=sys.stderr)
        return COMMAND_NOT_FOUND
    try:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    except SystemExit as exc:
        return 0 if exc.code is None else exc.code
    return 0


class Storage:
    def __init__(self, base):
        self.base = base
        self.home, self.root = base / "home", base / "scratch"
        self.config = self.home / ".flowstate" / "config.json"
        self.report = self.home / ".agent-jobs" / "worktree-sweep.json"
        self.config.parent.mkdir(parents=True)
        self.report.parent.mkdir()
        self.root.mkdir()
        self.configure(scratch_root=str(self.root))
        self.free = {self.home: NORMAL, self.root: NORMAL}

    def configure(self, **settings):
        data = {"agent_storage": settings, "unrelated": True}
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def disk_usage(self, path):
        return disk_usage(self.free, path)

    def snapshot(self):
        return {p: p.stat().st_mtime_ns for p in self.base.rglob("*")}

    def cli(self, *args):
        argv = [str(SCRIPT), *map(str, args)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch.object(sys, "argv", argv), patch("shutil.disk_usage", self.disk_usage):
            code = invoke_script()
        result = subprocess.CompletedProcess(argv, code, out.getvalue(), err.getvalue())
        if args[2 if args[0] == "--config" else 0] == "review":
            check_review(result)
        return result

    def piped_run(self, child):
        readings = json.dumps({str(key): value for key, value in self.free.items()})
        command = [sys.executable, "-I", "-B", "-c", CLI_WRAPPER, readings, str(SCRIPT),
                   "run", "render", "--", sys.executable, "-B", "-c", child]
        return subprocess.run(command, capture_output=True, encoding="utf-8", timeout=CHILD_TIMEOUT_SECONDS)

    def success(self, *args):
        result = self.cli(*args)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def rejected(self, pattern, *args):
        result = self.cli(*args)
        assert result.returncode != 0
        assert result.stdout == ""
        assert "Traceback" not in result.stderr
        assert not UNAVAILABLE.search(result.stderr), result.stderr
        assert re.search(pattern, explanation(result.stderr), re.I), result.stderr


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    case = Storage(tmp_path.resolve())
    monkeypatch.chdir(case.base)
    monkeypatch.setattr("tempfile.tempdir", str(case.base))
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    env = {key: os.environ[key] for key in ("SYSTEMROOT", "PATH", "COMSPEC") if key in os.environ}
    env.update(HOME=str(case.home), USERPROFILE=str(case.home), PYTHONUTF8="1")
    env.update(dict.fromkeys(TEMP_KEYS, str(case.base)))
    with patch.dict(os.environ, env, clear=True):
        yield case
