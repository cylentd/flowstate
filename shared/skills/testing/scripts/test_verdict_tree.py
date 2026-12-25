"""A direct PASS covers the reviewed tree on its base, not every patch that shares its key."""
import json

import pytest

from test_verdict import (REQUIRED, carry_from, commit, git, isolated, make_repo,  # noqa: F401
                          record_pass, run_cli, verdict)

BLOCK = "head\na\nb\nc\nvalue = 0\nd\ne\nf\ntail\n"
FIRST_COPY = BLOCK.replace("value = 0", "value = 1") + BLOCK
SECOND_COPY = BLOCK + BLOCK.replace("value = 0", "value = 1")
BOUND = {"verdict": {"required": True, "bind_base": True}}


def repeated(tmp_path, config=REQUIRED):
    """`feat` edits the first of two identical blocks."""
    root = make_repo(tmp_path, testing_json=config)
    git(root, "checkout", "-q", "main")
    commit(root, {"twice.py": BLOCK + BLOCK}, "two copies")
    git(root, "checkout", "-q", "-B", "feat")
    commit(root, {"twice.py": FIRST_COPY}, "edit one copy")
    return root


def edit_the_other_copy(root):
    before = verdict.diff_key(root, "main")
    commit(root, {"twice.py": SECOND_COPY}, "edit the other copy instead")
    assert verdict.diff_key(root, "main") == before    # the two patches share one key


@pytest.mark.parametrize("config", [REQUIRED, BOUND])
def test_a_pass_does_not_cover_the_other_copy_of_a_block(tmp_path, capsys, config):
    root = repeated(tmp_path, config)
    assert record_pass(root) == 0
    edit_the_other_copy(root)
    capsys.readouterr()

    assert run_cli(root, "check") == 1
    assert "reviewed tree" in capsys.readouterr().out


def test_a_carried_pass_does_not_cover_the_other_copy_of_a_block(tmp_path):
    root = repeated(tmp_path)
    reviewed_head = git(root, "rev-parse", "HEAD")
    assert record_pass(root) == 0
    git(root, "commit", "--amend", "-qm", "reworded")
    assert carry_from(root, reviewed_head) == 0
    edit_the_other_copy(root)

    assert run_cli(root, "check") == 1


def test_a_pass_survives_a_new_commit_with_the_same_tree(tmp_path):
    root = repeated(tmp_path)
    assert record_pass(root) == 0
    git(root, "commit", "--amend", "-qm", "reworded")

    assert run_cli(root, "check") == 0


def test_a_record_without_a_tree_still_passes(tmp_path):
    root = repeated(tmp_path)
    assert record_pass(root) == 0
    path, = verdict.verdict_dir().glob("*.json")
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec.pop("tree", None)
    path.write_text(json.dumps(rec), encoding="utf-8")

    assert run_cli(root, "check") == 0
