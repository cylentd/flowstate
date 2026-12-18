"""`verdict.py fails`: every FAIL in the repo's review history, one JSON object per line."""
import json

import pytest

from test_verdict import git, history, isolated, make_repo, record_pass, run_cli, verdict  # noqa: F401

FIELDS = ["time", "key", "head", "base", "branch", "by", "panel", "categories", "note", "item"]


def record_fail(root, note, *extra):
    assert run_cli(root, "record", "--verdict", "fail", "--by", "reviewer", "--note", note,
                   "--category", "other", *extra) == 0


def run_fails(root, capsys):
    capsys.readouterr()
    code = run_cli(root, "fails")
    return code, capsys.readouterr().out


def append_log(tmp_path, *lines):
    with (tmp_path / "land-home" / "reviews.jsonl").open("a", encoding="utf-8") as log:
        for line in lines:
            log.write((line if isinstance(line, str) else json.dumps(line)) + "\n")


def test_fails_lists_every_fail_in_log_order_even_after_a_pass(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_fail(root, "#812 first")
    record_fail(root, "second")
    record_pass(root)
    code, out = run_fails(root, capsys)
    rows = [json.loads(line) for line in out.splitlines()]
    assert code == 0
    assert [row["note"] for row in rows] == ["#812 first", "second"]
    assert list(rows[0]) == FIELDS
    assert rows[0] == {"time": history(tmp_path)[0]["time"], "key": verdict.diff_key(root, "main"),
                       "head": git(root, "rev-parse", "HEAD"), "base": git(root, "rev-parse", "main"),
                       "branch": "feat", "by": "reviewer", "panel": False, "categories": ["other"],
                       "note": "#812 first", "item": 812}


@pytest.mark.parametrize("note,item", [("#812 x", 812), ("#8120 x", 8120), ("#8123 x", 8123),
                                       ("see #812", 812), ("fix #812 and #9", 812), ("plain", None)])
def test_fails_derives_item_from_the_notes_leading_number(tmp_path, capsys, note, item):
    root = make_repo(tmp_path)
    record_fail(root, note)
    _, out = run_fails(root, capsys)
    assert json.loads(out)["item"] == item


def test_fails_marks_a_panel_record(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_fail(root, "panel", "--panel")
    _, out = run_fails(root, capsys)
    assert json.loads(out)["panel"] is True


def test_fails_covers_all_branches_but_skips_carried_and_other_repo_records(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_fail(root, "on feat")
    git(root, "checkout", "-q", "-b", "other-item")
    record_fail(root, "on other")
    real = history(tmp_path)[0]
    append_log(tmp_path, {**real, "note": "carried", "carried_from": real["head"]},
               {**real, "note": "elsewhere", "git_common_dir": "/elsewhere"})
    _, out = run_fails(root, capsys)
    assert [(row["branch"], row["note"]) for row in map(json.loads, out.splitlines())] == [
        ("feat", "on feat"), ("other-item", "on other")]


def test_fails_with_only_a_pass_prints_nothing_and_exits_0(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_pass(root)
    assert run_fails(root, capsys) == (0, "")


def test_fails_exits_error_with_no_output_on_an_unreadable_line(tmp_path, capsys):
    root = make_repo(tmp_path)
    record_fail(root, "ok")
    append_log(tmp_path, "not json")
    code, out = run_fails(root, capsys)
    assert code == verdict.EXIT_ERROR
    assert out.startswith("verdict: ") and "reviews.jsonl:2" in out
    assert out.count("\n") == 1
