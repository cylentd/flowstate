"""Tests for the batch land's eject output (#876): a branch eject for a failed branch check prints which check
failed, its exit code and the tail of its output. Run: python -m pytest testsched/tests/test_batch_eject_detail.py

Uses the same isolated fixtures as test_batch.py. A branch adds the failing check through its own config.
"""
import io
import json
import pathlib
import subprocess
import sys

import pytest

from batch_fake import FakeRepo
from test_batch import FakeBuild, conf_for, git_env, isolated, no_live_land  # noqa: F401

EXIT_CODE = 3
OUTPUT_LINES = 50
TAIL_LINES = 40        # #876: the last 40 lines of the failing check's output are printed

LINE_CAP = 400         # #876: one printed output line is cut to this many characters


class FailingCheckRepo(FakeRepo):
    """FakeRepo whose `check boom` command exits EXIT_CODE after OUTPUT_LINES lines of output (or `output`)."""

    output = None

    def run_process(self, argv, **kwargs):
        if len(argv) > 3 and argv[2:4] == ["check", "boom"]:
            out = self.output if self.output is not None else "".join(
                f"out-{n:02d}\n" for n in range(1, OUTPUT_LINES + 1))
            return subprocess.CompletedProcess(argv, EXIT_CODE, out, "")
        return super().run_process(argv, **kwargs)


@pytest.fixture
def failing_repo(tmp_path):
    return FailingCheckRepo(tmp_path, json.dumps(conf_for(tmp_path / "fake_test.py")))


def landing_with_failing_check(repo):
    py, fake = sys.executable, str(repo.root / "fake_test.py")
    own = dict(conf_for(fake), branch_checks=[[py, fake, "check", "boom"]])
    return [repo.branch("bad", {".testsched.json": json.dumps(own)})]


def test_a_failed_branch_check_prints_its_command_exit_code_and_last_40_output_lines(failing_repo, capsys):
    branches = landing_with_failing_check(failing_repo)

    result = failing_repo.land(branches, yes=True, ensure=FakeBuild())

    lines = capsys.readouterr().out.splitlines()
    assert "batch: ejected bad: branch check" in lines
    assert any("check boom" in line for line in lines)
    assert any(f"exit code {EXIT_CODE}" in line for line in lines)
    tail = [f"out-{n:02d}" for n in range(OUTPUT_LINES - TAIL_LINES + 1, OUTPUT_LINES + 1)]
    assert [line.removeprefix("batch:   | ") for line in lines if line.startswith("batch:   | ")] == tail
    assert result["ejected"][0]["exit"] == EXIT_CODE


def test_the_printed_log_path_holds_the_full_output(failing_repo, capsys):
    branches = landing_with_failing_check(failing_repo)

    result = failing_repo.land(branches, yes=True, ensure=FakeBuild())

    log = result["ejected"][0]["log"]
    assert f"log: {log}" in capsys.readouterr().out
    assert "out-01" in pathlib.Path(log).read_text()


def test_a_cp1252_stdout_prints_unencodable_tail_lines_with_replacements(failing_repo, monkeypatch):
    failing_repo.output = "bad � byte\nall ✓ passed\n"
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", write_through=True))

    result = failing_repo.land(landing_with_failing_check(failing_repo), yes=True, ensure=FakeBuild())

    printed = raw.getvalue().decode("cp1252")
    assert result["ejected"][0]["reason"] == "branch check"
    assert "  | bad ? byte" in printed
    assert "  | all ? passed" in printed


def test_a_cp1252_stdout_prints_an_eject_line_for_a_failing_id_holding_a_replacement_char(
        failing_repo, monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", write_through=True))
    branches = [failing_repo.branch("b1", {"fail.marker": "t_bad�_id\n"})]

    result = failing_repo.land(branches, yes=True, ensure=FakeBuild())

    assert result["ejected"][0]["reason"] == "tests"
    assert "ejected b1: tests (t_bad?_id)" in raw.getvalue().decode("cp1252")


def test_one_huge_tail_line_is_truncated_with_a_marker(failing_repo, capsys):
    failing_repo.output = "x" * (LINE_CAP * 5) + "\nshort\n"

    failing_repo.land(landing_with_failing_check(failing_repo), yes=True, ensure=FakeBuild())

    tail = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("batch:   | ")]
    assert tail[1] == "batch:   | short"
    assert tail[0].startswith("batch:   | " + "x" * LINE_CAP)
    assert "x" * (LINE_CAP + 1) not in tail[0]
    assert "truncated" in tail[0]


def test_empty_check_output_prints_command_exit_and_log_but_no_tail(failing_repo, capsys):
    failing_repo.output = ""

    result = failing_repo.land(landing_with_failing_check(failing_repo), yes=True, ensure=FakeBuild())

    out = capsys.readouterr().out
    assert "check: $" in out
    assert f"exit code {EXIT_CODE}; log: {result['ejected'][0]['log']}" in out
    assert "batch:   | " not in out


def test_a_non_check_eject_prints_no_check_exit_or_tail_lines(failing_repo, capsys):
    result = failing_repo.land([failing_repo.branch("loud", {"b.txt": "b\n"})], ensure=FakeBuild())

    out = capsys.readouterr().out
    assert "ejected loud: needs --yes" in out
    assert "check:" not in out and "exit code" not in out and "batch:   | " not in out
    assert "check" not in result["ejected"][0]
