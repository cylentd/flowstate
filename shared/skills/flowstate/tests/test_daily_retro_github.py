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
    pr1 = _pr_node(1, timedelta(hours=-2), ["SUCCESS"])
    pr1["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["pageInfo"] = {
        "hasNextPage": True, "endCursor": "ctx1"}
    late = {"__typename": "CheckRun", "name": "ci-late", "conclusion": "FAILURE"}
    run = _replay(_page([pr1], next_cursor="p1"), _page([_pr_node(2, timedelta(hours=-1), ["SUCCESS"])]),
                  {"data": {"repository": {"object": {"statusCheckRollup": {"contexts": {
                      "pageInfo": {"hasNextPage": False}, "nodes": [late]}}}}}})
    w24 = _window(daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=run))
    assert (len(run.calls), w24["landed_prs"]["value"]) == (3, 2)
    assert w24["failed_check_rate_per_landed_pr"]["value"] == 0.5


def test_github_fetch_paginates_pr_commits_sequentially():
    pr1 = _pr_node(1, timedelta(hours=-2), ["SUCCESS"])
    pr1["commits"]["pageInfo"] = {"hasNextPage": True, "endCursor": "cm1"}
    later = _pr_node(1, timedelta(hours=-2), ["FAILURE"])["commits"]["nodes"]
    run = _replay(_page([pr1]), {"data": {"repository": {"pullRequest": {"commits": {
        "pageInfo": {"hasNextPage": False}, "nodes": later}}}}})
    w24 = _window(daily_retro.fetch_github_prs(f"org/{REPO}", cutoff=CUTOFF, runner=run))
    assert len(run.calls) == 2
    assert w24["failed_check_rate_per_landed_pr"]["value"] == 1.0


def test_follow_up_page_that_reports_errors_leaves_failed_check_rate_unknown():
    pr1 = _pr_node(1, timedelta(hours=-2), ["SUCCESS"])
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


@pytest.mark.parametrize("commits_trunc,contexts_trunc", [(True, False), (False, True)])
def test_truncated_commits_or_contexts_make_failed_check_rate_unknown(commits_trunc, contexts_trunc):
    pr = _pr_node(1, timedelta(hours=-1), ["SUCCESS"])
    pr["commits"]["pageInfo"] = {"hasNextPage": commits_trunc, "endCursor": "c1"}
    pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["pageInfo"] = {
        "hasNextPage": contexts_trunc, "endCursor": "x1",
    }
    assert _window([pr])["failed_check_rate_per_landed_pr"]["status"] == "unknown"
