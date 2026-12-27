"""`daily-retro` GitHub query: pagination, truncation, incomplete answers and failed-check counting."""
from datetime import timedelta
import json

import pytest

from _daily_retro_helpers import (  # noqa: F401  (isolate_land_home is an autouse fixture)
    NOW, REPO, _base_ledger, _page, _pr_node, _replay, isolate_land_home,
)

from flowstate_core import daily_retro

CUTOFF = NOW - timedelta(days=7)


def _window(prs) -> dict:
    return daily_retro.build_report(_base_ledger(), NOW, repo=REPO, github_prs=prs)["windows"]["24h"]


def test_github_fetch_uses_single_batched_graphql_request():
    run = _replay(_page([_pr_node(10, timedelta(hours=-1), ["SUCCESS"])]))
    prs = daily_retro.fetch_github_prs("demo-org/demo-repo", runner=run)
    assert len(run.calls) == 1
    assert run.calls[0][:3] == ["gh", "api", "graphql"]
    assert [pr["number"] for pr in prs] == [10]


def test_github_fetch_paginates_prs_and_contexts_sequentially():
    pr1, runs = _history_pr(1)
    pr1["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["pageInfo"] = {
        "hasNextPage": True, "endCursor": "ctx1"}
    late = {"__typename": "CheckRun", "id": "late", "name": "ci-late", "conclusion": "FAILURE"}
    runs["nodes"].append(late)
    run = _replay(_page([pr1], next_cursor="p1"), _page([_history_pr(2)[0]]),
                  {"data": {"repository": {"object": {"statusCheckRollup": {"contexts": {
                      "pageInfo": {"hasNextPage": False}, "nodes": [late]}}}}}})
    w24 = _window(daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=run))
    assert (len(run.calls), w24["landed_prs"]["value"]) == (3, 2)
    assert w24["failed_check_rate_per_landed_pr"]["value"] == 0.5


def test_github_fetch_paginates_pr_commits_sequentially():
    pr1, _ = _history_pr(1)
    pr1["commits"]["pageInfo"] = {"hasNextPage": True, "endCursor": "cm1"}
    later = _history_pr(1, "FAILURE")[0]["commits"]["nodes"]
    later[0]["commit"]["oid"] = "head"
    run = _replay(_page([pr1]), {"data": {"repository": {"pullRequest": {"commits": {
        "pageInfo": {"hasNextPage": False}, "nodes": later}}}}})
    w24 = _window(daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=run))
    assert len(run.calls) == 2
    assert w24["failed_check_rate_per_landed_pr"]["value"] == 1.0


def test_follow_up_page_that_reports_errors_leaves_failed_check_rate_unknown():
    pr1, _ = _history_pr(1)
    pr1["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["pageInfo"] = {
        "hasNextPage": True, "endCursor": "ctx1"}
    partial = {"data": {"repository": {"object": {"statusCheckRollup": {"contexts": {
        "pageInfo": {"hasNextPage": False}, "nodes": []}}}}}, "errors": [{"message": "timeout"}]}
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=_replay(_page([pr1]), partial))
    assert _window(prs)["failed_check_rate_per_landed_pr"]["status"] == "unknown"


@pytest.mark.parametrize("payload", [
    {**_page([_pr_node(1, timedelta(hours=-1), ["SUCCESS"])]), "errors": [{"message": "partial"}]},
    _page([_pr_node(1, timedelta(hours=-1), ["SUCCESS"]), None]),
    _page([_pr_node(1, timedelta(hours=-1), ["SUCCESS"]), {**_pr_node(2, timedelta(0), []), "mergedAt": None}]),
], ids=["errors-beside-data", "null-pr-node", "pr-without-merge-time"])
def test_incomplete_github_answer_makes_landed_prs_unknown(payload):
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=_replay(payload))
    landed = _window(prs)["landed_prs"]
    assert (landed["status"], landed["value"]) == ("unknown", None)


