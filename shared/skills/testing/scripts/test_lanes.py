"""Lanes wrap a repo's native test command: honest statuses, one receipt per run, reuse only on equal inputs."""
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

import lanes
import receipts

ONE_PASS = '<testsuite><testcase classname="t" name="a" time="0.1"/></testsuite>'
ONE_FAIL = '<testsuite><testcase classname="t" name="a"><failure message="AssertionError: no"/></testcase></testsuite>'
NO_TESTS = "<testsuite/>"
ONE_SKIP = '<testsuite><testcase classname="t" name="a"><skipped/></testcase></testsuite>'


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("template")
    subprocess.run(["git", "init", "-q", "-b", "work", str(path)], check=True)
    (path / "a.py").write_text("1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "a.py"], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "x"],
                   check=True)
    return path


@pytest.fixture
def repo(template, tmp_path):
    return shutil.copytree(template, tmp_path / "repo")


def fake_runner(repo, xml, code=0):
    """A lane argv for a stand-in runner: counts its runs, writes `xml` to {junit}, exits `code`."""
    tool = repo.parent / f"{repo.name}-runner.py"
    tool.write_text(f"""import pathlib, sys
count = pathlib.Path({str(repo.parent / (repo.name + '-count'))!r})
count.write_text(str(int(count.read_text()) + 1) if count.exists() else "1")
if sys.argv[1] != "-": pathlib.Path(sys.argv[1]).write_text({xml!r})
raise SystemExit({code})
""", encoding="utf-8")
    return [sys.executable, str(tool), "{junit}"]


def runs(repo):
    count = repo.parent / (repo.name + "-count")
    return int(count.read_text()) if count.exists() else 0


REUSE = {"tools": [[sys.executable, "--version"]], "deps": [[sys.executable, "--version"]], "env": ["LANE_FLAG"]}


def config(repo, **lane):
    (repo / ".testing.json").write_text(json.dumps({"lanes": {"cheap": lane}}), encoding="utf-8")


def test_a_green_run_passes_and_records_a_receipt(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS))
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "passed"
    record = receipts.read_all(repo)[0][0]
    assert (record["kind"], record["lane"], record["status"], record["counts"]["passed"]) == ("lane", "cheap", "passed", 1)


def test_a_red_run_fails_and_keeps_the_runner_exit(repo):
    config(repo, argv=fake_runner(repo, ONE_FAIL, code=3))
    result = lanes.run_lane(repo, "cheap")
    assert (result["status"], result["exit"]) == ("failed", 3)
    assert receipts.read_all(repo)[0][0]["status"] == "failed"


def test_nonzero_exit_with_an_all_green_report_is_still_a_failure(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS, code=1))
    assert lanes.run_lane(repo, "cheap")["status"] == "failed"


@pytest.mark.parametrize("xml", [NO_TESTS, ONE_SKIP], ids=["no tests", "all skipped"])
def test_an_empty_selection_is_incomplete_not_a_pass(repo, xml):
    config(repo, argv=fake_runner(repo, xml))
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "incomplete"
    assert result["reason"] == "empty selection: no test executed"


def test_a_stated_empty_selection_reason_is_recorded(repo):
    config(repo, argv=fake_runner(repo, NO_TESTS), allow_empty="docs-only package")
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "passed"
    assert receipts.read_all(repo)[0][0]["allow_empty"] == "docs-only package"


def test_green_exit_with_no_native_report_is_incomplete(repo):
    config(repo, argv=[sys.executable, "-c", "pass"])
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "incomplete"
    assert result["reason"] == "no native report written"


def test_a_missing_tool_is_incomplete_and_names_the_tool(repo):
    config(repo, argv=["no-such-runner-xyz", "{junit}"])
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "incomplete"
    assert "no-such-runner-xyz" in result["reason"]


def test_a_failed_prerequisite_stops_the_lane_before_it_runs(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS), prerequisites=[[sys.executable, "-c", "raise SystemExit(1)"]])
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "incomplete"
    assert runs(repo) == 0


def test_a_timeout_is_incomplete(repo):
    config(repo, argv=[sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=1, grace_s=0)
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "incomplete"
    assert result["reason"].startswith("timed out")


def test_an_undeclared_lane_is_an_explicit_gap(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS))
    result = lanes.run_lane(repo, "full")
    assert result["status"] == "incomplete"
    assert result["reason"] == "lane 'full' is not declared in .testing.json"


def test_target_fills_the_focused_argv(repo):
    argv = [sys.executable, "-c", "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])",
            "{junit}", "{target}"]
    config(repo, argv=argv)
    assert lanes.run_lane(repo, "cheap", target=ONE_PASS)["status"] == "passed"


