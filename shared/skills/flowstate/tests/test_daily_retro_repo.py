"""`daily-retro` counts only the records of the repository whose PRs it divides by."""
from datetime import timedelta

import pytest

from _daily_retro_helpers import (  # noqa: F401  (isolate_land_home is an autouse fixture)
    NOW, REPO, _base_ledger, _iso, _pr_node, _write_verdict, _write_wake_log, isolate_land_home,
)

from flowstate_core import daily_retro


def _idle(scope: str) -> dict:
    return {"kind": "idle", "scope": scope, "session": f"t3:{scope}", "queued": 1, "items": []}


def test_repo_filter_scopes_workers_and_status_context_failures():
    data = _base_ledger()
    for name, scope in (("a-demo", REPO), ("a-other", "other-app")):
        data["attempts"][name] = {"task": name, "stage": "build", "outcome": "open", "expected": {"scope": scope},
                                  "started": _iso(timedelta(hours=-5))}
    pr = _pr_node(9, timedelta(hours=-1), [])
    pr["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["contexts"]["nodes"] = [
        {"__typename": "StatusContext", "context": "lint", "state": "ERROR"}]
    report = daily_retro.build_report(data, NOW, repo=REPO, github_prs=[pr])
    assert [row["attempt"] for row in report["stalled_workers"]] == ["a-demo"]
    assert report["windows"]["24h"]["failed_check_rate_per_landed_pr"]["value"] == 1.0


def test_github_repo_filters_rates_and_incidents_to_same_repo(tmp_path):
    data = _base_ledger()
    for name, issue, folder in (("i1", 10, REPO), ("i2", 10, REPO), ("o1", 99, "other"), ("o2", 99, "other")):
        data["incidents"][name] = {"event_at": _iso(timedelta(days=-1)), "owning_issue": issue,
                                   "project": f"/work/{folder}/.git", "impact": name}
    wake = _write_wake_log(tmp_path / "wake.log", [(timedelta(hours=-2), _idle(REPO)),
                                                   (timedelta(hours=-3), _idle("other"))])
    _write_verdict(tmp_path / "verdicts", "v1", timedelta(hours=-2), "fail", ["bug"])
    _write_verdict(tmp_path / "verdicts", "v2", timedelta(hours=-2), "fail", ["bug"], repo="other")
    r = daily_retro.build_report(data, NOW, github_repo=f"org/{REPO}", wake_log=wake, verdicts_dir=tmp_path / "verdicts",
                                 github_prs=[_pr_node(1, timedelta(hours=-1), ["SUCCESS"])])
    assert r["windows"]["24h"]["stalls_per_landed_pr"]["value"] == 1.0
    assert r["windows"]["24h"]["failed_review_rate_per_landed_pr"]["value"] == 1.0
    assert [x["root_cause"] for x in r["p1_promotion_flags"]] == ["incident:issue-10"]


@pytest.mark.parametrize("selector", [{"github_repo": f"org/{REPO}"}, {"repo": "demo-world"}],
                         ids=["by-github-repo", "by-sibling-scope"])
def test_every_scope_bound_to_the_repository_counts(tmp_path, selector):
    data = _base_ledger()
    data["conductors"]["demo-world"] = {"session": "t3:l2", "project_binding": f"/repos/{REPO}/.git"}
    wake = _write_wake_log(tmp_path / "wake.log", [(timedelta(hours=-2), _idle("demo-world")),
                                                   (timedelta(hours=-3), _idle(REPO))])
    prs = [_pr_node(1, timedelta(hours=-1), ["SUCCESS"])]
    report = daily_retro.build_report(data, NOW, github_prs=prs, wake_log=wake, **selector)
    assert report["windows"]["24h"]["stalls_per_landed_pr"]["value"] == 2.0


def test_repo_argument_naming_another_repository_than_the_prs_leaves_pr_metrics_unknown():
    data = _base_ledger()
    data["conductors"]["other"] = {"session": "t3:l2"}
    report = daily_retro.build_report(data, NOW, repo="other", github_repo=f"org/{REPO}",
                                      github_prs=[_pr_node(1, timedelta(hours=-1), ["FAILURE"])])
    w24 = report["windows"]["24h"]
    assert w24["landed_prs"]["status"] == "unknown"
    assert w24["failed_check_rate_per_landed_pr"]["status"] == "unknown"


def test_repository_flowstate_does_not_track_reports_unknown_not_zero(tmp_path):
    wake = _write_wake_log(tmp_path / "wake.log", [])
    (tmp_path / "verdicts").mkdir()
    report = daily_retro.build_report(
        _base_ledger(), NOW, github_repo="org/unregistered", wake_log=wake, verdicts_dir=tmp_path / "verdicts",
        github_prs=[_pr_node(1, timedelta(hours=-1), ["SUCCESS"])])
    w24 = report["windows"]["24h"]
    assert w24["stalls_per_landed_pr"]["status"] == "unknown"
    assert w24["failed_review_rate_per_landed_pr"]["status"] == "unknown"