def test_github_fetch_stops_early_once_updated_at_passes_cutoff():
    old_pr = _pr_node(1, timedelta(days=-10), ["SUCCESS"], updated_delta=timedelta(days=-9))
    run = _replay(_page([old_pr], next_cursor="p1"))
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=run)
    assert len(run.calls) == 1
    assert _window(prs)["landed_prs"]["value"] == 0


def test_truncated_github_pr_list_marks_landed_prs_and_rates_unknown(tmp_path):
    gh_file = tmp_path / "truncated.json"
    gh_file.write_text(json.dumps(_page([_pr_node(1, timedelta(hours=-1), ["SUCCESS"])], next_cursor="p1")),
                       encoding="utf-8")
    w24 = _window(daily_retro.load_github_prs(gh_file))
    assert w24["landed_prs"]["status"] == "unknown"
    assert w24["failed_check_rate_per_landed_pr"]["status"] == "unknown"
    assert "truncated" in w24["landed_prs"]["missing"].lower()


def test_failed_check_rate_counts_failures_on_earlier_pr_commits():
    pr1 = _pr_node(1, timedelta(hours=-2), ["SUCCESS"])
    pr1["commits"]["nodes"][:0] = _pr_node(1, timedelta(hours=-2), ["FAILURE"])["commits"]["nodes"]
    metric = _window([pr1, _pr_node(2, timedelta(hours=-1), ["SUCCESS"])])["failed_check_rate_per_landed_pr"]
    assert metric["status"] == "ok"
    assert (metric["failed_checks"], metric["value"]) == (1, 0.5)


def test_partial_check_data_on_one_pr_makes_failed_check_rate_unknown():
    prs = [_pr_node(1, timedelta(hours=-2), ["SUCCESS"]), _pr_node(2, timedelta(hours=-1), None)]
    check = _window(prs)["failed_check_rate_per_landed_pr"]
    assert check["status"] == "unknown"
    assert check["value"] is None


def test_head_commit_without_checks_makes_failed_check_rate_unknown():
    pr = _pr_node(1, timedelta(hours=-1), ["SUCCESS"])
    pr["commits"]["nodes"].append({"commit": {"oid": "head", "statusCheckRollup": None}})
    assert _window([pr])["failed_check_rate_per_landed_pr"]["status"] == "unknown"


def _history_pr(number=4, conclusion="SUCCESS"):
    pr = _pr_node(number, timedelta(hours=-1), [conclusion])
    pr["commits"]["pageInfo"] = {"hasNextPage": False}
    commit = pr["commits"]["nodes"][0]["commit"]
    commit["statusCheckRollup"]["contexts"]["pageInfo"] = {"hasNextPage": False}
    latest = commit["statusCheckRollup"]["contexts"]["nodes"][0]
    latest["id"] = f"{number}-{conclusion}"
    runs = {"pageInfo": {"hasNextPage": False}, "nodes": [latest]}
    commit["checkSuites"] = {"pageInfo": {"hasNextPage": False}, "nodes": [{"allRuns": runs}]}
    return pr, runs


def test_overlapping_commit_pages_count_run_once():
    pr, _ = _history_pr(1, "FAILURE")
    pr["commits"]["pageInfo"] = {"hasNextPage": True, "endCursor": "cm1"}
    run = _replay(_page([pr]), {"data": {"repository": {"pullRequest": {
        "commits": _history_pr(1, "FAILURE")[0]["commits"]}}}})
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", runner=run)
    assert _window(prs)["failed_check_rate_per_landed_pr"]["failed_checks"] == 1


def test_missing_graphql_commit_page_info_cannot_prove_zero():
    pr, _ = _history_pr()
    del pr["commits"]["pageInfo"]
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", runner=_replay(_page([pr])))
    assert _window(prs)["failed_check_rate_per_landed_pr"]["value"] is None


def test_missing_graphql_pr_page_info_cannot_prove_zero():
    payload = _page([])
    del payload["data"]["repository"]["pullRequests"]["pageInfo"]
    prs = daily_retro.fetch_github_prs(f"org/{REPO}", runner=_replay(payload))
    assert _window(prs)["landed_prs"]["value"] is None


