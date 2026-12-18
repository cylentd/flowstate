"""Tests for testsched's build cache (SPEC 10). Run: python -m pytest testsched/tests/test_build.py

Scratch repos only: a bare origin, a seed clone that pushes the sources, and two clones (two worktrees of one
origin). LOADGATE_HOME is a temp dir. The build is a tiny python script run through the real recorder.
"""
import json
import os
import pathlib
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from testsched import build, repoconf  # noqa: E402

GEN = '''import os, pathlib
src = pathlib.Path("src/input.txt").read_text()
data = pathlib.Path(os.environ["GEN_DATA"], "rows.txt").read_text()
tag = os.environ.get("GEN_TAG", "")
out = pathlib.Path("out")
(out / "sub").mkdir(parents=True, exist_ok=True)
(out / "result.txt").write_text(src.upper() + "|" + data + "|" + tag)
(out / "sub" / "b.bin").write_bytes(bytes(range(256)))
'''

SNOOP = '''import pathlib
pathlib.Path("out").mkdir(exist_ok=True)
secret = pathlib.Path("secret.txt").read_text()
pathlib.Path("out", "result.txt").write_text(secret)
'''


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, encoding="utf-8")


def seed_files(seed):
    (seed / "src").mkdir()
    (seed / "src" / "gen.py").write_text(GEN)
    (seed / "src" / "snoop.py").write_text(SNOOP)
    (seed / "src" / "input.txt").write_text("hello")
    (seed / "secret.txt").write_text("s3cret")


class World:
    def __init__(self, tmp_path):
        origin = tmp_path / "origin.git"
        seed = tmp_path / "seed"
        seed.mkdir()
        git(tmp_path, "init", "--bare", "-b", "main", str(origin))
        git(seed, "init", "-b", "main")
        seed_files(seed)
        git(seed, "add", ".")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--no-verify", "-m", "seed")
        git(seed, "remote", "add", "origin", str(origin))
        git(seed, "push", "origin", "main")
        self.a, self.b = tmp_path / "a", tmp_path / "b"
        git(tmp_path, "clone", str(origin), str(self.a))
        git(tmp_path, "clone", str(origin), str(self.b))
        self.data = tmp_path / "data"
        self.data.mkdir()
        self.set_rows("rows-1")

    def set_rows(self, text):
        (self.data / "rows.txt").write_text(text)

    def spec(self, script="gen.py"):
        return build.BuildSpec(argv=("python", f"src/{script}"), sources=("src",), outputs=("out",),
                               external=(str(self.data),))


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    w = World(tmp_path)
    monkeypatch.setenv("GEN_DATA", str(w.data))
    monkeypatch.delenv("GEN_TAG", raising=False)
    return w


def result(repo):
    return (repo / "out" / "result.txt").read_text()


# ---- done-condition: two worktrees, same sources, one entry ----

def test_two_worktrees_with_the_same_sources_share_one_entry(world):
    assert build.ensure(world.a, world.spec()) == "built"
    assert build.ensure(world.b, world.spec()) == "hit"
    assert result(world.b) == "HELLO|rows-1|"
    assert (world.b / "out" / "sub" / "b.bin").read_bytes() == bytes(range(256))
    assert (world.a / "out" / "result.txt").read_bytes() == (world.b / "out" / "result.txt").read_bytes()


def test_a_hit_replaces_stale_output_instead_of_merging(world):
    build.ensure(world.a, world.spec())
    (world.b / "out").mkdir()
    (world.b / "out" / "stale.txt").write_text("old")
    assert build.ensure(world.b, world.spec()) == "hit"
    assert not (world.b / "out" / "stale.txt").exists()


def test_the_same_tree_hits_on_its_own_second_ensure(world):
    build.ensure(world.a, world.spec())
    assert build.ensure(world.a, world.spec()) == "hit"


# ---- done-condition: a changed source or external data file misses ----

def test_a_dirty_source_file_misses(world):
    build.ensure(world.a, world.spec())
    (world.b / "src" / "input.txt").write_text("bye")
    assert build.ensure(world.b, world.spec()) == "built"
    assert result(world.b) == "BYE|rows-1|"


def test_an_untracked_new_source_file_misses(world):
    build.ensure(world.a, world.spec())
    (world.b / "src" / "extra.txt").write_text("new")
    assert build.ensure(world.b, world.spec()) == "built"


def test_a_deleted_tracked_source_file_misses(world):
    build.ensure(world.a, world.spec())
    (world.b / "src" / "input.txt").unlink()
    with pytest.raises(build.BuildFailed):
        build.ensure(world.b, world.spec())


def test_a_changed_external_data_file_misses(world):
    build.ensure(world.a, world.spec())
    world.set_rows("rows-2")
    assert build.ensure(world.b, world.spec()) == "built"
    assert result(world.b) == "HELLO|rows-2|"


