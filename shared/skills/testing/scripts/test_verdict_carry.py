"""Carry policy and refusal reasons, exercised against real commit histories."""
import json

import pytest

from test_verdict import (HERE, carry_from, commit, git, history, isolated, make_repo,
                          record_pass, run_cli, verdict)

NIT = "fix prose\n\nNit-Fixed: spelling"
POLICY = {"verdict": {"nit_paths": ["README.md"]}}


def reviewed(tmp_path, policy=POLICY):
    root = make_repo(tmp_path, testing_json=policy)
    commit(root, {"README.md": "original\n"}, "add prose")
    assert record_pass(root) == 0
    return root, git(root, "rev-parse", "HEAD")


def test_intervening_fail_blocks_carry(tmp_path, capsys):
    root, source = reviewed(tmp_path)
    commit(root, {"README.md": "intermediate\n"}, NIT)
    assert run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "bug",
                   "--category", "other") == 0
    commit(root, {"README.md": "final\n"}, NIT)
    assert carry_from(root, source) == 1
    assert "later FAIL" in capsys.readouterr().out
    assert len(history(tmp_path)) == 2


@pytest.mark.parametrize("checkout", [("--detach",), ("-b", "review")])
def test_descendant_fail_ignores_branch_label(tmp_path, capsys, checkout):
    root, source = reviewed(tmp_path)
    commit(root, {"README.md": "intermediate"}, NIT)
    git(root, "checkout", *checkout)
    record_failure(root)
    git(root, "checkout", "feat")
    commit(root, {"README.md": "final"}, NIT)
    assert_refused(tmp_path, capsys, root, source, "later FAIL")


def record_failure(root):
    assert run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "bug",
                   "--category", "other") == 0


def test_unrelated_fail_with_same_branch_label_allows_carry(tmp_path):
    root, source = reviewed(tmp_path)
    git(root, "reset", "--hard", "main")
    commit(root, {"README.md": "unrelated"}, NIT)
    record_failure(root)
    git(root, "reset", "--hard", source)
    commit(root, {"README.md": "final"}, NIT)
    assert carry_from(root, source) == 0


def test_agent_config_docs_glob():
    policy = json.loads((HERE.parents[3] / ".testing.json").read_text())["verdict"]
    assert "claude/docs/**/*.md" in policy["nit_paths"]
    assert "docs/**/*.md" not in policy["nit_paths"]
    assert {"shared/instructions.md", "shared/skills/**"} <= set(policy["never_nit"])


@pytest.mark.parametrize("deny,expected", [(False, 0), (True, 1)])
def test_actual_docs_path_respects_policy(tmp_path, capsys, deny, expected):
    path = "claude/docs/reference/index.md"
    policy = json.loads((HERE.parents[3] / ".testing.json").read_text())
    if deny:
        policy["verdict"]["never_nit"].append("claude/docs/reference/**")
    root, source = reviewed(tmp_path, policy)
    (root / path).parent.mkdir(parents=True)
    commit(root, {path: "corrected prose"}, NIT)
    assert carry_from(root, source) == expected
    if deny:
        assert f"non-nit path: {path}" in capsys.readouterr().out


def test_record_usage_names_repo_and_base():
    usage = next(line for line in verdict.__doc__.splitlines() if "verdict.py record" in line)
    assert "[--repo PATH] [--base origin/main]" in usage


@pytest.mark.parametrize("malformed", [b"{", b"null", b"\xff"])
def test_count_skips_malformed_row(tmp_path, capsys, malformed):
    root, _ = reviewed(tmp_path)
    with (tmp_path / "land-home" / "reviews.jsonl").open("ab") as log:
        log.write(malformed + b"\n")
    assert record_pass(root) == 0
    capsys.readouterr()
    assert run_cli(root, "count") == 0
    streams = capsys.readouterr()
    assert streams.out.strip() == "2"
    assert "reviews.jsonl:2" in streams.err


