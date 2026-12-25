"""Configure the user entry points without running a scheduler or an installed alias."""

import os
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory

from install_gitignore import excludes_value, note_existing
from install_python import stable_python
from install_transaction import Change, read_file, registry_state

BROWSER_TIMEOUT_MS = "900000"  # Existing agent-browser idle timeout.
BROWSER_TIMEOUT = "AGENT_BROWSER_IDLE_TIMEOUT_MS"
PROFILE_START = "# >>> Flowstate >>>"
PROFILE_END = "# <<< Flowstate <<<"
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


def git_config(plan, home, repo, git_dir, isolated):
    configured = os.environ.get("GIT_CONFIG_GLOBAL")
    config = Path(configured).absolute() if configured and not isolated else home / ".gitconfig"
    if isolated and configured and Path(configured).absolute().is_relative_to(home):
        config = Path(configured).absolute()
    current = read_file(config) or b""
    with TemporaryDirectory(prefix="flowstate-git-") as scratch:
        staged = Path(scratch) / "config"
        staged.write_bytes(current)
        for key, value in git_values(repo, git_dir).items():
            subprocess.run(["git", "config", "--file", str(staged), "--replace-all", key, value],
                           capture_output=True, check=True)
        ours = home / ".flowstate/gitignore"
        existing = excludes_value(staged, home, os.environ)
        if not existing:
            subprocess.run(["git", "config", "--file", str(staged), "core.excludesFile", ours.as_posix()],
                           capture_output=True, check=True)
        elif existing != (repo / "git/ignore").as_posix():  # the earlier installer's value is ours too
            note_existing(ours, existing)
        plan.file("gitconf", config, staged.read_bytes())


def login_profile(home, shell):
    name = Path(shell).name
    if name == "zsh":
        return home / ".zprofile"
    if name == "bash":
        for candidate in (home / ".bash_profile", home / ".bash_login"):
            if candidate.is_file() and os.access(candidate, os.R_OK):
                return candidate
    return home / ".profile"


def launch_environment(plan, home, repo, isolated):
    bin_dir = repo / "bin"
    if os.name == "nt":
        if isolated:
            literal = str(bin_dir).replace("'", "''")
            plan.file("path", home / ".flowstate/env.ps1", (
                f"$env:Path = '{literal};' + $env:Path\n$env:{BROWSER_TIMEOUT} = '{BROWSER_TIMEOUT_MS}'\n"
            ).encode("utf-8-sig"))
        else:
            windows_environment(plan, bin_dir)
        return
    path = login_profile(home, os.environ.get("SHELL", ""))
    current = (read_file(path) or b"").decode("utf-8")
    block = (f"{PROFILE_START}\nexport PATH={shlex.quote(str(bin_dir))}:\"$PATH\"\n"
             f"export {BROWSER_TIMEOUT}={BROWSER_TIMEOUT_MS}\n{PROFILE_END}\n")
    pattern = rf"(?ms)^{re.escape(PROFILE_START)}\n.*?^{re.escape(PROFILE_END)}\n?"
    matches = list(re.finditer(pattern, current))
    starts, ends = current.count(PROFILE_START), current.count(PROFILE_END)
    if starts != len(matches) or ends != len(matches) or len(matches) > 1:
        raise ValueError(f"malformed Flowstate block: {path}")
    wanted = re.sub(pattern, lambda _: block, current) if matches else current + (
        "\n" if current and not current.endswith("\n") else ""
    ) + block
    plan.file("path", path, wanted.encode("utf-8"))


def windows_environment(plan, bin_dir):
    import winreg

    previous = registry_state("Path")
    value, kind = previous or ["", winreg.REG_EXPAND_SZ]
    entries = value.split(";") if value else []
    if not any(Path(entry) == bin_dir for entry in entries if entry):
        entries.append(str(bin_dir))
    plan.add("path", Change("registry", "Path", previous, [";".join(entries), kind]))
    previous = registry_state(BROWSER_TIMEOUT)
    plan.add("userenv", Change("registry", BROWSER_TIMEOUT, previous, [BROWSER_TIMEOUT_MS, winreg.REG_SZ]))