def test_history_counts_distinct_attempts_once_across_overlapping_pages():
    pr, runs = _history_pr()
    earlier = _history_pr(4, "FAILURE")[0]["commits"]["nodes"][0]
    earlier["commit"]["oid"] = "earlier"
    pr["commits"]["nodes"].insert(0, earlier)
    failed = dict(runs["nodes"][0], id="first", conclusion="FAILURE")
    runs["nodes"].extend([failed, failed, dict(failed, id="retry")])
    old = _pr_node(9, timedelta(days=-2), ["FAILURE"], updated_delta=timedelta(0))
    run = _replay(_page([pr, old], next_cursor="next"), _page([pr]))
    window = _window(daily_retro.fetch_github_prs(f"org/{REPO}", runner=run))
    metric = window["failed_check_rate_per_landed_pr"]
    assert window["landed_prs"]["value"] == 1
    assert (metric["failed_checks"], metric["value"]) == (3, 3.0)
    assert "checkType: ALL" in run.calls[0][4]


@pytest.mark.parametrize("problem", [
    None, {"pageInfo": {"hasNextPage": True}}, {"nodes": []},
    {"nodes": [{"id": "4-SUCCESS", "name": "ci-0", "conclusion": "SUCCESS"},
               {"id": "other", "name": "ci-0", "conclusion": "INVALID"}]},
    {"nodes": [{"id": "4-SUCCESS", "name": "ci-0", "conclusion": "FAILURE"}]},
], ids=["latest-only", "truncated", "missing-latest", "invalid", "conflict"])
def test_partial_run_history_keeps_landed_count_but_cannot_prove_zero(tmp_path, problem):
    pr, runs = _history_pr()
    if problem is None:
        del pr["commits"]["nodes"][0]["commit"]["checkSuites"]
    else:
        runs.update(problem)
    path = tmp_path / "github.json"
    path.write_text(json.dumps(_page([pr])))
    window = _window(daily_retro.load_github_prs(path))
    assert window["landed_prs"]["value"] == 1
    metric = window["failed_check_rate_per_landed_pr"]
    assert (metric["status"], metric["value"], metric["failed_checks"]) == ("unknown", None, None)
    assert "history" in metric["missing"]


def test_update_without_merge_time_does_not_establish_window():
    pr, _ = _history_pr()
    del pr["mergedAt"]
    assert _window([pr])["landed_prs"]["status"] == "unknown"


@pytest.mark.parametrize("bad", [{"conclusion": "BOGUS"}, {"status": "COMPLETED"}, {"state": "UNKNOWN"}])
def test_invalid_exported_verdict_cannot_prove_zero(bad):
    pr = _pr_node(1, timedelta(hours=-1), [])
    pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"].append(bad)
    assert _window([pr])["failed_check_rate_per_landed_pr"]["status"] == "unknown"


def test_export_deduplicates_context_ids_without_combining_retries():
    pr = _pr_node(1, timedelta(hours=-1), ["FAILURE"])
    contexts = pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]
    failed = dict(contexts["nodes"][0], id="a")
    contexts["nodes"] = [failed, failed, dict(failed, id="b")]
    assert _window([pr])["failed_check_rate_per_landed_pr"]["failed_checks"] == 2


@pytest.mark.parametrize("commits_trunc,contexts_trunc", [(True, False), (False, True)])
def test_truncated_commits_or_contexts_make_failed_check_rate_unknown(commits_trunc, contexts_trunc):
    pr = _pr_node(1, timedelta(hours=-1), ["SUCCESS"])
    pr["commits"]["pageInfo"] = {"hasNextPage": commits_trunc, "endCursor": "c1"}
    pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["pageInfo"] = {
        "hasNextPage": contexts_trunc, "endCursor": "x1",
    }
    assert _window([pr])["failed_check_rate_per_landed_pr"]["status"] == "unknown"
