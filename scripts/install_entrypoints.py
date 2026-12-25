"""Configure the user entry points without running a scheduler or an installed alias."""

import os
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory

from install_gitignore import excludes_value, note_existing
from install_python import stable_python
from install_transaction import Change, own_file, read_file, registry_state

BROWSER_TIMEOUT_MS = "900000"  # Existing agent-browser idle timeout.
BROWSER_TIMEOUT = "AGENT_BROWSER_IDLE_TIMEOUT_MS"
PROFILE_START = "# >>> Flowstate >>>"
PROFILE_END = "# <<< Flowstate <<<"
PROFILE_BLOCK = re.compile(rf"(?ms)^{re.escape(PROFILE_START)}\n.*?^{re.escape(PROFILE_END)}\n?")
LOGIN_PROFILES = (".zprofile", ".bash_profile", ".bash_login", ".profile")
WINDOWS_PROFILE = ".flowstate/env.ps1"
REG_SZ, REG_EXPAND_SZ = 1, 2  # winreg's numbers, so a plan can be made on any system.
GIT_KEYS = ("core.hooksPath", "core.excludesFile", "alias.land", "alias.timelog", "alias.work")
ALIAS_MARK = "main:scripts/"  # Every alias an install has ever written runs a script from main.
JOB_HEADER = re.compile(r'^\s*Name = "([^"]+)"; Owner = "([^"]+)"; Group = "([^"]+)"', re.M)


def default_jobs(catalog):
    return [
        name for name, owner, group in JOB_HEADER.findall(catalog)
        if owner in {"agent-config", "flowstate"} and group == "This machine"
    ]


def alias(git_dir, script, runner, *, fallback=None):
    source = f"git --git-dir={shlex.quote(git_dir.as_posix())} show"
    # Git invokes aliases through sh on every host. A private temp directory
    # also lets Windows PowerShell see the original .ps1 extension.
    command = (
        '!f() ( t=$(mktemp -d) || exit; trap \'rm -f -- "$script"; rmdir -- "$t"\' EXIT; '
        f'script="$t/{script}"; '
    )
    run = f'{runner} "$script" "$@"'
    if fallback:
        old_script, old_runner = fallback
        return (f'{command}if {source} main:scripts/{script} > "$script" 2>/dev/null; then {run}; '
                f'else rm -f -- "$script"; script="$t/{old_script}"; {source} main:scripts/{old_script} > "$script" '
                f'&& {old_runner} "$script" "$@"; fi ); f')
    return f'{command}{source} main:scripts/{script} > "$script" && {run} ); f'


def git_values(repo, git_dir):
    python = shlex.quote(stable_python().as_posix())
    work_fallback = ("work.ps1", "powershell -NoProfile -ExecutionPolicy Bypass -File")
    values = {
        "core.hooksPath": (repo / "git-hooks").as_posix(),
        "alias.land": alias(git_dir, "git-land.sh", "env -u GIT_DIR -u GIT_WORK_TREE -u GIT_PREFIX bash"),
        "alias.timelog": alias(git_dir, "timelog.py", python),
    }
    portable_work = subprocess.run(
        ["git", f"--git-dir={git_dir}", "cat-file", "-e", "main:scripts/work.py"],
        capture_output=True,
    ).returncode == 0
    if os.name == "nt" or portable_work:
        values["alias.work"] = alias(git_dir, "work.py", python, fallback=work_fallback if os.name == "nt" else None)
    else:
        print("DEFERRED alias.work requires the portable work board")
    return values


def git_config_path(home, isolated):
    configured = os.environ.get("GIT_CONFIG_GLOBAL")
    if configured and (not isolated or Path(configured).absolute().is_relative_to(home)):
        return Path(configured).absolute()
    return home / ".gitconfig"


def is_ours(key, value, home, roots):
    """Whether an install wrote this Git value, from any place its checkout has lived."""
    if key.startswith("alias."):
        return ALIAS_MARK in value
    if key == "core.hooksPath":
        paths = [root / "git-hooks" for root in roots]
    else:
        paths = [home / ".flowstate/gitignore", *(root / "git/ignore" for root in roots)]
    return Path(value).expanduser() in paths


def git_file(path, *args):
    return subprocess.run(["git", "config", "--file", str(path), *args],
                          capture_output=True, text=True, encoding="utf-8")


