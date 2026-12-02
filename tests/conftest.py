"""Run the real ledger CLI in a throwaway home and store.

FLOWSTATE_CLI picks the CLI under test (default: this checkout's copy), so the same tests can run
against an older release to show which behaviour is new.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

CHECKOUT = Path(__file__).resolve().parents[1]
DEFAULT_CLI = CHECKOUT / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
CLI = Path(os.environ.get("FLOWSTATE_CLI") or DEFAULT_CLI)
STRIPPED_PREFIXES = ("FLOWSTATE", "AGENT_CONDUCTOR", "T3CODE", "GIT_")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def clean_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith(STRIPPED_PREFIXES)}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONDONTWRITEBYTECODE="1")
    return env


@pytest.fixture()
def home(tmp_path):
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


@pytest.fixture()
def store(tmp_path):
    return tmp_path / "store"


@pytest.fixture()
def cli(home, store, tmp_path):
    """cli(*args, thread=None, private_store=True) runs the ledger CLI and returns the process."""
    def run(*args, thread=None, private_store=True):
        env = clean_env(home)
        if private_store:
            env["FLOWSTATE_DIR"] = str(store)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        return subprocess.run([sys.executable, str(CLI), *map(str, args)], env=env, cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8")
    return run


@pytest.fixture()
def seed(store):
    def write(data):
        store.mkdir(parents=True, exist_ok=True)
        (store / "ledger.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    return write


@pytest.fixture()
def ledger(store):
    return lambda: json.loads((store / "ledger.json").read_text(encoding="utf-8"))


# Throwaway Git repositories with a local bare origin

TOOLS = Path(os.environ.get("FLOWSTATE_TOOLS") or CHECKOUT / ".claude" / "skills" / "flowstate" / "tools")
TINY_CLI = CHECKOUT / "examples" / "tiny-cli"
FIXTURE_IDENTITY = {"GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}


def git_env(root):
    """An isolated home: no user or system Git config, hooks or signing, and a private verdict store."""
    home = root / "home"
    home.mkdir(exist_ok=True)
    (home / ".gitconfig").touch()
    env = clean_env(home)
    env.update(FIXTURE_IDENTITY, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
               FLOWSTATE_LAND_HOME=str(root / "land"), FLOWSTATE_DIR=str(root / "store"))
    return env


def sh(cwd, env, *args):
    done = subprocess.run([*map(str, args)], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, f"{args}: {done.stderr}"
    return done.stdout.strip()


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    """origin.git (bare) and work/ on branch feature, both at one commit of examples/tiny-cli."""
    root = tmp_path_factory.mktemp("template")
    env = git_env(root)
    sh(root, env, "git", "init", "-q", "--bare", "-b", "main", "origin.git")
    work = root / "work"
    shutil.copytree(TINY_CLI, work, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "initial"),
                 ("remote", "add", "origin", "../origin.git"), ("push", "-q", "origin", "main"),
                 ("fetch", "-q", "origin"), ("checkout", "-q", "-b", "feature")):
        sh(work, env, "git", *args)
    return root


@pytest.fixture()
def project(template, tmp_path):
    """A private copy of the template: (work dir, env). Each test changes only its own copy."""
    root = tmp_path / "fixture"
    shutil.copytree(template, root, ignore=shutil.ignore_patterns("home", "land", "store"))
    return root / "work", git_env(root)