def test_an_unreadable_native_report_is_incomplete(repo):
    config(repo, argv=[sys.executable, "-c", "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text('<no')",
                       "{junit}"])
    result = lanes.run_lane(repo, "cheap")
    assert (result["status"], result["reason"]) == ("incomplete", "unreadable native report")


def test_identical_inputs_reuse_the_pass_without_running(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse=REUSE)
    lanes.run_lane(repo, "cheap")
    result = lanes.run_lane(repo, "cheap")
    assert result["status"] == "cached"
    assert runs(repo) == 1


def test_a_cached_receipt_links_the_original_and_counts_no_tests(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse=REUSE)
    first = lanes.run_lane(repo, "cheap")
    lanes.run_lane(repo, "cheap")
    cached = receipts.read_all(repo)[0][-1]
    assert cached["cached_from"] == first["run_id"]
    assert cached["tests"] == []


def test_an_edit_invalidates_reuse(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse=REUSE)
    lanes.run_lane(repo, "cheap")
    (repo / "a.py").write_text("2\n", encoding="utf-8")
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"
    assert runs(repo) == 2


def test_a_changed_declared_env_value_invalidates_reuse(repo, monkeypatch):
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse=REUSE)
    monkeypatch.setenv("LANE_FLAG", "1")
    lanes.run_lane(repo, "cheap")
    monkeypatch.setenv("LANE_FLAG", "2")
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"


def test_a_changed_external_data_file_invalidates_reuse(repo):
    data = repo.parent / f"{repo.name}-data.bin"
    data.write_bytes(b"1")
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse={**REUSE, "data": [str(data)]})
    lanes.run_lane(repo, "cheap")
    data.write_bytes(b"2")
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"


def test_a_lane_with_no_reuse_block_always_runs(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS))
    lanes.run_lane(repo, "cheap")
    lanes.run_lane(repo, "cheap")
    assert runs(repo) == 2


@pytest.mark.parametrize("broken", [{"tools": [["no-such-tool-xyz"]]}, {"data": ["/no/such/file"]}],
                         ids=["tool unknown", "data unknown"])
def test_an_unknown_fingerprint_part_means_no_reuse(repo, broken):
    config(repo, argv=fake_runner(repo, ONE_PASS), reuse={**REUSE, **broken})
    lanes.run_lane(repo, "cheap")
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"


def test_a_failed_run_is_never_reused(repo):
    config(repo, argv=fake_runner(repo, ONE_FAIL, code=1), reuse=REUSE)
    lanes.run_lane(repo, "cheap")
    assert lanes.run_lane(repo, "cheap")["status"] == "failed"
    assert runs(repo) == 2


def test_cli_exit_code_is_zero_only_for_passed_or_cached(repo, capsys):
    config(repo, argv=fake_runner(repo, NO_TESTS))
    assert lanes.main(["--repo", str(repo), "cheap"]) == lanes.EXIT_INCOMPLETE
    assert "incomplete" in capsys.readouterr().out


def test_runner_output_the_console_cannot_encode_still_reports_the_status(repo):
    # vitest prints a check mark; a Windows console on cp1252 cannot encode it (grid-demo, 2026-11-08).
    import os
    tool = repo.parent / "tick-runner.py"
    tool.write_text(f"""import pathlib, sys
sys.stdout.buffer.write("\\u2713 a\\n".encode("utf-8"))
pathlib.Path(sys.argv[1]).write_text({ONE_PASS!r})
""", encoding="utf-8")
    config(repo, argv=[sys.executable, str(tool), "{junit}"])
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    done = subprocess.run([sys.executable, str(pathlib.Path(lanes.__file__)), "--repo", str(repo), "cheap"],
                          capture_output=True, env={**env, "PYTHONIOENCODING": "cp1252"}, check=False)
    assert (done.returncode, b"lane cheap: passed" in done.stdout) == (0, True), done.stderr.decode(errors="replace")


def test_a_report_folder_is_left_behind_outside_the_tree(repo):
    config(repo, argv=fake_runner(repo, ONE_PASS))
    lanes.run_lane(repo, "cheap")
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert pathlib.PurePath(".testing.json").name in status
    assert len(status.splitlines()) == 1


def test_lane_uses_python_selected_on_path(repo, tmp_path, monkeypatch):
    import os
    import venv
    env = tmp_path / "private"
    venv.create(env, with_pip=False)
    scripts = env / ("Scripts" if os.name == "nt" else "bin")
    monkeypatch.setenv("PATH", str(scripts), prepend=os.pathsep)
    probe = ["python", "-c", "import sys; sys.exit(sys.prefix != sys.argv[1])", str(env)]
    argv = fake_runner(repo, ONE_PASS)
    argv[0] = "python"
    config(repo, argv=argv, prerequisites=[probe])
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"
