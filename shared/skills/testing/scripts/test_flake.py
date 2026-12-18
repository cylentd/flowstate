"""flake.py and the pytest_shuffle plugin, run against tiny throwaway projects."""
import json
import os
import re
import subprocess
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import flake  # noqa: E402
import pytest_shuffle  # noqa: E402


@pytest.fixture(autouse=True)
def lean_pytest(monkeypatch):
    """The throwaway projects need no third-party plugin; skipping autoload cuts each pytest start."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")


def project(tmp_path, files, config=None):
    for name, text in files.items():
        write(tmp_path / name, text)
    if config is not None:
        (tmp_path / ".testing.json").write_text(json.dumps(config), encoding="utf-8")
    return tmp_path


PAIR = {"test_pair.py": """
    STATE = {"a_ran": False}

    def test_a():
        STATE["a_ran"] = True

    def test_b():
        assert STATE["a_ran"], "b needs a to have run first"
"""}


def seeds_with_both_orders(names=("test_pair.py::test_a", "test_pair.py::test_b")):
    """The first seed that runs a before b, and the first that runs b before a (pure, no pytest)."""
    a_first = b_first = None
    for seed in range(200):
        order = pytest_shuffle.shuffle_ids(list(names), seed)
        if order[0] == names[0] and a_first is None:
            a_first = seed
        if order[0] == names[1] and b_first is None:
            b_first = seed
    assert a_first is not None and b_first is not None
    return a_first, b_first


def run_flake(repo, *flags, pytest_args=("-q",), capsys=None):
    argv = ["--repo", str(repo), "--json", *flags, "--", *pytest_args]
    code = flake.main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def verbose_order(repo, *extra):
    """The test ids in the order pytest ran them."""
    env = {**os.environ, "PYTHONPATH": HERE + os.pathsep + os.environ.get("PYTHONPATH", "")}
    p = subprocess.run([sys.executable, "-m", "pytest", "-p", "pytest_shuffle", "-p", "no:cacheprovider",
                        "-v", *extra], cwd=repo, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    return re.findall(r"^(\S+::\S+) PASSED", p.stdout, re.M), p.stdout


MANY = {f"test_m{m}.py": "\n".join(f"def test_t{i}(): pass" for i in range(6)) + "\n" for m in range(3)}


def test_the_pure_shuffle_is_deterministic_and_keeps_every_id():
    ids = [f"m{m}.py::t{i}" for m in range(3) for i in range(5)]
    first = pytest_shuffle.shuffle_ids(ids, 7)
    assert first == pytest_shuffle.shuffle_ids(ids, 7)
    assert sorted(first) == sorted(ids)
    assert first != pytest_shuffle.shuffle_ids(ids, 8)


def test_a_module_stays_together_so_module_fixtures_are_set_up_once():
    ids = [f"m{m}.py::t{i}" for m in range(4) for i in range(4)]
    order = pytest_shuffle.shuffle_ids(ids, 3)
    modules = [i.split("::")[0] for i in order]
    runs = [m for k, m in enumerate(modules) if k == 0 or modules[k - 1] != m]
    assert len(runs) == len(set(runs)) == 4


def test_the_same_seed_gives_the_same_order_and_another_seed_another(tmp_path):
    repo = project(tmp_path, MANY)
    one, out = verbose_order(repo, "--shuffle", "11")
    again, _ = verbose_order(repo, "--shuffle", "11")
    other, _ = verbose_order(repo, "--shuffle", "12")
    assert len(one) == 18
    assert one == again
    assert one != other
    assert "shuffle seed: 11" in out


def test_without_the_flag_the_order_is_untouched_and_no_seed_is_printed(tmp_path):
    repo = project(tmp_path, MANY)
    order, out = verbose_order(repo)
    assert order == sorted(order, key=lambda i: (i.split("::")[0], int(i.rsplit("t", 1)[1])))
    assert "shuffle seed" not in out


def test_an_order_dependent_pair_is_flaky_across_seeds(tmp_path, capsys):
    repo = project(tmp_path, PAIR)
    a_first, b_first = seeds_with_both_orders()
    # seeds are base + run index: find a base where the two consecutive seeds give both orders
    base = next(s for s in range(200)
                if {pytest_shuffle.shuffle_ids(["test_pair.py::test_a", "test_pair.py::test_b"], s)[0],
                    pytest_shuffle.shuffle_ids(["test_pair.py::test_a", "test_pair.py::test_b"], s + 1)[0]}
                == {"test_pair.py::test_a", "test_pair.py::test_b"})
    code, report = run_flake(repo, "--runs", "2", "--seed-base", str(base), capsys=capsys)
    assert code == 1
    assert [r["seed"] for r in report["runs"]] == [base, base + 1]
    assert [f["nodeid"] for f in report["flaky"]] == ["test_pair::test_b"]
    failing = [r["seed"] for r in report["runs"] if r["failed"]]
    assert report["flaky"][0]["failed_seeds"] == failing and len(failing) == 1
    assert report["broken"] == []
    assert a_first != b_first


def test_an_always_failing_test_is_broken_not_flaky(tmp_path, capsys):
    repo = project(tmp_path, {"test_bad.py": "def test_bad():\n    assert False\n\ndef test_ok():\n    pass\n"})
    code, report = run_flake(repo, "--runs", "2", "--seed-base", "5", capsys=capsys)
    assert code == 1
    assert [b["nodeid"] for b in report["broken"]] == ["test_bad::test_bad"]
    assert report["broken"][0]["failed_seeds"] == [5, 6]
    assert report["flaky"] == []
    assert all(r["passed"] == 1 and r["failed"] == 1 for r in report["runs"])


def test_a_clean_project_exits_zero(tmp_path, capsys):
    repo = project(tmp_path, MANY)
    code, report = run_flake(repo, "--runs", "2", capsys=capsys)
    assert code == 0
    assert report["flaky"] == [] and report["broken"] == []
    assert all(r["passed"] == 18 and r["failed"] == 0 for r in report["runs"])
    assert len({r["seed"] for r in report["runs"]}) == 2


def test_it_works_under_xdist_with_loadgroup(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD")
    repo = project(tmp_path, MANY)
    code, report = run_flake(repo, "--runs", "1", pytest_args=("-q", "-n", "2", "--dist", "loadgroup"),
                             capsys=capsys)
    assert code == 0, report
    assert report["runs"][0]["passed"] == 18


def test_config_in_testing_json_sets_runs_and_args_and_the_cli_overrides_runs(tmp_path, capsys):
    repo = project(tmp_path, MANY, config={"flake": {"runs": 2, "args": ["-q", "-x"]}})
    code = flake.main(["--repo", str(repo), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0 and len(report["runs"]) == 2
    code = flake.main(["--repo", str(repo), "--json", "--runs", "1"])
    assert len(json.loads(capsys.readouterr().out)["runs"]) == 1


def test_a_hung_run_is_killed_and_exits_two(tmp_path, capsys):
    # the sleep lives in the throwaway project: it is what the timeout has to kill
    repo = project(tmp_path, {"test_hang.py": "import time\n\ndef test_hang():\n    time.sleep(120)\n"},
                   config={"flake": {"timeout_s": 2}})
    code = flake.main(["--repo", str(repo), "--json", "--runs", "1", "--", "-q"])
    report = json.loads(capsys.readouterr().out)
    assert code == 2
    assert "timeout" in report["error"]


def test_the_human_report_names_the_seed_to_reproduce_with(tmp_path, capsys):
    repo = project(tmp_path, {"test_bad.py": "def test_bad():\n    assert False\n"})
    code = flake.main(["--repo", str(repo), "--runs", "1", "--seed-base", "9", "--", "-q"])
    out = capsys.readouterr().out
    assert code == 1
    assert "BROKEN" in out and "test_bad::test_bad" in out
    assert "--shuffle 9" in out


def test_a_missing_repo_is_a_usage_error(tmp_path, capsys):
    code = flake.main(["--repo", str(tmp_path / "nope"), "--", "-q"])
    assert code == 2
