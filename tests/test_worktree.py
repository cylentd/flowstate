"""Feature worktrees: the tools and the ledger resolve from a linked worktree that has no .claude folder.

A project install may leave .claude/ uncommitted, so a worktree made from origin/main lacks it. The Lead
passes absolute tool paths, and store 'repo' resolves through the Git common directory.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import CHECKOUT, CLI, TOOLS, sh

LEAD = CHECKOUT / ".claude" / "skills" / "lead" / "SKILL.md"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows keeps a folder a process sits in")


def run(cwd, env, script, *args):
    return subprocess.run([sys.executable, str(script), *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


@pytest.fixture()
def worktree(project):
    """A linked worktree at .claude/worktrees/feat on a new branch from origin/main.

    The template's origin is the relative path ../origin.git, which Git reads against the working
    directory; a real origin is a URL, so the fixture makes it absolute first.
    """
    work, env = project
    sh(work, env, "git", "remote", "set-url", "origin", (work.parent / "origin.git").as_posix())
    tree = work / ".claude" / "worktrees" / "feat"
    sh(work, env, "git", "worktree", "add", "-q", str(tree), "-b", "feat", "origin/main")
    return work, tree, env


def test_a_story_lands_from_a_linked_worktree_using_absolute_tool_paths(worktree):
    work, tree, env = worktree
    with open(tree / "wordcount.py", "a", encoding="utf-8") as handle:
        handle.write("\n# worktree change\n")
    sh(tree, env, "git", "commit", "-q", "-am", "Worktree change")
    steps = [("verdict.py", "record", "--verdict", "pass", "--by", "reviewer", "--note", "ok"),
             ("verdict.py", "qa", "--result", "not-runnable", "--by", "qa", "--note", "comment only"),
             ("land.py",)]
    done = [run(tree, env, TOOLS / name, *args) for name, *args in steps]
    assert [d.returncode for d in done] == [0, 0, 0], [d.stdout + d.stderr for d in done]
    assert sh(work, env, "git", "ls-remote", "origin", "refs/heads/main").split()[0] == \
        sh(tree, env, "git", "rev-parse", "HEAD")


def test_store_repo_gives_the_checkout_and_its_worktree_one_ledger(worktree):
    work, tree, env = worktree
    env = {k: v for k, v in env.items() if k != "FLOWSTATE_DIR"}
    config = Path(env["HOME"]) / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"store": "repo"}), encoding="utf-8")
    added = run(work, env, CLI, "add", "--repo", "tiny-cli", "--title", "Shared item")
    brief = run(tree, env, CLI, "brief", "--repo", "tiny-cli")
    assert added.returncode == 0, added.stderr
    assert brief.stdout.strip() == "#1 [queued] Shared item", brief.stderr
    assert run(tree, env, CLI, "store-path").stdout == run(work, env, CLI, "store-path").stdout


# After the land: land-record removes the worktree. Windows will not delete a folder that a running
# process (the Lead's shell, and the CLI it starts) sits in.

@pytest.fixture()
def landed(worktree):
    """A Story landed from its worktree, as Landing steps 1-4 leave it: (work, tree, env, item id, sha)."""
    work, tree, env = worktree
    item = run(work, env, CLI, "add", "--repo", "tiny-cli", "--title", "Feat", "--kind", "story").stdout.strip()
    with open(tree / "wordcount.py", "a", encoding="utf-8") as handle:
        handle.write("\n# worktree change\n")
    sh(tree, env, "git", "commit", "-q", "-am", "Worktree change")
    for name, *args in [("verdict.py", "record", "--verdict", "pass", "--by", "reviewer", "--note", "ok"),
                        ("verdict.py", "qa", "--result", "not-runnable", "--by", "qa", "--note", "comment"),
                        ("land.py",)]:
        sh(tree, env, sys.executable, TOOLS / name, *args)
    return work, tree, env, item, sh(tree, env, "git", "rev-parse", "HEAD")


def registered(work, env):
    listing = sh(work, env, "git", "worktree", "list", "--porcelain")
    return {Path(line.removeprefix("worktree ")).resolve() for line in listing.splitlines()
            if line.startswith("worktree ")}


def ledger_item(work, env, item):
    return next(i for i in json.loads(run(work, env, CLI, "list", "--json").stdout) if str(i["id"]) == item)


def land_record(cwd, env, item, sha, tree):
    return run(cwd, env, CLI, "land-record", item, "--hash", sha, "--note", "feat", "--worktree", tree)


def test_the_lead_returns_to_the_main_checkout_before_land_record():
    step = next(line for line in LEAD.read_text(encoding="utf-8").splitlines() if "land-record <id>" in line)
    assert "`cd <main checkout>`" in step
    assert step.index("`cd <main checkout>`") < step.index("land-record <id>")


@windows_only
def test_land_record_from_the_main_checkout_removes_the_folder_and_the_registration(landed):
    work, tree, env, item, sha = landed
    done = land_record(work, env, item, sha, tree)
    assert done.returncode == 0, done.stderr
    assert not tree.exists()
    assert tree.resolve() not in registered(work, env)
    assert ledger_item(work, env, item)["note"] == f"{sha}: feat"


@windows_only
def test_land_record_from_inside_the_worktree_leaves_the_folder_and_says_delete_later(landed):
    work, tree, env, item, sha = landed
    done = land_record(tree, env, item, sha, tree)
    assert done.returncode == 0, done.stderr
    assert tree.is_dir()
    assert tree.resolve() not in registered(work, env)
    assert ledger_item(work, env, item)["note"] == f"{sha}: feat; delete later: {tree}"


def test_land_record_refuses_a_dirty_worktree_and_keeps_it_registered(landed):
    work, tree, env, item, sha = landed
    (tree / "scratch.txt").write_text("unsaved\n", encoding="utf-8")
    done = land_record(work, env, item, sha, tree)
    assert done.returncode == 1
    assert "ledger unchanged, re-run is safe" in done.stderr
    assert (tree / "scratch.txt").exists()
    assert tree.resolve() in registered(work, env)
    assert ledger_item(work, env, item)["state"] == "queued"
