"""Tests for the cost line a test run appends to runs.jsonl (SPEC 8), so `lg.py report` counts test runs.
Run: python -m pytest testsched/tests/test_run_cost.py

A dev run through ts.py and a land run through batch.test_tree each claim and release; each must append one
line shaped like the one `lg.py run` writes, with the claim's class and the pytest children's cost."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from loadgate import report, state  # noqa: E402
from test_ts_cli import LG, cli, lg_home, repo  # noqa: E402,F401
from testsched import runner  # noqa: E402

FIELDS = {"ts", "class", "label", "argv", "budget_cpu", "granted", "wall_s", "cpu_s", "peak_rss_gb",
          "peak_vram_delta_gb", "tests", "timeouts", "exit"}


def lines():
    path = state.home() / "runs.jsonl"
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_a_dev_run_appends_one_line_of_the_dev_class_with_the_runs_shape(repo):
    # A child that ends between two samples records no memory (runcost.py), so this one outlives several.
    (repo / "test_a.py").write_text("import time\n\n\ndef test_a():\n    time.sleep(1)\n")
    cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_a.py"])

    (rec,) = lines()

    assert (set(rec), rec["class"], rec["exit"], rec["tests"]) == (FIELDS, "dev", 0, 1)
    assert rec["wall_s"] > 0 and rec["peak_rss_gb"] > 0 and rec["cpu_s"] >= 0


def test_a_failing_dev_run_logs_its_exit_code(repo):
    (repo / "test_b.py").write_text("def test_b():\n    assert 1 == 2\n")

    cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_b.py"])

    assert [(r["class"], r["exit"], r["tests"]) for r in lines()] == [("dev", 1, 1)]


def test_a_postland_run_logs_the_postland_class(repo):
    runner.run(str(repo), ["test_a.py"], kind="postland", lg=LG, out=lambda s: None)

    assert [r["class"] for r in lines()] == ["postland"]


def test_a_dry_run_logs_nothing(repo):
    cli(["run", "--kind", "dev", "--dry-run", "--repo", str(repo), "--files", "test_a.py"])

    assert lines() == []


def test_the_report_counts_a_dev_run_and_gives_the_knee_table_a_row(repo):
    cli(["run", "--kind", "dev", "--repo", str(repo), "--files", "test_a.py"])

    text = report.table("7d")

    assert text.startswith("1 runs, last 7d")
    assert "knee:" in text and "no test runs with a budget" not in text
