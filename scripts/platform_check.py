"""Run the Flowstate platform CI lanes with no access to user configuration or Git remotes."""

import argparse
from collections import Counter
from functools import partial
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import run_suites
from platform_ci import evidence, smoke

ROOT = Path(__file__).resolve().parents[1]
COMMAND_TIMEOUT = 60
FULL_TIMEOUT = 5400  # Hosted Windows had suites left at 2400 s (2026-12-25).
OS_ENV = (
    "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PROGRAMW6432", "COMMONPROGRAMFILES", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "USER", "USERNAME",
)


def tools():
    names = ["git", "node", *(("powershell.exe", "cmd.exe") if os.name == "nt" else ("pwsh",))]
    paths = {name: shutil.which(name) for name in names}
    missing = [name for name, path in paths.items() if not path]
    if missing:
        raise ValueError(f"missing required tools: {', '.join(missing)}")
    paths["bash"] = run_suites.git_bash()
    paths["python"] = sys.executable
    return paths


def isolated_env(root, paths, browser_cache):
    env = {key: os.environ[key] for key in OS_ENV if key in os.environ}
    home = root / "home with spaces"
    for name, child in {"HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": home / "xdg-config",
                        "XDG_STATE_HOME": home / "xdg-state", "XDG_CACHE_HOME": home / "xdg-cache",
                        "APPDATA": home / "roaming", "LOCALAPPDATA": home / "local",
                        "TMPDIR": root / "tmp", "TMP": root / "tmp", "TEMP": root / "tmp"}.items():
        child.mkdir(exist_ok=True, parents=True)
        env[name] = str(child)
    system_dirs = ([Path(env["SYSTEMROOT"]) / "System32", Path(env["SYSTEMROOT"])] if os.name == "nt"
                   else [Path("/usr/bin"), Path("/bin"), Path("/usr/sbin"), Path("/sbin")])
    # The job's Python comes first: git's folder is /usr/bin on Linux and macOS, where a system "python" has none
    # of the test packages.
    tool_dirs = (Path(paths[name]).parent for name in sorted(paths, key=lambda name: name != "python"))
    bins = dict.fromkeys([*tool_dirs, *system_dirs])
    env.update(PATH=os.pathsep.join(map(str, bins)), SHELL=paths["bash"], PYTHONUTF8="1",
               PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
               GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="Flowstate CI", GIT_COMMITTER_NAME="Flowstate CI",
               GIT_AUTHOR_EMAIL="platform-ci@example.test", GIT_COMMITTER_EMAIL="platform-ci@example.test",
               AGENT_LAND_HOME=str(home / ".agent-land"), AGENT_TIMELOG=str(home / "lands.jsonl"),
               LOADGATE_HOME=str(home / ".loadgate"), LOADGATE="off", PLAYWRIGHT_BROWSERS_PATH=str(browser_cache))
    if os.name == "nt":
        # The installer's nested wake worktree can exceed MAX_PATH even in the job temp directory.
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.longpaths", GIT_CONFIG_VALUE_0="true")
    return home, env


def invoke(env, log, *argv, cwd=ROOT, expect=0, stdin=None, path_prefix=None, queued_land=False, full=False,
           extra_env=None):
    child = {**env, **(extra_env or {})}
    if path_prefix:
        child["PATH"] = os.pathsep.join((str(path_prefix), child["PATH"]))
    if queued_land:
        child.pop("LOADGATE", None)
    if full:
        child[evidence.REPORT_DIR] = str(log.parent / "suites")
    with log.open("a", encoding="utf-8") as stream:
        stream.write(f"$ {shlex.join(argv)} (cwd {cwd})\n")
        try:
            result = subprocess.run(argv, cwd=cwd, env=child, input=stdin, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace",
                                    timeout=FULL_TIMEOUT if full else COMMAND_TIMEOUT)
        except subprocess.TimeoutExpired as error:
            for output in (error.stdout, error.stderr):
                if output:
                    stream.write(output.decode("utf-8", errors="replace") if isinstance(output, bytes) else output)
            raise
        stream.write(f"{result.stdout}\n{result.stderr}\n[exit {result.returncode}]\n")
    output = result.stdout + result.stderr
    if result.returncode != expect:
        raise ValueError(f"{argv[0]} exited {result.returncode}, expected {expect}. See {log}")
    return output


