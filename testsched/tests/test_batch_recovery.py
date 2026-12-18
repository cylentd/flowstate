"""Tests for testsched.batch (SPEC 12, 15), split from test_batch.py: a killed lander, the dry run, and the land
path's own config and workers. Run: python -m pytest testsched/tests/test_batch_recovery.py

Uses the same isolated fixtures as test_batch.py. The killed lander also exercises the real Git default.
"""
import json
import pathlib
import subprocess
import sys

import psutil
import pytest

from test_batch import (PKG, FakeBuild, conf_for, fake_repo, git, git_env, isolated,  # noqa: F401
                        landed_names, no_live_land, repo, three)
from testsched import batch, repoconf, runner
from loadgate import state

# ---- (6) a killed lander ----

LANDER = """
import json, sys
sys.path.insert(0, sys.argv[1])
from testsched import batch
batch.land(sys.argv[2], [tuple(b) for b in json.loads(sys.argv[3])], yes=True,
           ensure=lambda wt: "hit")
"""


def kill_tree(proc):
    pid = proc.pid
    proc.kill()
    proc.wait()
    for p in psutil.process_iter(["ppid"]):
        if p.info["ppid"] == pid:
            p.kill()


@pytest.fixture
def killed_lander(repo):
    branches = three(repo)
    before = git(repo.origin, "rev-parse", "main")
    (repo.ctrl / "hang_once").write_text("1")
    proc = subprocess.Popen([sys.executable, "-c", LANDER, str(PKG), str(repo.main), json.dumps(branches)],
                            stdout=subprocess.PIPE, text=True)
    for line in proc.stdout:
        if "testing top" in line:
            break
    kill_tree(proc)
    proc.stdout.close()
    (repo.ctrl / "hang_once").unlink(missing_ok=True)
    return repo, branches, before


def test_a_killed_lander_is_abandoned_with_nothing_pushed_and_the_next_batch_lands_them(killed_lander):
    repo, branches, before = killed_lander

    abandoned = batch.reap()
    result = batch.land(str(repo.main), branches, yes=True, ensure=FakeBuild())

    assert len(abandoned) == 1
    assert batch.read_batch(abandoned[0])["status"] == "abandoned"
    assert git(repo.origin, "rev-parse", f"{result['main']}~3") == before
    assert landed_names(result) == ["b1", "b2", "b3"]
    assert repo.origin_log()[-3:] == ["b1: a.txt", "b2: b.txt", "b3: c.txt"]


def test_a_finished_batch_is_recorded_with_its_result_and_never_reaped(fake_repo):
    branches = three(fake_repo)

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild())

    assert batch.reap() == []
    record = batch.read_batch(result["id"])
    assert (record["status"], record["result"]["main"]) == ("done", result["main"])


def snapshot(root):
    """{relative path: bytes} of every file under `root`; {} when it does not exist."""
    root = pathlib.Path(root)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_dry_run_leaves_the_state_dir_untouched(fake_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")
    branches = three(fake_repo)
    dead = tmp_path / "lg" / "tests" / "batches" / "00000000000000000001-1.json"
    dead.parent.mkdir(parents=True)
    dead.write_text(json.dumps({"id": "00000000000000000001-1", "pid": 2 ** 31 - 2, "created": 1.0,
                                "status": "running", "branches": ["old"]}))
    before = snapshot(tmp_path / "lg" / "tests")

    result = fake_repo.land(branches, yes=True, ensure=FakeBuild(), dry_run=True)

    assert (result["exit"], result["landed"]) == (0, [])
    assert snapshot(tmp_path / "lg" / "tests") == before


# ---- (7) the land path: the branch's own config, workers from loadgate ----

def test_a_branch_that_replaces_a_check_still_runs_mains_and_its_own(fake_repo):
    py, fake = sys.executable, str(fake_repo.root / "fake_test.py")
    own = dict(conf_for(fake), branch_checks=[[py, fake, "check", "from-branch"]])
    branch = fake_repo.branch("cfg", {".testsched.json": json.dumps(own)})

    result = fake_repo.land([branch], yes=True)

    assert (result["exit"], [r["args"] for r in fake_repo.runs("check")]) == (0, [[], ["from-branch"]])


class FakeGrant:
    """Stands in for runner.claim_workers: grants `cpu` workers, records the class and the release."""

    def __init__(self, cpu):
        self.cpu, self.kinds, self.released = cpu, [], 0

    def __call__(self, kind, label, browser=False, lg=None):
        self.kinds.append(kind)
        return self, self.cpu

    def release(self):
        self.released += 1


WORKERS_TEST = ("import os, pathlib\n\ndef test_w():\n    pathlib.Path(os.environ['FAKE_CTRL'], 'workers')"
                ".write_text(os.environ.get('PYTEST_XDIST_WORKER_COUNT', 'serial'))\n")


def test_the_land_test_runs_on_the_granted_workers_over_an_addopts_n_8(fake_repo, monkeypatch):
    grant = FakeGrant(3)
    monkeypatch.setattr(runner, "claim_workers", grant, raising=False)
    conf = repoconf.parse(dict(conf_for("x"), test=["python", "-m", "pytest", "-q"], branch_checks=[],
                               after_land=None))
    branch = fake_repo.branch("n", {"pytest.ini": "[pytest]\naddopts = -n 8 -p no:cacheprovider\n",
                               "test_w.py": WORKERS_TEST})

    result = fake_repo.land([branch], yes=True, conf=conf)

    assert (result["exit"], (fake_repo.ctrl / "workers").read_text(), grant.kinds, grant.released) == (
        0, "3", ["land"], 1)
    records = [json.loads(line) for line in (state.home() / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(record["class"], record["exit"], record["tests"]) for record in records] == [("land", 0, 1)]
