"""Resolve the ledger store for both CLI entry points."""
import contextlib
import json
import os
import subprocess
from pathlib import Path

from .conductor_registry import Fail
from .git_metadata import discover_common_dir


def user_config_path(home):
    return home / ".flowstate" / "config.json"


def read_user_config(home):
    config = user_config_path(home)
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as err:
        raise Fail(f"invalid JSON in Flowstate config {config}: {err}", 1) from err
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read Flowstate config {config}: {err}", 1) from err
    if not isinstance(data, dict):
        raise Fail(f"top-level JSON value must be an object in Flowstate config {config}", 2)
    return data


def configured_store(home):
    data = read_user_config(home)
    if "store" not in data:
        return None
    value = data["store"]
    if value == "repo":
        return value
    if isinstance(value, str):
        if value == "~" or value.startswith(("~/", "~\\")):
            return home / value[2:].lstrip("/\\")
        if Path(value).is_absolute():
            return Path(value)
    config = user_config_path(home)
    raise Fail(f"store in {config} must be 'repo', an absolute path on this OS, or a ~/ path", 2)


def git_common_dir(cwd=None):
    try:
        result = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                cwd=cwd, capture_output=True, encoding="utf-8",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as err:
        raise Fail(f"store 'repo' needs Git: {err}", 2) from err
    if result.returncode or not result.stdout.strip():
        raise Fail("store 'repo' cannot resolve a store outside a Git repository", 2)
    return Path(result.stdout.strip())


def repo_root(cwd=None):
    return git_common_dir(cwd).parent


def project_identity(path=None):
    """One name per project: its Git common directory, so every linked worktree gives the same one."""
    return os.path.normcase(str(git_common_dir(path).resolve()))


def shared_store_dir():
    """The one store every repo shares, or None when store 'repo' gives each repo its own.

    Env, then config, then the home default: the only place that order lives.
    """
    override = os.environ.get("FLOWSTATE_DIR") or os.environ.get("AGENT_CONDUCTOR_DIR")
    if override:
        return Path(override)
    home = Path(os.path.expanduser("~"))
    setting = configured_store(home)
    if setting == "repo":
        return None
    return setting or home / ".agent-conductor"


def store_dir(*, create=False, cwd=None):
    path = shared_store_dir()
    in_repo = path is None
    if in_repo:
        try:
            path = discover_common_dir(cwd).parent / ".flowstate"
        except (OSError, RuntimeError, ValueError):
            raise Fail("store 'repo' cannot resolve a store outside a Git repository", 2) from None
    if create:
        try:
            path.mkdir(parents=True, exist_ok=True)
            if in_repo:
                with contextlib.suppress(FileExistsError), (path / ".gitignore").open("x", encoding="utf-8") as ignore:
                    ignore.write("*\n")
        except OSError as err:
            raise Fail(f"cannot initialize ledger store {path}: {err}", 1) from err
    return path