@pytest.mark.parametrize("checkout", [f"/repos/{REPO}/.claude/worktrees/feat", f"/home/u/.t3/worktrees/{REPO}/t3-feat",
                                      f"/repos/{REPO}-worktrees/feat"])
def test_verdict_naming_a_worktree_checkout_counts_for_its_repository(tmp_path, checkout):
    data = _base_ledger()
    data["conductors"][REPO]["project_binding"] = f"/repos/{REPO}/.git"
    _write_verdict(tmp_path / "verdicts", "v1", timedelta(hours=-2), "fail", ["bug"], repo=checkout)
    report = daily_retro.build_report(data, NOW, repo=REPO, verdicts_dir=tmp_path / "verdicts",
                                      github_prs=[_pr_node(1, timedelta(hours=-1), ["SUCCESS"])])
    assert report["windows"]["24h"]["failed_review_rate_per_landed_pr"]["value"] == 1.0


def test_multi_repo_ledger_without_pr_repo_marks_cross_repo_rates_unknown(tmp_path):
    data = _base_ledger()
    data["conductors"]["other"] = {"session": "t3:l2", "seen": _iso(timedelta(minutes=-5))}
    wake_log = _write_wake_log(tmp_path / "wake.log", [(timedelta(hours=-2), _idle("other"))])
    _write_verdict(tmp_path / "verdicts", "v-other", timedelta(hours=-2), "fail", ["bug"], repo="other")
    report = daily_retro.build_report(
        data, NOW, github_prs=[_pr_node(1, timedelta(hours=-1), ["SUCCESS"])],
        wake_log=wake_log, verdicts_dir=tmp_path / "verdicts",
    )
    assert report["windows"]["24h"]["stalls_per_landed_pr"]["status"] == "unknown"
    assert report["windows"]["24h"]["failed_review_rate_per_landed_pr"]["status"] == "unknown"


def test_incident_matches_conductor_project_binding_when_folder_differs():
    data = _base_ledger()
    data["conductors"][REPO]["project_binding"] = "/repos/custom-dir/.git"
    for name, issue, folder in (("i1", 7, "custom-dir"), ("i2", 7, "custom-dir"),
                                ("x1", 8, "other-dir"), ("x2", 8, "other-dir")):
        data["incidents"][name] = {"event_at": _iso(timedelta(days=-1)), "owning_issue": issue,
                                   "project": f"/repos/{folder}/.git", "impact": name}
    report = daily_retro.build_report(data, NOW, repo=REPO, offline=True)
    assert [row["root_cause"] for row in report["p1_promotion_flags"]] == ["incident:issue-7"]


def _from(slug: str | None, number: int, conclusion: str = "SUCCESS") -> dict:
    node = _pr_node(number, timedelta(hours=-1), [conclusion])
    return {**node, "url": f"https://github.com/{slug}/pull/{number}"} if slug else node


@pytest.mark.parametrize("selector", [{"repo": REPO}, {"github_repo": f"org/{REPO}"}], ids=["repo", "github-repo"])
def test_pr_export_holding_two_repositories_counts_only_the_requested_one(selector):
    prs = [_from(f"org/{REPO}", 1), _from("org/other", 2, "FAILURE")]
    w24 = daily_retro.build_report(_base_ledger(), NOW, github_prs=prs, **selector)["windows"]["24h"]
    assert w24["landed_prs"]["value"] == 1
    assert w24["failed_check_rate_per_landed_pr"]["value"] == 0.0


@pytest.mark.parametrize("slugs,selector", [
    ([f"org/{REPO}", "org/other"], {}),
    ([f"org/{REPO}", None], {"repo": REPO}),
    ([f"org/{REPO}", f"fork/{REPO}"], {"repo": REPO}),
    (["org/other", "org/third"], {"repo": REPO}),
    (["org/other"], {"github_repo": f"org/{REPO}"}),
], ids=["no-repo-requested", "unlabelled-pr", "same-name-two-owners", "requested-absent", "other-repo-only"])
def test_pr_export_that_cannot_be_filtered_leaves_landed_prs_unknown(slugs, selector):
    prs = [_from(slug, number) for number, slug in enumerate(slugs, 1)]
    w24 = daily_retro.build_report(_base_ledger(), NOW, github_prs=prs, **selector)["windows"]["24h"]
    assert (w24["landed_prs"]["status"], w24["landed_prs"]["value"]) == ("unknown", None)
