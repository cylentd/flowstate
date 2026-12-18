"""TDD receipts: runner-made red and green for the same test identity and content, checked at land."""
import pathlib
import shutil
import subprocess

import pytest

import receipts
import scaffold_testing as scaffold
import tdd_receipt as tdd

TEST = "tests/test_core.py"
CODE = "core.py"
ASSERTS = "from core import double\n\n\ndef test_double():\n    assert double(2) == 4\n"
OTHER_TEST = "from core import double\n\n\ndef test_double():\n    assert double(3) == 6\n"
WRONG = "def double(x):\n    return x\n"
RIGHT = "def double(x):\n    return x * 2\n"
SCOPE = {"tdd": {"scope": ["*.py"]}}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True).stdout


def write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(repo, message="x"):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("template")
    git(path, "init", "-q", "-b", "base")
    scaffold.scaffold(path, "python")
    write(path, CODE, WRONG)
    write(path, ".gitignore", "__pycache__/\n")
    commit(path)
    git(path, "checkout", "-qb", "work")
    return path


@pytest.fixture
def repo(template, tmp_path):
    return shutil.copytree(template, tmp_path / "repo")


@pytest.fixture
def real_lane():
    """Named by a test that must go through the real runner; see `lane_stub`."""


@pytest.fixture(autouse=True)
def lane_stub(request, monkeypatch):
    """The focused lane's report for this fixture's code: a real run takes seconds, and only three tests need one."""
    def report(root, name, target=None, trigger="dev"):
        code = (pathlib.Path(root) / CODE).read_text(encoding="utf-8")
        outcome = "passed" if code.startswith(RIGHT) else "failed"
        return {"status": outcome, "reason": None, "run_id": "stub",
                "tests": [{"id": target, "outcome": outcome, "phase": "assertion"}]}

    if "real_lane" not in request.fixturenames:
        monkeypatch.setattr(tdd.lanes, "run_lane", report)


def add_test_and_red(repo):
    write(repo, TEST, ASSERTS)
    return tdd.capture(repo, "red", TEST)


def full_loop(repo):
    add_test_and_red(repo)
    write(repo, CODE, RIGHT)
    tdd.capture(repo, "green", TEST)
    commit(repo)


def gate(repo, config=SCOPE):
    return tdd.gate_check(str(repo), "base", config)


@pytest.mark.usefixtures("real_lane")
def test_a_valid_red_then_green_passes_the_gate(repo):
    full_loop(repo)
    code, lines = gate(repo)
    assert code == 0
    assert lines[0] == "red-to-green: 1 of 1 changed test files"


def test_every_pass_says_oracle_relevance_is_unreviewed(repo):
    full_loop(repo)
    assert gate(repo)[1][-1] == tdd.ORACLE_GAP


def test_red_on_a_passing_test_is_refused(repo):
    write(repo, CODE, RIGHT)
    write(repo, TEST, ASSERTS)
    result = tdd.capture(repo, "red", TEST)
    assert result["accepted"] is False
    assert result["reason"] == "red needs a failing test; every selected test passed"


@pytest.mark.usefixtures("real_lane")
def test_red_from_an_import_error_is_refused(repo):
    write(repo, TEST, "from core import missing_thing\n\n\ndef test_x():\n    assert missing_thing(2) == 4\n")
    result = tdd.capture(repo, "red", TEST)
    assert result["accepted"] is False
    assert result["reason"].startswith("setup failure, not an assertion")


@pytest.mark.usefixtures("real_lane")
def test_red_from_a_failing_fixture_is_refused(repo):
    write(repo, TEST, "import pytest\n\n\n@pytest.fixture\ndef f():\n    raise OSError('no')\n\n\n"
                      "def test_x(f):\n    assert f == 1\n")
    result = tdd.capture(repo, "red", TEST)
    assert result["accepted"] is False


def test_an_unrelated_changed_test_with_no_receipt_fails_the_gate(repo):
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"no red-to-green receipt: {TEST}"


def test_green_alone_is_not_evidence(repo):
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    tdd.capture(repo, "green", TEST)
    commit(repo)
    assert gate(repo)[0] == 1


def test_changing_the_test_after_green_makes_the_evidence_stale(repo):
    full_loop(repo)
    write(repo, TEST, OTHER_TEST)
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"no red-to-green receipt: {TEST}"


def test_red_and_green_of_different_test_contents_do_not_pair(repo):
    add_test_and_red(repo)
    write(repo, CODE, RIGHT)
    write(repo, TEST, OTHER_TEST)
    tdd.capture(repo, "green", TEST)
    commit(repo)
    assert gate(repo)[0] == 1


def test_production_edited_after_green_makes_green_stale(repo):
    full_loop(repo)
    write(repo, CODE, RIGHT + "\n\nEXTRA = 1\n")
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"stale green, production changed after it: {TEST}"


