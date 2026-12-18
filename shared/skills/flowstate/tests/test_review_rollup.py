"""Exercise the rollup and real ledger commands against a temporary store."""
import json

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

FIXED_CLOCK = (
    "import sys; from datetime import datetime; sys.path.insert(0, sys.argv.pop(1)); "
    "from review_rollup import main; "
    "raise SystemExit(main(sys.argv[1:], now=datetime.fromisoformat('2026-11-26T09:00:00+00:00')))"
)


@pytest.fixture
def execute(tmp_path, installed_home, repo):
    env = {**sandbox_env(installed_home), "AGENT_LAND_HOME": str(tmp_path / "land")}

    def run_rollup(*args, as_json=True):
        flags = ["--json"] if as_json else []
        done = run(["-c", FIXED_CLOCK, FLOWSTATE / "scripts", *flags, *args], env, repo)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout) if as_json else done.stdout

    return run_rollup


@pytest.fixture
def write(tmp_path, repo):
    verdicts = tmp_path / "land" / "verdicts"
    verdicts.mkdir(parents=True)

    def write_verdict(key, **fields):
        verdict = {"repo": str(repo), "verdict": "fail", "by": "reviewer", "branch": "feature",
                   "time": "2026-11-25T09:00:00Z", "note": f"Finding {key}", **fields}
        (verdicts / f"{key}.json").write_text(json.dumps(verdict), encoding="utf-8")

    return write_verdict


def items(ledger):
    return json.loads(ledger("list", "--json").stdout)


def test_counts_in_window_reviewer_fails_across_repos(execute, write, tmp_path):
    write("boundary", time="2026-11-19T09:00:00Z", categories=["self_check", "test_failure", "self_check"])
    write("recent", categories=["self_check"])
    write("old", time="2026-11-19T08:59:59Z", categories=["other"])
    write("future", time="2026-11-26T09:00:01Z", categories=["other"])
    write("pass", verdict="pass", categories=["other"])
    write("owner", by="owner", categories=["other"])
    write("different-repo", repo=str(tmp_path), categories=["other"])

    assert execute()["counts"] == {"self_check": 2, "test_failure": 1, "other": 1}
    assert execute("--days", "1")["counts"] == {"self_check": 1, "other": 1}


@pytest.mark.parametrize("identities,expected", [
    ([1, 2], []), ([1, 1, 1], []), ([1, 1, 2], ["self_check"]),
])
def test_requires_three_fails_across_two_items(execute, write, ledger, identities, expected):
    for index, item_id in enumerate(identities):
        write(index, item_id=item_id, branch=f"branch-{index}", categories=["self_check"])

    result = execute()
    assert result["counts"] == {"self_check": len(identities)}
    assert result["qualifying"] == expected
    assert len(items(ledger)) == len(expected)


@pytest.mark.parametrize("branches,expected", [
    (["one", "one", "one"], []), (["one", "one", "two"], ["self_check"]),
    (["HEAD", "HEAD", "HEAD"], ["self_check"]),
])
def test_uses_branch_or_diff_key_when_item_is_missing(execute, write, branches, expected):
    for index, branch in enumerate(branches):
        write(index, branch=branch, categories=["self_check"])

    result = execute("--dry-run")
    assert result["counts"] == {"self_check": 3}
    assert result["qualifying"] == expected


def test_counts_other_and_legacy_fails_without_filing(execute, write, ledger):
    for index in range(3):
        write(f"other-{index}", branch=f"branch-{index}", categories=["other"])
        write(f"legacy-{index}", branch=f"branch-{index}")

    result = execute()
    assert result["counts"] == {"other": 3, "uncategorised": 3}
    assert result["qualifying"] == []
    assert items(ledger) == []


@pytest.fixture
def ranked_categories(write):
    for index in range(6):
        categories = ["self_check", "docs_copy"] if index < 3 else ["self_check"]
        write(index, branch=f"branch-{index}", categories=categories)


