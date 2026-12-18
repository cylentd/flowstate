"""Tests for verdict.py: a review verdict keyed on the branch diff's exact bytes plus the origin URL.
Run: python -m pytest shared/skills/testing/scripts/test_verdict.py

Every test builds a scratch git repo with a `main` branch and a feature branch, git's global and system
config replaced by a temp file, and the verdict directory under tmp_path. Nothing reads ~/.agent-land.
"""
import json
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import land_gate  # noqa: E402
import verdict  # noqa: E402

REQUIRED = {"verdict": {"required": True}}
LIB = "".join(f"line{n}\n" for n in range(1, 9))


def git(cwd, *args):
    out = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)
    return out.stdout.decode("utf-8").strip()


def commit(cwd, files, msg):
    for name, text in files.items():
        (pathlib.Path(cwd) / name).write_text(text, encoding="utf-8", newline="")
        git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", msg)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv(verdict.HOME_ENV, str(tmp_path / "land-home"))


def make_repo(tmp_path, testing_json=REQUIRED, feat_files=None):
    """A repo on branch `feat`, one commit ahead of `main`; main holds `.testing.json` when given.
    The feature commit edits source (`lib.py`) unless `feat_files` says otherwise."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    files = {"lib.py": LIB}
    if testing_json is not None:
        files[".testing.json"] = json.dumps(testing_json)
    commit(root, files, "base")
    git(root, "checkout", "-q", "-b", "feat")
    commit(root, feat_files or {"lib.py": LIB.replace("line5", "LINE5")}, "feat")
    return root


def run_cli(root, *args):
    return verdict.main([*args, "--repo", str(root), "--base", "main"])


def record_pass(root):
    return run_cli(root, "record", "--verdict", "pass", "--by", "reviewer", "--note", "clean")


# ---- opt-in is read from the base, never the branch ----

def test_required_true_when_base_testing_json_requires_it(tmp_path):
    assert verdict.required(make_repo(tmp_path), "main") is True


def test_required_false_when_base_has_no_testing_json(tmp_path):
    assert verdict.required(make_repo(tmp_path, testing_json=None), "main") is False


def test_required_false_when_base_block_is_absent(tmp_path):
    assert verdict.required(make_repo(tmp_path, testing_json={"tests": ["t/**"]}), "main") is False


def test_required_ignores_a_branch_that_turns_it_on(tmp_path):
    root = make_repo(tmp_path, testing_json=None)
    commit(root, {".testing.json": json.dumps(REQUIRED)}, "opt in on the branch")

    assert verdict.required(root, "main") is False


def test_a_branch_that_turns_it_off_is_still_held_to_the_base(tmp_path):
    root = make_repo(tmp_path)
    commit(root, {".testing.json": "{}"}, "opt out on the branch")

    code, _ = verdict.gate_check(root, "main", {})

    assert code == 1


# ---- check ----

def test_not_required_passes(tmp_path):
    root = make_repo(tmp_path, testing_json=None)

    assert run_cli(root, "check") == 0


def test_a_docs_only_diff_needs_no_verdict(tmp_path):
    root = make_repo(tmp_path, feat_files={"notes.md": "n\n"})

    assert run_cli(root, "check") == 0


def test_a_settings_only_diff_needs_no_verdict(tmp_path):
    root = make_repo(tmp_path, feat_files={"settings.json": "{}\n"})

    assert run_cli(root, "check") == 0


def test_missing_verdict_fails_with_the_instruction(tmp_path, capsys):
    root = make_repo(tmp_path)

    code = run_cli(root, "check")

    assert code == 1
    out = capsys.readouterr().out
    assert "reviewer" in out
    assert "verdict.py record --verdict pass --by reviewer" in out
    assert "--by owner" in out


def test_check_passes_after_a_pass_is_recorded(tmp_path):
    root = make_repo(tmp_path)
    assert record_pass(root) == 0

    assert run_cli(root, "check") == 0


def test_a_later_fail_replaces_an_earlier_pass(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_pass(root)
    run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "found a bug", "--category", "other")

    assert run_cli(root, "check") == 1
    assert "fail" in capsys.readouterr().out


def test_a_pass_after_a_fail_unblocks(tmp_path):
    root = make_repo(tmp_path)
    run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "bug", "--category", "other")
    record_pass(root)

    assert run_cli(root, "check") == 0


def test_a_content_change_voids_the_verdict(tmp_path):
    root = make_repo(tmp_path)
    record_pass(root)
    commit(root, {"lib.py": LIB.replace("line5", "LINE5").replace("line7", "LINE7")}, "more")

    assert run_cli(root, "check") == 1


def test_a_whitespace_only_change_voids_the_verdict(tmp_path):
    root = make_repo(tmp_path)
    record_pass(root)
    commit(root, {"lib.py": LIB.replace("line5", "LINE5 ")}, "trailing space")

    assert run_cli(root, "check") == 1


def test_moving_an_added_line_voids_the_verdict(tmp_path):
    root = make_repo(tmp_path, feat_files={"lib.py": LIB.replace("line2\n", "line2\nguard()\n")})
    record_pass(root)
    commit(root, {"lib.py": LIB.replace("line7\n", "line7\nguard()\n")}, "move the guard down")

    assert run_cli(root, "check") == 1


def test_renaming_source_to_a_doc_needs_a_verdict(tmp_path):
    root = make_repo(tmp_path, feat_files={"other.md": "n\n"})
    git(root, "mv", "lib.py", "notes.md")
    git(root, "commit", "-q", "-m", "rename")

    assert run_cli(root, "check") == 1


def test_an_unreadable_base_config_is_an_error_not_a_missing_file(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    real = verdict.git

    def broken_show(cwd, *args, **kw):
        if args[0] == "show":
            raise verdict.VerdictError("git show failed")
        return real(cwd, *args, **kw)

    monkeypatch.setattr(verdict, "git", broken_show)

    assert run_cli(root, "check") == 2


def test_passed_classifies_with_the_bases_config(tmp_path):
    root = make_repo(tmp_path, testing_json={**REQUIRED, "ignore": ["lib.py"]})

    assert verdict.passed(root, "main") is True


def test_a_clean_rebase_over_a_moved_context_line_keeps_the_verdict(tmp_path):
    root = make_repo(tmp_path)
    record_pass(root)
    git(root, "checkout", "-q", "main")
    commit(root, {"lib.py": "line0\n" + LIB}, "main inserts above")
    git(root, "checkout", "-q", "feat")
    git(root, "rebase", "-q", "main")

    assert run_cli(root, "check") == 0


def test_a_curly_quote_diff_records_and_checks(tmp_path):
    root = make_repo(tmp_path, feat_files={"lib.py": LIB.replace("line5", "say “hello”")})

    assert (record_pass(root), run_cli(root, "check")) == (0, 0)


def test_two_remotes_with_one_diff_get_different_keys(tmp_path):
    root = make_repo(tmp_path)
    git(root, "remote", "add", "origin", "https://example.com/a.git")
    first = verdict.diff_key(root, "main")
    git(root, "remote", "set-url", "origin", "https://example.com/b.git")

    assert verdict.diff_key(root, "main") != first


def test_a_verdict_does_not_carry_to_another_remote(tmp_path):
    root = make_repo(tmp_path)
    git(root, "remote", "add", "origin", "https://example.com/a.git")
    record_pass(root)
    git(root, "remote", "set-url", "origin", "https://example.com/b.git")

    assert run_cli(root, "check") == 1


def test_check_exits_2_on_a_bad_base(tmp_path):
    root = make_repo(tmp_path)

    assert verdict.main(["check", "--repo", str(root), "--base", "no-such-ref"]) == 2


def test_check_exits_2_on_malformed_testing_json(tmp_path):
    root = make_repo(tmp_path, testing_json=None)
    git(root, "checkout", "-q", "main")
    commit(root, {".testing.json": "{not json"}, "bad config")
    git(root, "checkout", "-q", "feat")

    assert run_cli(root, "check") == 2


# ---- the land gate row ----

def test_land_gate_runs_verdict_before_mutate_and_it_resolves():
    names = [row[0] for row in land_gate.CHECKS]

    assert names.index("verdict") == names.index("mutate") - 1
    assert land_gate.resolve("verdict", "gate_check") is verdict.gate_check


def test_gate_check_returns_the_what_to_do_lines_when_missing(tmp_path):
    root = make_repo(tmp_path)

    code, lines = verdict.gate_check(root, "main", {})

    assert code == 1
    assert any("--by owner" in ln for ln in lines)


# ---- record ----

def test_record_stores_one_json_file_with_the_fields(tmp_path):
    root = make_repo(tmp_path)

    record_pass(root)

    files = list((tmp_path / "land-home" / "verdicts").glob("*.json"))
    assert len(files) == 1
    rec = json.loads(files[0].read_text(encoding="utf-8"))
    assert rec["verdict"] == "pass"
    assert rec["by"] == "reviewer"
    assert rec["note"] == "clean"
    assert rec["branch"] == "feat"
    assert rec["head"] == git(root, "rev-parse", "HEAD")
    assert pathlib.Path(rec["repo"]).resolve() == root.resolve()
    assert rec["time"].endswith("Z")


def test_record_twice_for_the_same_diff_keeps_one_file(tmp_path):
    root = make_repo(tmp_path)
    record_pass(root)
    run_cli(root, "record", "--verdict", "fail", "--by", "owner", "--note", "no", "--category", "other")

    files = list((tmp_path / "land-home" / "verdicts").glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["verdict"] == "fail"


def test_record_keeps_repo_identity_after_worktree_removal(tmp_path):
    root = make_repo(tmp_path)
    tree = tmp_path / "review"
    git(root, "worktree", "add", "-b", "review", str(tree))
    record_pass(tree)
    git(root, "worktree", "remove", str(tree))

    path, = (tmp_path / "land-home" / "verdicts").glob("*.json")
    identity = json.loads(path.read_text(encoding="utf-8")).get("git_common_dir")
    assert identity == git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")


def test_record_rejects_an_unknown_verdict(tmp_path):
    root = make_repo(tmp_path)

    with pytest.raises(SystemExit) as exc:
        run_cli(root, "record", "--verdict", "maybe", "--by", "reviewer", "--note", "x")

    assert exc.value.code == 2


# ---- passed ----

def test_passed_is_true_when_not_required(tmp_path):
    assert verdict.passed(make_repo(tmp_path, testing_json=None), "main") is True


def test_passed_is_false_until_a_pass_is_recorded(tmp_path):
    root = make_repo(tmp_path)
    before = verdict.passed(root, "main")
    record_pass(root)

    assert (before, verdict.passed(root, "main")) == (False, True)


def test_the_home_env_var_unset_defaults_under_the_user_home(monkeypatch):
    monkeypatch.delenv(verdict.HOME_ENV)

    assert verdict.verdict_dir() == pathlib.Path.home() / ".agent-land" / "verdicts"


def history(tmp_path):
    log = tmp_path / "land-home" / "reviews.jsonl"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_fail_then_pass_keeps_both_records_for_one_key(tmp_path):
    root = make_repo(tmp_path)
    run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "bug", "--category", "other")
    record_pass(root)

    records = history(tmp_path)
    key = verdict.diff_key(root, "main")
    assert [(rec["key"], rec["verdict"]) for rec in records] == [(key, "fail"), (key, "pass")]
    assert records[0]["categories"] == ["other"]
    assert run_cli(root, "check") == 0


def carry_from(root, reviewed_head):
    return run_cli(root, "carry", "--from", reviewed_head, "--note", "fixed nit")


@pytest.mark.parametrize("path", ["lib.py", "SKILL.md", "docs/CLAUDE.md", "docs/AGENTS.md",
                                  "shared/instructions.md", "shared/skills/example.md"])
def test_carry_refuses_non_nit_paths(tmp_path, capsys, path):
    cfg = {"verdict": {"required": True, "nit_paths": ["**/*.md", "*.md"],
                       "never_nit": ["shared/instructions.md", "shared/skills/**"]}}
    root = make_repo(tmp_path, testing_json=cfg)
    reviewed_head = git(root, "rev-parse", "HEAD")
    record_pass(root)
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    commit(root, {path: "changed\n"}, "not a nit")

    assert carry_from(root, reviewed_head) == 1
    assert f"non-nit path: {path}" in capsys.readouterr().out
    assert len(history(tmp_path)) == 1


def reviewed_doc_change(tmp_path, lines):
    root = make_repo(tmp_path, testing_json={"verdict": {"required": True, "nit_paths": ["README.md"]}})
    reviewed_head = git(root, "rev-parse", "HEAD")
    record_pass(root)
    commit(root, {"README.md": "line\n" * lines}, "doc change\n\nNit-Fixed: spelling")
    return root, reviewed_head


def test_carry_passes_at_20(tmp_path):
    root, reviewed_head = reviewed_doc_change(tmp_path, 20)
    assert carry_from(root, reviewed_head) == 0
    assert run_cli(root, "check") == 0
    assert history(tmp_path)[-1]["carried_from"] == reviewed_head


def test_carry_refuses_at_21(tmp_path, capsys):
    root, reviewed_head = reviewed_doc_change(tmp_path, 21)
    assert carry_from(root, reviewed_head) == 1
    assert "21 changed lines exceeds the 20-line limit" in capsys.readouterr().out
    assert len(history(tmp_path)) == 1


@pytest.fixture
def panel_with_carry(tmp_path):
    root = make_repo(tmp_path)
    reviewed_head = git(root, "rev-parse", "HEAD")
    assert run_cli(root, "record", "--verdict", "pass", "--by", "reviewer", "--note", "panel", "--panel") == 0
    git(root, "commit", "--amend", "-q", "-m", "feat amended")
    assert carry_from(root, reviewed_head) == 0
    assert run_cli(root, "check") == 0
    return root, reviewed_head


def test_panel_counts_once_and_message_only_carry_counts_zero(panel_with_carry, capsys):
    root, _ = panel_with_carry
    git(root, "checkout", "-q", "-b", "other-item")
    record_pass(root)
    git(root, "checkout", "-q", "feat")

    capsys.readouterr()
    assert run_cli(root, "count") == 0
    assert capsys.readouterr().out.strip() == "1"
    assert history(root.parent)[-1]["branch"] == "other-item"


def test_message_only_carry_logs_both_heads_and_panel_marker(panel_with_carry):
    root, reviewed_head = panel_with_carry
    panel, carry = history(root.parent)
    assert panel["panel"] is True
    assert carry["carried_from"] == reviewed_head
    assert carry["head"] != reviewed_head


def test_carry_refuses_to_turn_a_fail_into_a_pass(tmp_path, capsys):
    root = make_repo(tmp_path)
    reviewed_head = git(root, "rev-parse", "HEAD")
    run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", "bug", "--category", "other")
    git(root, "commit", "--amend", "-q", "-m", "feat amended")

    assert carry_from(root, reviewed_head) == 1
    assert "no current PASS" in capsys.readouterr().out
    assert run_cli(root, "check") == 1