def test_rerunning_green_after_a_refactor_clears_staleness(repo):
    full_loop(repo)
    write(repo, CODE, RIGHT + "\n\nEXTRA = 1\n")
    tdd.capture(repo, "green", TEST)
    commit(repo)
    assert gate(repo)[0] == 0


def test_green_is_refused_while_the_test_still_fails(repo):
    add_test_and_red(repo)
    assert tdd.capture(repo, "green", TEST)["accepted"] is False


def test_a_green_with_no_production_change_since_red_is_not_a_pair(repo):
    write(repo, CODE, WRONG + "\n")
    commit(repo)
    add_test_and_red(repo)
    fp = tdd.fingerprints(repo, TEST)
    receipts.write(repo, {"kind": "tdd", "phase": "green", "accepted": True, "runner": tdd.RUNNER, **fp})
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"no production change between red and green: {TEST}"


def test_unsupported_evidence_is_named(repo):
    full_loop(repo)
    receipts.write(repo, {"kind": "tdd", "phase": "red", "runner": "hand-written", "test_file": TEST})
    code, lines = gate(repo)
    assert code == 0
    assert "unsupported evidence ignored: 1 receipt" in lines


def test_a_forged_green_from_a_failed_run_cannot_pair(repo):
    add_test_and_red(repo)
    write(repo, CODE, RIGHT)
    fp = tdd.fingerprints(repo, TEST)
    receipts.write(repo, {"kind": "tdd", "phase": "green", "accepted": False, "runner": tdd.RUNNER,
                          "test_file": TEST, "tests": {}, **fp})
    commit(repo)
    assert gate(repo)[0] == 1


def test_an_exemption_is_recorded_and_passes(repo):
    write(repo, CODE, RIGHT)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x\n\nTest-Exempt: pure rename")
    code, lines = gate(repo)
    assert code == 0
    assert lines[0] == "exempt: pure rename"


def test_an_exempt_docs_commit_does_not_waive_a_changed_test(repo):
    write(repo, "notes.py", "NOTE = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "docs\n\nTest-Exempt: documentation only")
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"no red-to-green receipt: {TEST}"


def test_an_external_system_limitation_is_recorded_and_passes(repo):
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x\n\nTest-External: tests a deployed vendor page")
    code, lines = gate(repo)
    assert code == 0
    assert lines[0] == "external limitation: tests a deployed vendor page"


def test_without_a_scope_gaps_are_reported_but_never_fail(repo):
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    commit(repo)
    code, lines = gate(repo, {})
    assert code == 0
    assert lines[0] == f"not enforced here; no red-to-green receipt: {TEST}"


def test_a_source_outside_the_scope_is_not_enforced(repo):
    write(repo, TEST, ASSERTS)
    write(repo, CODE, RIGHT)
    commit(repo)
    assert gate(repo, {"tdd": {"scope": ["pkg/**"]}})[0] == 0


def test_no_changed_source_passes(repo):
    write(repo, "notes.md", "x\n")
    commit(repo)
    assert gate(repo) == (0, ["no source changes"])


def test_compile_red_needs_the_reviewed_trailer(repo):
    write(repo, TEST, ASSERTS)
    tdd.capture(repo, "compile-red", TEST, reason="typed API not declared yet")
    write(repo, CODE, RIGHT)
    tdd.capture(repo, "green", TEST)
    commit(repo)
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == f"compile-red needs review: {TEST}"


def test_compile_red_with_the_trailer_pairs(repo):
    write(repo, TEST, ASSERTS)
    tdd.capture(repo, "compile-red", TEST, reason="typed API not declared yet")
    write(repo, CODE, RIGHT)
    tdd.capture(repo, "green", TEST)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", f"x\n\nTDD-Compile-Reviewed: {TEST} new typed API")
    assert gate(repo)[0] == 0


def test_compile_red_without_a_reason_is_refused(repo):
    write(repo, TEST, ASSERTS)
    assert tdd.capture(repo, "compile-red", TEST)["accepted"] is False


def test_rebase_of_unrelated_files_keeps_the_evidence(repo):
    full_loop(repo)
    git(repo, "checkout", "-q", "base")
    write(repo, "later.py", "Y = 1\n")
    commit(repo)
    git(repo, "checkout", "-q", "work")
    git(repo, "rebase", "-q", "base")
    assert gate(repo)[0] == 0


def test_cli_returns_one_for_a_refused_red(repo):
    write(repo, CODE, RIGHT)
    write(repo, TEST, ASSERTS)
    assert tdd.main(["--repo", str(repo), "red", TEST]) == 1


def test_land_gate_lists_the_tdd_check():
    import land_gate
    assert "tdd" in land_gate.NAMES


def test_receipt_stays_out_of_the_tree(repo):
    add_test_and_red(repo)
    status = git(repo, "status", "--porcelain").splitlines()
    assert [line[3:] for line in status] == [TEST]
