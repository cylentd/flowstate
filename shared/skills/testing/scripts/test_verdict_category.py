"""CLI coverage for the reason categories attached to failed verdicts."""
import json
import subprocess
import sys

import pytest

from test_verdict import isolated, make_repo, verdict


def record(root, decision, *category_args):
    return subprocess.run(
        [sys.executable, str(verdict.SCRIPT), "record", "--verdict", decision,
         "--by", "reviewer", "--note", "review finding", "--repo", str(root),
         "--base", "main", *category_args],
        capture_output=True, text=True,
    )


@pytest.mark.parametrize(("decision", "args", "message"), [
    ("fail", [], "requires --category"),
    ("fail", ["--category", "other", "--category", "unknown-key"], "unknown category 'unknown-key'"),
    ("pass", ["--category", "other"], "--category is only allowed"),
])
def test_invalid_category_usage_exits_two_without_recording(tmp_path, decision, args, message):
    result = record(make_repo(tmp_path), decision, *args)

    assert result.returncode == 2
    assert message in result.stdout + result.stderr
    assert not list(verdict.verdict_dir().glob("*.json"))


@pytest.mark.parametrize("keys", [("other",), ("magic_number", "test_failure")])
def test_fail_records_category_list(tmp_path, keys):
    args = [arg for key in keys for arg in ("--category", key)]

    result = record(make_repo(tmp_path), "fail", *args)

    assert result.returncode == 0
    [path] = verdict.verdict_dir().glob("*.json")
    assert json.loads(path.read_text(encoding="utf-8"))["categories"] == list(keys)


def test_pass_still_records_without_categories(tmp_path):
    result = record(make_repo(tmp_path), "pass")

    assert result.returncode == 0
    [path] = verdict.verdict_dir().glob("*.json")
    assert "categories" not in json.loads(path.read_text(encoding="utf-8"))