def test_never_nit_is_base_policy(tmp_path, capsys):
    policy = {"verdict": {"nit_paths": ["*.md"], "never_nit": ["protected.md"]}}
    root = make_repo(tmp_path, testing_json=policy)
    commit(root, {".testing.json": json.dumps({"verdict": {"nit_paths": ["*.md"]}})}, "remove exclusion")
    assert record_pass(root) == 0
    source = git(root, "rev-parse", "HEAD")
    commit(root, {"protected.md": "text"}, NIT)
    assert carry_from(root, source) == 1
    assert "non-nit path: protected.md" in capsys.readouterr().out


def test_a_permissive_base_does_not_widen_what_carries(tmp_path, capsys):
    root, source = reviewed(tmp_path)
    git(root, "checkout", "-q", "-b", "permissive", "main")
    commit(root, {".testing.json": json.dumps({"verdict": {"nit_paths": ["*.txt"]}})}, "permissive policy")
    git(root, "checkout", "-q", "feat")
    commit(root, {"other.txt": "twenty lines of code"}, NIT)
    capsys.readouterr()
    code = verdict.main(["carry", "--from", source, "--note", "x", "--repo", str(root), "--base", "permissive"])
    assert code == 1
    assert "non-nit path: other.txt" in capsys.readouterr().out
    assert len(history(tmp_path)) == 1


def test_other_repo_can_allow_shared_instructions(tmp_path):
    root, source = reviewed(tmp_path, {"verdict": {"nit_paths": ["shared/*.md"]}})
    (root / "shared").mkdir()
    commit(root, {"shared/instructions.md": "text"}, NIT)
    assert carry_from(root, source) == 0


@pytest.mark.parametrize("message", ["ordinary fix", "Nit-Fixed: subject only", "fix\n\nNit-Fixed:"])
def test_content_requires_head_trailer(tmp_path, capsys, message):
    root, source = reviewed(tmp_path)
    commit(root, {"README.md": "fixed\n"}, NIT)
    git(root, "commit", "--allow-empty", "-qm", message)
    assert carry_from(root, source) == 1
    assert "Nit-Fixed:" in capsys.readouterr().out
    assert len(history(tmp_path)) == 1


@pytest.mark.parametrize("case,reason", [
    ("binary", "binary change"), ("exec", "not a regular prose change"),
    ("rename", "non-nit path: moved.txt"),
])
def test_file_refusal_cases(tmp_path, capsys, case, reason):
    root, source = reviewed(tmp_path)
    if case == "binary":
        (root / "README.md").write_bytes(b"\x00\xff")
        git(root, "add", "README.md")
    elif case == "exec":
        git(root, "update-index", "--chmod=+x", "README.md")
    else:
        git(root, "mv", "README.md", "moved.txt")
    assert_refused(tmp_path, capsys, root, source, reason)


@pytest.mark.parametrize("case,reason", [
    ("merge-base", "merge base changed"), ("chain", "cannot chain carries"),
    ("wrong-head", "no current PASS"),
])
def test_history_refusal_cases(tmp_path, capsys, case, reason):
    root, source = reviewed(tmp_path)
    if case == "merge-base":
        git(root, "checkout", "-q", "main")
        commit(root, {"upstream.txt": "base"}, "upstream")
        git(root, "checkout", "-q", "feat")
        git(root, "merge", "--no-edit", "main")
    elif case == "chain":
        commit(root, {"README.md": "first nit"}, NIT)
        verdict.carry(root, "main", source, "first nit")
        source = git(root, "rev-parse", "HEAD")
    else:
        git(root, "commit", "--amend", "-qm", "same diff, unreviewed head")
        source = git(root, "rev-parse", "HEAD")
    assert_refused(tmp_path, capsys, root, source, reason)


def assert_refused(tmp_path, capsys, root, source, reason):
    git(root, "commit", "--allow-empty", "-qm", NIT)
    before = history(tmp_path)
    assert carry_from(root, source) == 1
    assert reason in capsys.readouterr().out
    assert history(tmp_path) == before
