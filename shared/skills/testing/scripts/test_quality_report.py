"""The report reads receipts and starts nothing. Every count says what it counts."""
import json
import subprocess
import threading

import pytest

import quality_report as report
import receipts

XML = ('<testsuite><testcase classname="t" name="a" time="0.5"/>'
       '<testcase classname="t" name="b"><failure message="AssertionError: x"/></testcase></testsuite>')
ENV = {"os": "w", "python": "3"}


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "work", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    return tmp_path


def lane_run(lane="cheap", status="passed", tree="t1", tests=None, seconds=1.0, trigger="dev", **extra):
    return {"kind": "lane", "lane": lane, "status": status, "tree": tree, "environment": ENV, "trigger": trigger,
            "seconds": seconds, "exit": 0, "tests": tests or [], **extra}


def one(test_id, outcome):
    return [{"id": test_id, "outcome": outcome, "seconds": 0.1}]


def summary_of(*records, problems=()):
    return report.summarize(list(records), list(problems))


def test_same_input_fail_then_pass_is_suspected_instability():
    out = summary_of(lane_run(tests=one("t::a", "failed")), lane_run(tests=one("t::a", "passed")))
    assert [s["test"] for s in out["reliability"]["suspected"]] == ["t::a"]


def test_first_failure_stays_visible_after_a_retry_passes():
    out = summary_of(lane_run(tests=one("t::a", "failed")), lane_run(tests=one("t::a", "passed")))
    assert out["reliability"]["suspected"][0]["attempts"] == ["failed", "passed"]


def test_fail_fix_pass_on_different_inputs_is_not_instability():
    out = summary_of(lane_run(tree="t1", tests=one("t::a", "failed")), lane_run(tree="t2", tests=one("t::a", "passed")))
    assert out["reliability"]["suspected"] == []


def test_intentional_tdd_red_then_green_is_not_instability():
    out = summary_of(lane_run(trigger="tdd-red", status="failed", tests=one("t::a", "failed")),
                     lane_run(trigger="tdd-green", tests=one("t::a", "passed")))
    assert out["reliability"]["suspected"] == []


def test_a_different_environment_is_not_compared():
    other = lane_run(tests=one("t::a", "passed"), environment={"os": "linux", "python": "3"})
    assert summary_of(lane_run(tests=one("t::a", "failed")), other)["reliability"]["suspected"] == []


def test_cached_runs_never_count_as_executions_or_flake_samples():
    cached = lane_run(status="cached", cached_from="r1", tests=[])
    out = summary_of(lane_run(tests=one("t::a", "passed")), cached)
    assert out["counts"]["runs_executed"] == 1
    assert out["counts"]["runs_cached"] == 1
    assert out["reliability"]["comparable_executions"] == 1


def test_skipped_tests_do_not_inflate_passed():
    tests = one("t::a", "passed") + one("t::b", "skipped")
    assert summary_of(lane_run(tests=tests))["counts"]["tests"] == {"passed": 1, "failed": 0, "error": 0, "skipped": 1}


def test_quarantined_tests_stay_apart_from_passed():
    tests = [{"id": "t::a", "outcome": "passed", "seconds": 0, "quarantined": True}]
    assert summary_of(lane_run(tests=tests))["counts"]["quarantined"] == 1
    assert summary_of(lane_run(tests=tests))["counts"]["tests"]["passed"] == 0


def test_incomplete_and_failed_runs_are_listed_with_their_reasons():
    out = summary_of(lane_run(status="incomplete", reason="missing tool: x"), lane_run(status="failed"))
    assert out["completeness"]["incomplete"] == [{"lane": "cheap", "reason": "missing tool: x"}]
    assert out["counts"]["runs_failed"] == 1


def test_percentiles_wait_for_enough_samples():
    few = summary_of(*[lane_run(seconds=s) for s in (1, 2, 3)])["runtime"]["cheap"]
    assert (few["n"], few["median"], few["p95"]) == (3, 2, None)


def test_percentiles_appear_with_enough_samples():
    many = summary_of(*[lane_run(seconds=s) for s in range(1, report.MIN_PERCENTILE_RUNS + 1)])["runtime"]["cheap"]
    assert many["p95"] == report.MIN_PERCENTILE_RUNS - 1


def test_input_identical_expensive_repeats_are_counted():
    fp = {"fingerprint": "f"}
    assert summary_of(lane_run(**fp), lane_run(**fp))["runtime"]["cheap"]["duplicate_runs"] == 1


def test_effectiveness_stays_unmeasured_without_evidence():
    out = summary_of(lane_run(tests=one("t::a", "passed")))
    assert out["effectiveness"]["status"] == "unmeasured"


def test_tdd_pairs_are_counted_by_test_file():
    records = [{"kind": "tdd", "phase": p, "accepted": True, "test_file": "tests/a.py"} for p in ("red", "green")]
    out = summary_of(*records)
    assert out["effectiveness"]["red_to_green"] == ["tests/a.py"]
    assert out["effectiveness"]["status"] == "red-to-green observed"