def sync_git(plan, config, home, roots, wanted):
    """Set each wanted value and drop the others an install wrote. A value of the user's own always stays."""
    current = read_file(config) or b""
    with TemporaryDirectory(prefix="flowstate-git-") as scratch:
        staged = Path(scratch) / "config"
        staged.write_bytes(current)
        for key in GIT_KEYS:
            values = git_file(config, "--includes", "--null", "--get-all", key).stdout.split("\0")[:-1]
            own = [value for value in values if not is_ours(key, value, home, roots)]
            if own and key in wanted:
                print(f"KEPT git {key} is your own: {own[0]}. For Flowstate's, run "
                      f"'git config --global --unset-all {key}' and install again")
            elif key in wanted:
                git_file(staged, "--replace-all", key, wanted[key]).check_returncode()
            elif values and not own:
                git_file(staged, "--unset-all", key)
        plan.file("gitconf", config, staged.read_bytes() or None)


def excludes_wanted(config, home, roots):
    """Flowstate's global ignore file, unless the user already has one."""
    key, ours = "core.excludesFile", home / ".flowstate/gitignore"
    existing = excludes_value(config, home, os.environ)
    if existing and not is_ours(key, existing, home, roots):
        note_existing(ours, existing)
        return {}
    return {key: existing or ours.as_posix()}


def git_config(plan, home, repo, git_dir, isolated, roots, hooks=True):
    """Point Git at the checkout. Without `hooks`, every repository keeps its own hooks folder."""
    config, wanted = git_config_path(home, isolated), git_values(repo, git_dir)
    if not hooks:
        del wanted["core.hooksPath"]
    sync_git(plan, config, home, roots, {**wanted, **excludes_wanted(config, home, roots)})


def login_profile(home, shell):
    name = Path(shell).name
    if name == "zsh":
        return home / ".zprofile"
    if name == "bash":
        for candidate in (home / ".bash_profile", home / ".bash_login"):
            if candidate.is_file() and os.access(candidate, os.R_OK):
                return candidate
    return home / ".profile"


def profile_block(bin_dir):
    return (f"{PROFILE_START}\nexport PATH={shlex.quote(str(bin_dir))}:\"$PATH\"\n"
            f"export {BROWSER_TIMEOUT}={BROWSER_TIMEOUT_MS}\n{PROFILE_END}\n")


def plan_block(plan, path, block):
    """Put our block in a login profile, or take it out when `block` is empty."""
    current = (read_file(path) or b"").decode("utf-8")
    found = len(PROFILE_BLOCK.findall(current))
    if found > 1 or current.count(PROFILE_START) != found or current.count(PROFILE_END) != found:
        raise ValueError(f"malformed Flowstate block: {path}")
    if found:
        wanted = PROFILE_BLOCK.sub(lambda _: block, current)
    else:
        wanted = current + ("\n" if current and not current.endswith("\n") else "") + block
    plan.file("path", path, wanted.encode("utf-8") or None)


def launch_environment(plan, home, repo, isolated):
    bin_dir = repo / "bin"
    if os.name != "nt":
        plan_block(plan, login_profile(home, os.environ.get("SHELL", "")), profile_block(bin_dir))
    elif isolated:
        literal = str(bin_dir).replace("'", "''")
        plan.file("path", home / WINDOWS_PROFILE, (
            f"$env:Path = '{literal};' + $env:Path\n$env:{BROWSER_TIMEOUT} = '{BROWSER_TIMEOUT_MS}'\n"
        ).encode("utf-8-sig"))
    else:
        windows_environment(plan, bin_dir, registry_state)


def windows_environment(plan, bin_dir, state):
    previous = state("Path")
    value, kind = previous or ["", REG_EXPAND_SZ]
    entries = value.split(";") if value else []
    if not any(Path(entry) == bin_dir for entry in entries if entry):
        entries.append(str(bin_dir))
    plan.add("path", Change("registry", "Path", previous, [";".join(entries), kind]))
    previous = state(BROWSER_TIMEOUT)
    plan.add("userenv", Change("registry", BROWSER_TIMEOUT, previous, previous or [BROWSER_TIMEOUT_MS, REG_SZ]))


def remove_windows_environment(plan, roots, state):
    previous, bins = state("Path"), [root / "bin" for root in roots]
    if previous:
        entries = [entry for entry in previous[0].split(";") if not entry or Path(entry) not in bins]
        plan.add("path", Change("registry", "Path", previous,
                                [";".join(entries), previous[1]] if any(entries) else None))
    previous = state(BROWSER_TIMEOUT)
    if previous and previous[0] == BROWSER_TIMEOUT_MS:
        plan.add("userenv", Change("registry", BROWSER_TIMEOUT, previous, None))


def remove_environment(plan, home, roots, isolated):
    plan.file("path", home / WINDOWS_PROFILE, None)
    for name in LOGIN_PROFILES:  # The shell may have changed since the install.
        if PROFILE_START.encode("utf-8") in (own_file(home / name) or b""):
            plan_block(plan, home / name, "")
    if os.name == "nt" and not isolated:
        remove_windows_environment(plan, roots, registry_state)
