"""S2: a review can bind to the base without changing the diff key."""
import hashlib
import json
import pathlib
import tempfile

import pytest

from test_verdict import REQUIRED, commit, git, isolated  # noqa: F401
import verdict

AUTO_LAND_MESSAGE = "change source\n\nAuto-Land: 758"
OPT_IN = {"verdict": {"bind_base": True}}
BASE_REF = "main"
SOURCE = "number = 0\n"
EDIT = "number = 1\n"


@pytest.fixture
def repo(isolated):
    with tempfile.TemporaryDirectory(prefix="verdict-bind-") as directory:
        root = pathlib.Path(directory)
        git(root, "init", "-q", "-b", BASE_REF)
        commit(root, {"lib.py": SOURCE}, "base")
        yield root


def feature(root, *, base_config=None, branch_config=None, message="change source"):
    if base_config is not None:
        commit(root, {".testing.json": json.dumps(base_config)}, "configure landing")
    git(root, "checkout", "-q", "-b", "feat")
    files = {"lib.py": EDIT}
    if branch_config is not None:
        files[".testing.json"] = json.dumps(branch_config)
    commit(root, files, message)


def review(root, judgment="pass", **kwargs):
    return verdict.record(root, BASE_REF, judgment, "reviewer", "reviewed", **kwargs)


def check(root, config=None):
    return verdict.gate_check(root, BASE_REF, config or {})


def advance_base(root):
    git(root, "checkout", "-q", BASE_REF)
    commit(root, {"other.py": SOURCE}, "unrelated base change")
    git(root, "checkout", "-q", "feat")


def move_base(root):
    advance_base(root)
    git(root, "rebase", "-q", BASE_REF)


@pytest.mark.parametrize("branch_config, message", [
    (None, "change source"),
    (OPT_IN, "change source"),
    (None, "change source\n\nAuto-Land: mentioned in the body\nNot a trailer paragraph."),
])
def test_S2_default_reuses_pass_after_clean_rebase(repo, branch_config, message):
    feature(repo, branch_config=branch_config, message=message)
    review(repo)
    move_base(repo)

    assert check(repo, REQUIRED) == (0, ["verdict pass (reviewer)"])


def test_S2_auto_land_requires_a_pass(repo):
    feature(repo, message=AUTO_LAND_MESSAGE)
    commit(repo, {"second.py": EDIT}, "another feature commit without a trailer")

    code, lines = check(repo)

    assert code == 1
    assert "no review verdict exists" in lines[0]


def test_S2_auto_land_doc_change_requires_a_pass(repo):
    git(repo, "checkout", "-q", "-b", "feat")
    commit(repo, {"guide.md": "Guide\n"}, AUTO_LAND_MESSAGE)

    code, lines = check(repo)

    assert code == 1
    assert "no review verdict exists" in lines[0]


def test_S2_auto_land_pass_is_blocked_after_rebase(repo):
    feature(repo, message=AUTO_LAND_MESSAGE)
    review(repo)
    move_base(repo)

    code, lines = check(repo, REQUIRED)

    assert code == 1
    assert "re-review" in " ".join(lines).lower()


def test_S2_auto_land_pass_is_accepted_when_merge_base_is_unchanged(repo):
    feature(repo, message=AUTO_LAND_MESSAGE)
    review(repo)
    advance_base(repo)

    assert check(repo) == (0, ["verdict pass (reviewer)"])


def test_S2_base_opt_in_cannot_be_disabled_on_the_branch(repo):
    feature(repo, base_config=OPT_IN, branch_config={"verdict": {"bind_base": False}})
    review(repo)
    move_base(repo)

    assert check(repo)[0] == 1


def test_S2_base_opt_in_is_read_from_the_supplied_ref(repo):
    feature(repo)
    git(repo, "checkout", "-q", BASE_REF)
    commit(repo, {".testing.json": json.dumps(OPT_IN)}, "opt in after the branch forked")
    git(repo, "checkout", "-q", "feat")

    assert check(repo)[0] == 1


def test_S2_testsched_config_does_not_enable_binding(repo):
    commit(repo, {".testsched.json": json.dumps(OPT_IN)}, "configure scheduler")
    feature(repo, base_config=REQUIRED)
    review(repo)
    move_base(repo)

    assert check(repo) == (0, ["verdict pass (reviewer)"])


@pytest.mark.parametrize("value", ["true", 1, None])
def test_S2_invalid_base_binding_is_a_config_error(repo, value):
    feature(repo, base_config={"verdict": {"bind_base": value}}, message=AUTO_LAND_MESSAGE)

    code, lines = check(repo)

    assert code == 2
    assert lines == [".testing.json at main: verdict.bind_base must be a boolean"]


@pytest.mark.parametrize("binding, expected", [(False, 0), (True, 1)])
def test_S2_legacy_pass_only_works_without_binding(repo, binding, expected):
    feature(repo, message=AUTO_LAND_MESSAGE if binding else "change source")
    path = review(repo)
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec.pop("base", None)
    rec.pop("diff_sha256", None)
    path.write_text(json.dumps(rec), encoding="utf-8")

    code, lines = check(repo, REQUIRED)

    assert code == expected
    if binding:
        assert "re-review" in " ".join(lines).lower()


def test_S2_rejects_wrong_diff_hash_even_when_base_matches(repo):
    feature(repo, message=AUTO_LAND_MESSAGE)
    path = review(repo)
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["diff_sha256"] = hashlib.sha256(b"different diff").hexdigest()
    path.write_text(json.dumps(rec), encoding="utf-8")

    assert check(repo, REQUIRED)[0] == 1


@pytest.mark.parametrize("judgment, categories", [("pass", ()), ("fail", ("other",))])
def test_S2_records_merge_base_and_normalised_diff_hash(repo, judgment, categories):
    feature(repo)
    reviewed_base = git(repo, "rev-parse", BASE_REF)
    advance_base(repo)

    rec = json.loads(review(repo, judgment, categories=categories).read_text(encoding="utf-8"))

    expected_diff = b"diff --git a/lib.py b/lib.py\n--- a/lib.py\n+++ b/lib.py\n@@\n-number = 0\n+number = 1\n"
    assert rec["base"] == reviewed_base
    assert rec["diff_sha256"] == hashlib.sha256(expected_diff).hexdigest()