def test_files_only_the_top_category_with_five_examples(execute, ledger, ranked_categories, repo):
    assert execute()["qualifying"] == ["self_check", "docs_copy"]
    (item,) = items(ledger)
    assert item["repo"] == "agent-config"
    assert item["from"] == "rollup"
    assert item["title"] == "Review rollup: 6 FAILs in self_check over 7 days; propose one additive lint"
    assert item["note"].splitlines() == [f"- [{repo.name}] Finding {index}" for index in range(5)]


def test_identical_branch_names_in_different_repos_are_distinct(execute, write, ledger, tmp_path):
    for index in range(3):
        project = tmp_path / ("alpha" if index < 2 else "beta")
        write(index, repo=str(project), git_common_dir=str(project / ".git"), categories=["self_check"])

    assert execute()["ledger_item"] == 1
    (item,) = items(ledger)
    assert item["repo"] == "agent-config"
    assert item["note"].splitlines() == ["- [alpha] Finding 0", "- [alpha] Finding 1", "- [beta] Finding 2"]


@pytest.mark.parametrize("state", ["queued", "running", "blocked", "needs-david"])
def test_skips_open_top_category_and_files_only_the_next(execute, ledger, ranked_categories, state):
    assert execute()["ledger_item"] == 1
    assert ledger("set", "1", "--state", state).returncode == 0

    result = execute()

    assert result["qualifying"] == ["self_check", "docs_copy"]
    assert result["ledger_item"] == 2
    assert {item["id"]: item["once_key"] for item in items(ledger)} == {
        1: "review-rollup:self_check", 2: "review-rollup:docs_copy",
    }


@pytest.mark.parametrize("state", ["landed", "dropped"])
def test_refiles_top_category_after_its_previous_item_closes(execute, ledger, ranked_categories, state):
    assert execute()["ledger_item"] == 1
    assert ledger("set", "1", "--state", state).returncode == 0

    assert execute()["ledger_item"] == 2
    assert {item["id"]: (item["state"], item["once_key"]) for item in items(ledger)} == {
        1: (state, "review-rollup:self_check"), 2: ("queued", "review-rollup:self_check"),
    }


def test_text_reports_filed_vs_existing_without_duplicate(execute, write, ledger):
    for index in range(3):
        write(index, branch=f"branch-{index}", categories=["self_check"])

    assert execute(as_json=False).splitlines()[-1] == "Ledger item filed: #1"
    write("new", branch="new", categories=["self_check"])
    assert execute(as_json=False).splitlines()[-1] == "Ledger item existing: #1"
    assert len(items(ledger)) == 1


def test_once_key_requires_once(ledger):
    result = ledger("add", "--repo", "agent-config", "--title", "Test", "--once-key", "same")

    assert result.returncode == 2
    assert "--once-key requires --once" in result.stderr
    assert items(ledger) == []


def test_once_key_is_scoped_to_the_repo(ledger):
    for repo in ("other-repo", "agent-config"):
        assert ledger("add", "--repo", repo, "--title", "Test", "--once", "--once-key", "same").returncode == 0

    assert {item["id"]: item["repo"] for item in items(ledger)} == {1: "other-repo", 2: "agent-config"}


def test_dry_run_reports_the_candidate_without_writing(execute, write, repo, tmp_path):
    for index in range(3):
        write(index, branch=f"branch-{index}", categories=["self_check"])
    log = tmp_path / "rollup.log"

    result = execute("--dry-run", "--log", str(log))

    assert result["qualifying"] == ["self_check"]
    assert result["ledger_item"] is None
    assert not (repo / ".flowstate").exists()
    assert not log.exists()


def test_scheduled_run_logs_even_if_no_category_qualifies(execute, write, tmp_path):
    write("report-only", categories=["other"])
    log = tmp_path / "logs" / "rollup.log"

    result = execute("--log", str(log))

    assert result["counts"] == {"other": 1}
    assert result["ledger_item"] is None
    assert json.loads(log.read_text(encoding="utf-8")) == {"time": "2026-11-26T09:00:00+00:00", **result}