def test_mutation_reports_scope_not_a_repo_wide_quality_score():
    out = summary_of({"kind": "mutation", "status": "passed", "base": "b", "head": "h", "seed": "s", "sampled": 5,
                      "eligible": 50, "killed": 4, "mutants": 5, "score": 80.0, "survivors": [{"path": "a"}]})
    assert out["effectiveness"]["mutation"] == [{"base": "b", "head": "h", "seed": "s", "sampled": 5, "eligible": 50,
                                                 "killed": 4, "mutants": 5, "survivors": 1, "status": "passed"}]


def test_last_milestone_is_shown():
    out = summary_of({"kind": "milestone", "status": "passed", "head": "abc"},
                     {"kind": "milestone", "status": "failed", "head": "def"})
    assert out["completeness"]["last_milestone"] == "abc"


def test_schema_problems_reach_the_report():
    assert summary_of(problems=["old.json: schema 9, expected 1"])["problems"] == ["old.json: schema 9, expected 1"]


def test_missing_data_says_so():
    assert "no receipts yet" in report.render(summary_of())


def test_repair_backlog_gives_each_item_an_owner_and_review_and_stays_short():
    records = [lane_run(lane=f"l{i}", status="incomplete", reason="r") for i in range(report.BACKLOG_CAP + 3)]
    backlog = summary_of(*records)["backlog"]
    assert len(backlog) == report.BACKLOG_CAP
    assert {"item", "owner", "next_review"} <= set(backlog[0])


def test_a_slow_lane_enters_the_backlog():
    backlog = summary_of(lane_run(seconds=report.LAND_TARGET_S + 1, trigger="land"))["backlog"]
    assert backlog[0]["item"].startswith("cheap median")


def test_render_never_says_all_green_means_effective():
    text = report.render(summary_of(lane_run(tests=one("t::a", "passed"))))
    assert "Effectiveness: unmeasured" in text


def test_import_junit_stores_one_run_and_refuses_a_repeat(repo, tmp_path):
    path = tmp_path / "out.xml"
    path.write_text(XML, encoding="utf-8")
    report.import_junit(repo, path, "ci")
    report.import_junit(repo, path, "ci")
    records = receipts.read_all(repo)[0]
    assert len(records) == 1
    assert records[0]["status"] == "failed"


def test_import_keeps_a_broken_report_visible(repo, tmp_path):
    path = tmp_path / "out.xml"
    path.write_text("<no", encoding="utf-8")
    with pytest.raises(receipts.ReceiptError):
        report.import_junit(repo, path, "ci")


def test_import_worker_app_history_marks_inputs_unknown(repo, tmp_path):
    line = {"at": "2026-10-30T00:00:00+00:00", "kind": "land", "sha": "abc", "branch": "b", "dirty": False, "wall": 12.5,
            "outcomes": {"passed": 3, "failed": 1, "skipped": 0, "error": 0}, "failed": ["t::a"]}
    path = tmp_path / "runs.jsonl"
    path.write_text(json.dumps(line) + "\n" + "{bad\n", encoding="utf-8")
    assert report.import_history(repo, path) == (1, 1)
    record = receipts.read_all(repo)[0][0]
    assert (record["lane"], record["status"], record["seconds"], record["tree"]) == ("land", "failed", 12.5, None)


def test_imported_history_with_unknown_inputs_is_never_compared():
    out = summary_of(lane_run(tree=None, tests=one("t::a", "failed")), lane_run(tree=None, tests=one("t::a", "passed")))
    assert out["reliability"]["comparable_executions"] == 0


def test_concurrent_imports_keep_every_distinct_report(repo, tmp_path):
    paths = []
    for i in range(10):
        p = tmp_path / f"r{i}.xml"
        p.write_text(XML + f"<!-- {i} -->", encoding="utf-8")
        paths.append(p)
    threads = [threading.Thread(target=report.import_junit, args=(repo, p, "ci")) for p in paths]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(receipts.read_all(repo)[0]) == len(paths)


def test_showing_a_report_starts_no_process_but_git(repo, monkeypatch, capsys):
    started = []
    real = subprocess.Popen

    class Spy(real):
        def __init__(self, argv, *args, **kwargs):
            started.append(argv[0])
            super().__init__(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, "Popen", Spy)
    assert report.main(["--repo", str(repo), "show"]) == 0
    assert set(started) <= {"git"}


def test_prune_deletes_a_failed_runs_artifact(repo):
    artifact = receipts.store_dir(repo).parent / "junit" / "old.xml"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("x", encoding="utf-8")
    receipts.write(repo, {"kind": "lane", "lane": "c", "status": "failed", "artifact": str(artifact),
                          "ended": "2020-01-01T00:00:00+00:00"})
    assert report.main(["--repo", str(repo), "prune", "--keep-days", "30"]) == 0
    assert not artifact.exists()
