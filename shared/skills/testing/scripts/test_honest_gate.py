"""Tests for honest_tests.gate_check, the land gate's `lint` check, on real throwaway git repos."""
import json
import os
import subprocess
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import backlog  # noqa: E402
import honest_tests  # noqa: E402

CLEAN = "def test_a():\n    assert 1 + 1 == 2\n"
NOASSERT = "def test_a():\n    run()\n"
COND = "def test_a(x):\n    if x:\n        assert x\n"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    nohooks = tmp_path / "nohooks"
    nohooks.mkdir()
    git(r, "config", "core.hooksPath", str(nohooks))
    (r / "README.md").write_text("x\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    return r


def put(repo, files):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
    git(repo, "add", "-A")


def gate(repo, config=None):
    return honest_tests.gate_check(str(repo), "base", config or {})


def test_a_clean_repo_passes(repo):
    put(repo, {"tests/test_a.py": CLEAN})
    code, lines = gate(repo)
    assert code == 0, lines


def test_a_planted_test_with_no_assert_fails_and_names_the_fix(repo):
    put(repo, {"tests/test_a.py": NOASSERT})
    code, lines = gate(repo)
    text = "\n".join(lines)
    assert code == 1
    assert "tests/test_a.py:1: NOASSERT" in text
    assert "honest: allow CODE <reason>" in text


def test_an_assert_inside_a_loop_fails(repo):
    put(repo, {"tests/test_a.py": "def test_a():\n    for n in (1, 2):\n        assert n\n"})
    code, lines = gate(repo)
    assert code == 1
    assert "tests/test_a.py:3: COND_ASSERT" in "\n".join(lines)


def test_the_same_finding_in_the_backlog_passes(repo):
    put(repo, {"tests/test_a.py": NOASSERT})
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::NOASSERT"])
    code, lines = gate(repo)
    assert code == 0, lines


def test_a_new_finding_beside_a_backlogged_one_fails(repo):
    put(repo, {"tests/test_a.py": NOASSERT + "\n\ndef test_b():\n    run()\n"})
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::NOASSERT"])
    code, lines = gate(repo)
    assert code == 1
    assert "tests/test_a.py:5: NOASSERT" in "\n".join(lines)


def test_a_backlog_entry_that_no_longer_fires_fails(repo):
    put(repo, {"tests/test_a.py": CLEAN})
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::NOASSERT"])
    code, lines = gate(repo)
    text = "\n".join(lines)
    assert code == 1
    assert "fixed: tests/test_a.py::test_a::NOASSERT" in text
    assert "remove from .testing-backlog.json" in text


def test_the_backlog_entry_has_no_line_number_so_an_edit_above_keeps_it(repo):
    put(repo, {"tests/test_a.py": "import os\n\n\n" + NOASSERT})
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::NOASSERT"])
    code, lines = gate(repo)
    assert code == 0, lines


def test_two_findings_of_one_code_in_one_test_are_one_entry(repo):
    put(repo, {"tests/test_a.py": "def test_a(x):\n    if x:\n        assert x\n"
                                  "        assert x > 0\n"})
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::COND_ASSERT"])
    code, lines = gate(repo)
    assert code == 0, lines


def test_a_literal_url_is_a_shrink_only_backlog_entry(repo):
    config = {"lint": {"authoring": True}}
    put(repo, {".testing.json": json.dumps(config)})
    git(repo, "commit", "-qm", "enable authoring checks")
    put(repo, {"tests/test_a.py": 'def test_a(client):\n    assert client.get("https://service.invalid/ready").ok\n'})
    code, lines = gate(repo, config)
    assert code == 1 and any("tests/test_a.py:2: LITERAL_URL" in line for line in lines)
    put(repo, {".testing-backlog.json": '{"lint-4.11": ["tests/test_a.py::test_a::LITERAL_URL"]}'})
    assert gate(repo, config)[0] == 0
    put(repo, {"tests/test_a.py": 'def test_a(client, url):\n    assert client.get(url).ok\n'})
    code, lines = gate(repo, config)
    assert code == 1 and any(line.startswith("fixed: tests/test_a.py::test_a::LITERAL_URL") for line in lines)


def test_authoring_checks_require_opt_in_on_the_base(repo):
    put(repo, {".testing.json": '{"lint": {"authoring": true}}',
               "tests/test_a.py": 'def test_a(client):\n' + '    client.prepare()\n' * 30
               + '    assert client.get("https://service.invalid/ready").ok\n'})
    cmd = [sys.executable, os.path.join(HERE, "land_gate.py"), "--repo", str(repo), "--base", "base",
           "--only", "lint"]
    before = subprocess.run(cmd, capture_output=True, text=True)
    assert before.returncode == 0, before.stdout + before.stderr
    git(repo, "commit", "-qm", "adopt authoring checks")
    after = subprocess.run(cmd, capture_output=True, text=True)
    assert after.returncode == 1, after.stdout + after.stderr
    assert "LITERAL_URL" in after.stdout and "OVER_BUDGET" in after.stdout


def test_an_opt_out_with_a_reason_is_not_a_finding(repo):
    put(repo, {"tests/test_a.py": "def test_a():  # honest: allow NOASSERT smoke test\n    run()\n"})
    code, lines = gate(repo)
    assert code == 0, lines


def test_lint_paths_limits_the_scan(repo):
    put(repo, {"tests/test_a.py": CLEAN, "e2e/test_b.py": NOASSERT})
    assert gate(repo)[0] == 1
    code, lines = gate(repo, {"lint": {"paths": ["tests"]}})
    assert code == 0, lines
    code, lines = gate(repo, {"lint": {"paths": ["e2e/**"]}})
    assert code == 1
    assert "e2e/test_b.py:1: NOASSERT" in "\n".join(lines)


def test_untracked_ignored_files_are_not_scanned(repo):
    put(repo, {"tests/test_a.py": CLEAN, ".gitignore": "tests/gen/\n"})
    (repo / "tests" / "gen").mkdir()
    (repo / "tests" / "gen" / "test_g.py").write_text(NOASSERT)
    code, lines = gate(repo)
    assert code == 0, lines


def test_no_test_files_is_an_error_not_a_pass(repo):
    put(repo, {"app.py": "x = 1\n"})
    code, lines = gate(repo)
    assert code == 2
    assert "no test files" in "\n".join(lines)


def test_a_malformed_lint_block_is_an_error(repo):
    put(repo, {"tests/test_a.py": CLEAN})
    code, _ = gate(repo, {"lint": {"paths": "tests"}})
    assert code == 2


def test_a_file_that_does_not_parse_fails(repo):
    put(repo, {"tests/test_a.py": "def test_a(:\n"})
    code, lines = gate(repo)
    assert code == 1
    assert "SYNTAX" in "\n".join(lines)


def test_a_js_finding_is_keyed_by_its_test_title(repo):
    put(repo, {"tests/a.test.js": "it('adds up', () => {\n  run();\n});\n"})
    code, lines = gate(repo)
    assert code == 1
    assert "tests/a.test.js:1: NOASSERT" in "\n".join(lines)
    backlog.write(repo, "lint", ["tests/a.test.js::adds up::NOASSERT"])
    assert gate(repo)[0] == 0


# ---------------------------------------------------------------- seeding the backlog


def run_cli(*args, cwd=None):
    return subprocess.run([sys.executable, os.path.join(HERE, "honest_tests.py"), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd)


def test_write_backlog_seeds_the_lint_list_and_the_gate_then_passes(repo):
    put(repo, {"tests/test_a.py": NOASSERT + "\n\n" + COND.replace("test_a", "test_c")})
    r = run_cli(repo / "tests", "--write-backlog")
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(backlog.entries(repo, "lint")) == [
        "tests/test_a.py::test_a::NOASSERT", "tests/test_a.py::test_c::COND_ASSERT"]
    assert gate(repo)[0] == 0


def test_write_backlog_keeps_other_checks_and_unscanned_entries(repo):
    put(repo, {"tests/test_a.py": NOASSERT, "e2e/test_b.py": CLEAN})
    backlog.write(repo, "limits", ["tests/test_x.py::test_y"])
    backlog.write(repo, "lint", ["e2e/test_b.py::test_old::NOASSERT", "tests/test_a.py::gone::SLEEP"])
    run_cli(repo / "tests", "--write-backlog")
    data = json.loads((repo / ".testing-backlog.json").read_text())
    assert data["limits"] == ["tests/test_x.py::test_y"]
    assert data["lint"] == ["e2e/test_b.py::test_old::NOASSERT", "tests/test_a.py::test_a::NOASSERT"]


# ---------------------------------------------------------------- through land_gate


def test_land_gate_runs_the_lint_check_end_to_end(repo):
    put(repo, {"tests/test_a.py": NOASSERT})
    git(repo, "commit", "-q", "-m", "add")
    cmd = [sys.executable, os.path.join(HERE, "land_gate.py"), "--repo", str(repo), "--base", "base",
           "--only", "lint"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1, r.stdout
    assert "[lint] FAIL" in r.stdout
    backlog.write(repo, "lint", ["tests/test_a.py::test_a::NOASSERT"])
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout


# ---------------------------------------------------------------- the large-object equality backlog

BIG_EQUAL = "it('gone', () => {\n  assert.equal(scene.getObjectByName('a'), undefined);\n});\n"


def test_existing_big_equal_findings_seed_their_own_first_backlog(repo):
    put(repo, {"tests/a.test.js": BIG_EQUAL})
    backlog.write(repo, "lint", [])
    assert run_cli(repo / "tests", "--write-backlog").returncode == 0
    assert backlog.load(repo) == {"lint": [], "lint-big-equal": ["tests/a.test.js::gone::BIG_EQUAL"]}
    assert gate(repo)[0] == 0