def test_a_file_in_a_source_dir_that_is_not_a_source_does_not_change_the_key(world):
    build.ensure(world.a, world.spec())
    (world.b / "out").mkdir()
    (world.b / "out" / "mine.txt").write_text("generated earlier")
    assert build.ensure(world.b, world.spec()) == "hit"


def test_an_env_var_the_build_read_is_part_of_the_hit(world, monkeypatch):
    monkeypatch.setenv("GEN_TAG", "x")
    build.ensure(world.a, world.spec())
    monkeypatch.setenv("GEN_TAG", "y")
    assert build.ensure(world.b, world.spec()) == "built"
    assert result(world.b) == "HELLO|rows-1|y"
    monkeypatch.setenv("GEN_TAG", "x")
    assert build.ensure(world.a, world.spec()) == "hit"
    assert result(world.a) == "HELLO|rows-1|x"


# ---- done-condition: an undeclared read refuses the put and logs the path ----

def test_a_build_reading_an_undeclared_file_refuses_the_put_and_logs_it(world, tmp_path):
    problems = build.put(world.a, world.spec("snoop.py"))
    assert problems == ["secret.txt"]
    log = (tmp_path / "lg" / "events.jsonl").read_text()
    events = [json.loads(line) for line in log.splitlines()]
    refused = [e for e in events if e["kind"] == "build-refused"]
    assert len(refused) == 1 and refused[0]["problems"] == ["secret.txt"]


def test_a_refused_put_stores_nothing_so_the_next_ensure_builds(world):
    assert build.ensure(world.a, world.spec("snoop.py")) == "built"
    assert result(world.a) == "s3cret"      # the build itself still ran and left its output
    assert build.ensure(world.b, world.spec("snoop.py")) == "built"


def test_a_build_that_starts_a_process_refuses_the_put(world, tmp_path):
    (world.a / "src" / "spawn.py").write_text(
        "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'pass'])\n")
    spec = build.BuildSpec(argv=("python", "src/spawn.py"), sources=("src",), outputs=("out",), external=())
    assert build.put(world.a, spec) == ["flag:subprocess"]


def test_a_build_that_is_not_python_cannot_be_recorded_so_the_put_is_refused(world):
    spec = build.BuildSpec(argv=(sys.executable, "-c", "pass"), sources=("src",), outputs=("out",), external=())
    assert build.put(world.a, spec) == ["unrecorded: build is not a python script"]


def test_a_failing_build_raises_and_stores_nothing(world):
    (world.a / "src" / "boom.py").write_text("raise SystemExit(3)\n")
    spec = build.BuildSpec(argv=("python", "src/boom.py"), sources=("src",), outputs=("out",), external=())
    with pytest.raises(build.BuildFailed, match="exit 3"):
        build.ensure(world.a, spec)
    assert not any(pathlib.Path(build.cache_dir(world.a)).glob("*"))


# ---- the cache is capped ----

def test_prune_removes_the_least_recently_used_entry_first(world):
    build.ensure(world.a, world.spec())
    world.set_rows("rows-2")
    build.ensure(world.a, world.spec())
    world.set_rows("rows-1")
    build.ensure(world.a, world.spec())     # a hit: the rows-1 entry is now the newest
    sizes = [build.entry_size(p) for p in build.entries(world.a)]
    assert len(sizes) == 2
    removed = build.prune(world.a, cap=max(sizes))
    assert removed == 1
    world.set_rows("rows-1")
    assert build.ensure(world.b, world.spec()) == "hit"
    world.set_rows("rows-2")
    assert build.ensure(world.b, world.spec()) == "built"


# ---- the spec comes from the repo contract ----

def test_a_spec_takes_its_command_from_the_repo_contract(tmp_path):
    data = {"test": ["t"], "test_full": ["t"], "branch_checks": [], "quiet": [], "dirty_ok": [],
            "pre_build": None, "build": ["python", "design/build.py"], "after_land": None, "record": None,
            "env": [], "never_cache": [], "declared": {}}
    conf = repoconf.parse(data)
    spec = build.BuildSpec.from_conf(conf, sources=("design",), outputs=("index.html",), external=())
    assert spec.argv == ("python", "design/build.py")


def test_a_contract_with_no_build_command_has_no_spec():
    data = {"test": ["t"], "test_full": ["t"], "branch_checks": [], "quiet": [], "dirty_ok": [],
            "pre_build": None, "build": None, "after_land": None, "record": None,
            "env": [], "never_cache": [], "declared": {}}
    with pytest.raises(repoconf.ConfigError, match="build"):
        build.BuildSpec.from_conf(repoconf.parse(data), sources=("design",), outputs=(), external=())