def browser_cache():
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured:
        return Path(configured).absolute()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright"


def provision(run, paths):
    for name in ("python", "git", "bash", "node"):
        run(paths[name], "--version")
    if os.name == "nt":
        run(paths["powershell.exe"], "-NoProfile", "-NonInteractive", "-Command",
            "$PSVersionTable.PSVersion.ToString(); Get-Command Get-NetFirewallRule -ErrorAction Stop")
    else:
        run(paths["pwsh"], "-NoProfile", "-NonInteractive", "-Command",
            "if ($PSVersionTable.PSVersion.Major -lt 7) { exit 1 }; $PSVersionTable.PSVersion.ToString()")
    run(sys.executable, "-c", "import pytest, xdist, psutil, PIL, yaml; "
        "from playwright.sync_api import sync_playwright; "
        "p = sync_playwright().start(); b = p.chromium.launch(); b.close(); p.stop()")


def full_suite(run, reports, summary):
    inventory = [*run_suites.suites(), run_suites.testsched_suite(1)]
    names = [name for name, _ in inventory]
    absent = evidence.REQUIRED_SUITES.difference(names)
    if absent or len(names) != len(set(names)):
        raise ValueError(f"missing or duplicate required suite inventory: {sorted(absent)}")
    errors, rows = [], []
    try:
        run(sys.executable, "scripts/run_suites.py", "--full", full=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        errors.append(str(error))
    for name, argv in inventory:
        try:
            rows.extend(evidence.read_suite(reports / "suites", name, run_suites.is_pytest(argv)))
        except (OSError, ValueError, SyntaxError) as error:
            errors.append(str(error))
    summary.update(suite_count=len(names), outcomes=dict(Counter(row["outcome"] for row in rows)), tests=rows)
    evidence.verify_skips(rows, sys.platform)
    if errors:
        raise ValueError("\n".join(errors))


def run_lane(root, reports, paths, cache, lane, summary):
    home, env = isolated_env(root, paths, cache)
    run = partial(invoke, env, reports / f"{lane}.log")
    if lane == "provision":
        provision(run, paths)
        summary["source_sha"] = smoke.sha(run, ROOT, "HEAD")
    elif lane == "smoke":
        repo, origin = smoke.seed_checkout(run, ROOT, home, root)
        summary["guard"] = smoke.check_install(run, repo, home)
        summary["land"] = smoke.exercise_land(run, repo, origin, root, home)
        smoke.check_uninstall(run, repo, home)
    else:
        full_suite(run, reports, summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report_dir", type=Path, help="new directory for logs and results")
    parser.add_argument("--lane", choices=("all", "smoke", "full"), default="all")
    args = parser.parse_args(argv)
    reports = args.report_dir.resolve()
    reports.mkdir(parents=True)
    summary = {"os": platform.platform(), "backend": "junction" if os.name == "nt" else "symlink", "lanes": {},
               "deferred": {"native scheduler integration": "scheduler units B, E and F are outside Scope A"}}
    lanes = ("smoke", "full") if args.lane == "all" else (args.lane,)
    try:
        cache, paths = browser_cache(), tools()
        # Windows keeps a straggler's folder open. A scratch tree left on a runner must not replace the lane results.
        with TemporaryDirectory(prefix="flowstate-ci-", ignore_cleanup_errors=True) as scratch:
            for lane in ("provision", *lanes):
                try:
                    run_lane(Path(scratch, lane).resolve(), reports, paths, cache, lane, summary)
                    summary["lanes"][lane] = "passed"
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    summary["lanes"][lane] = str(error)
                    if lane == "provision":
                        break
    except (OSError, ValueError) as error:
        summary["lanes"]["provision"] = str(error)
    finally:
        (reports / "result.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    for lane, result in summary["lanes"].items():
        print(f"{lane}: {result}")
    return int(any(summary["lanes"].get(lane) != "passed" for lane in ("provision", *lanes)))


if __name__ == "__main__":
    sys.exit(main())
