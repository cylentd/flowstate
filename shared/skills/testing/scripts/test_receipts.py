"""Receipts: native runner output becomes one durable record per run, safe across worktrees."""
import json
import subprocess
import threading

import pytest

import receipts

PYTEST_XML = """<testsuites><testsuite name="pytest" tests="5">
<testcase classname="tests.test_a" name="test_pass" time="0.5"/>
<testcase classname="tests.test_a" name="test_fail" time="0.25"><failure message="AssertionError: assert 1 == 2">secret body</failure></testcase>
<testcase classname="tests.test_a" name="test_broken" time="0.1"><error message="fixture 'db' not found">x</error></testcase>
<testcase classname="tests.test_a" name="test_skip" time="0"><skipped message="no data"/></testcase>
<testcase classname="tests.test_a" name="test_import" time="0"><failure message="ModuleNotFoundError: No module named 'x'">y</failure></testcase>
</testsuite></testsuites>"""


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "work", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    return tmp_path


def by_id(tests):
    return {t["id"]: t for t in tests}


def test_junit_separates_outcomes(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text(PYTEST_XML, encoding="utf-8")
    tests = by_id(receipts.parse_junit(path))
    assert {k: v["outcome"] for k, v in tests.items()} == {
        "tests.test_a::test_pass": "passed", "tests.test_a::test_fail": "failed",
        "tests.test_a::test_broken": "error", "tests.test_a::test_skip": "skipped",
        "tests.test_a::test_import": "failed"}


def test_junit_marks_only_an_assertion_as_intended_failure(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text(PYTEST_XML, encoding="utf-8")
    tests = by_id(receipts.parse_junit(path))
    assert tests["tests.test_a::test_fail"]["phase"] == "assertion"
    assert tests["tests.test_a::test_import"]["phase"] == "setup"
    assert tests["tests.test_a::test_broken"]["phase"] == "setup"


NODE_XML = """<testsuites>
<testcase name="wrong value" classname="test"><failure type="testCodeFailure" message="Expected values">
[Error [ERR_TEST_FAILURE]: x] { cause: AssertionError [ERR_ASSERTION]: Expected values }
</failure></testcase>
<testcase name="crash" classname="test"><failure type="testCodeFailure" message="Cannot read properties">
[Error [ERR_TEST_FAILURE]: x] { cause: TypeError: Cannot read properties }
</failure></testcase></testsuites>"""


def test_node_failure_is_an_assertion_only_when_its_cause_is_one(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text(NODE_XML, encoding="utf-8")
    tests = by_id(receipts.parse_junit(path))
    assert tests["test::wrong value"]["phase"] == "assertion"
    assert tests["test::crash"]["phase"] == "setup"


def test_receipt_keeps_a_failure_signature_but_never_the_failure_text(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text(PYTEST_XML, encoding="utf-8")
    tests = by_id(receipts.parse_junit(path))
    assert "signature" in tests["tests.test_a::test_fail"]
    assert "secret body" not in json.dumps(tests)
    assert "assert 1 == 2" not in json.dumps(tests)


def test_unreadable_junit_is_a_receipt_error_not_an_empty_pass(tmp_path):
    path = tmp_path / "r.xml"
    path.write_text("<not xml", encoding="utf-8")
    with pytest.raises(receipts.ReceiptError, match="r.xml"):
        receipts.parse_junit(path)


def test_store_then_read_round_trips_in_the_git_common_dir(repo):
    run_id = receipts.write(repo, {"kind": "lane", "lane": "cheap", "status": "passed"})
    assert (receipts.store_dir(repo) / f"{run_id}.json").is_file()
    assert str(receipts.store_dir(repo)).replace("\\", "/").count("/.git/test-history/") == 1
    assert [r["run_id"] for r in receipts.read_all(repo)[0]] == [run_id]


def test_store_is_shared_with_a_second_worktree(repo, tmp_path_factory):
    other = tmp_path_factory.mktemp("wt") / "other"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(other)], check=True)
    receipts.write(repo, {"kind": "lane", "lane": "cheap", "status": "passed"})
    assert len(receipts.read_all(other)[0]) == 1


def test_concurrent_writes_keep_every_record(repo):
    threads = [threading.Thread(target=receipts.write, args=(repo, {"kind": "lane", "lane": "c", "status": "passed"}))
               for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    records, problems = receipts.read_all(repo)
    assert (len(records), problems) == (20, [])


def test_import_of_the_same_report_twice_stores_one_run(repo):
    first = receipts.write(repo, {"kind": "lane", "lane": "c", "status": "passed"}, source_digest="abc")
    second = receipts.write(repo, {"kind": "lane", "lane": "c", "status": "passed"}, source_digest="abc")
    assert first == second
    assert len(receipts.read_all(repo)[0]) == 1


def test_schema_mismatch_is_reported_not_read_as_a_run(repo):
    receipts.store_dir(repo).mkdir(parents=True)
    (receipts.store_dir(repo) / "old.json").write_text(json.dumps({"schema": 99, "run_id": "old"}), encoding="utf-8")
    records, problems = receipts.read_all(repo)
    assert records == []
    assert problems == ["old.json: schema 99, expected 1"]


def test_corrupt_record_is_reported_not_fatal(repo):
    receipts.store_dir(repo).mkdir(parents=True)
    (receipts.store_dir(repo) / "bad.json").write_text("{", encoding="utf-8")
    records, problems = receipts.read_all(repo)
    assert records == []
    assert len(problems) == 1


def test_clean_tree_identity_changes_when_a_file_is_edited(repo):
    (repo / "a.py").write_text("1", encoding="utf-8")
    before = receipts.tree_identity(repo)
    (repo / "a.py").write_text("2", encoding="utf-8")
    assert receipts.tree_identity(repo) != before


def test_tree_identity_is_stable_when_nothing_changed(repo):
    (repo / "a.py").write_text("1", encoding="utf-8")
    assert receipts.tree_identity(repo) == receipts.tree_identity(repo)


def test_prune_removes_only_records_past_retention(repo):
    old = receipts.write(repo, {"kind": "lane", "lane": "c", "status": "passed", "ended": "2020-01-01T00:00:00+00:00"})
    new = receipts.write(repo, {"kind": "lane", "lane": "c", "status": "passed", "ended": "2026-10-30T00:00:00+00:00"})
    removed = receipts.prune(repo, keep_days=30, now="2026-10-30T00:00:00+00:00")
    assert removed == 1
    assert [r["run_id"] for r in receipts.read_all(repo)[0]] == [new]
    assert old != new
