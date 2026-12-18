"""Both launchers carry reviews before checking the rebased tree in an offline repo."""
import json
import subprocess
import sys

import pytest

from test_land import CONFIG, RUNNERS, checkout, git, isolated, land, pre_push_hooks, scratch, sha

RECORD_REVIEW_TIMEOUT_S = 15  # The review recorder reached p95 1.2 s over five Windows runs.
REVIEW_POLICY = {"verdict": {"required": True, "bind_base": True}}
REVIEW_CONFIG = {**CONFIG, "branch_checks": [["python", "{testing_scripts}/land_gate.py", "--only", "verdict",
                                            "--base", "{base}"]], "test": ["python", "rebased.py"]}
REJECT_REBASED_TEST = """\
from pathlib import Path
import sys
assert Path("upstream.txt").read_text() == "changed on main"
assert Path("feature.py").read_text() == "feature = True"
print("required test checked the rebased tree")
sys.exit(7)
"""


def write_commit(root, files, message):
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8")
    git(root, "add", "--", *files)
    git(root, "commit", "-qm", message)


@pytest.fixture
def record_review(scratch, monkeypatch):
    _, _, worktree = scratch
    skill = worktree / "shared/skills/testing/scripts"
    monkeypatch.setenv("TESTING_SKILL", str(skill))
    return [sys.executable, str(skill / "verdict.py"), "record", "--verdict", "pass", "--by", "reviewer",
            "--note", "Independent source review", "--repo", str(worktree)]


@pytest.fixture
def reviewed_landing(scratch, record_review):
    origin, main, worktree = scratch
    review_files = {".testing.json": json.dumps(REVIEW_POLICY), ".testsched.json": json.dumps(REVIEW_CONFIG),
                    "rebased.py": REJECT_REBASED_TEST}
    write_commit(main, review_files, "require a base-bound source review")
    git(main, "push", "-q", "origin", "HEAD:main")
    # Build the reviewed commit directly on the new base, keeping the seeded task files staged.
    git(worktree, "reset", "--soft", "origin/main")
    write_commit(worktree, {**review_files, "feature.py": "feature = True"}, "task with source")
    reviewed = sha(worktree)
    subprocess.run(record_review, cwd=worktree, check=True, capture_output=True, timeout=RECORD_REVIEW_TIMEOUT_S)
    write_commit(main, {"upstream.txt": "changed on main"}, "unrelated upstream change")
    git(main, "push", "-q", "origin", "HEAD:main")
    return origin, worktree, reviewed


@pytest.mark.parametrize("runner", RUNNERS)
def test_landing_rechecks_rebased_commit_after_carry(reviewed_landing, isolated, runner):
    origin, worktree, reviewed = reviewed_landing
    before = sha(origin, "main")
    ps = runner == "powershell"
    args = ("-Direct", "-Yes") if ps else ("--direct", "--yes")
    result = land(worktree, *args, ps=ps)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "required test checked the rebased tree" in result.stdout + result.stderr
    assert sha(origin, "main") == before
    original, carried = [json.loads(line) for line in (isolated / "land home" / "reviews.jsonl").read_text().splitlines()]
    assert (carried["head"], carried["base"], carried["carried_from"]) == (sha(worktree), before, reviewed)
    assert carried["key"] == original["key"]
