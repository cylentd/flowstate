"""A new project gets commands that really run: real pytest and real node in a throwaway repo."""
import json
import shutil
import subprocess
import sys

import pytest

import doctor
import lanes
import scaffold_testing as scaffold

STACKS = [("python", "tests/test_core.py", "core.py"), ("node", "tests/core.test.js", "core.js")]
TESTS = {
    "python": ("from core import double\n\n\ndef test_double_of_two_is_four():\n    assert double(2) == 4\n"),
    "node": ("const test = require('node:test');\nconst assert = require('node:assert');\n"
             "const { double } = require('../core.js');\n\n"
             "test('double of two is four', () => {\n  assert.strictEqual(double(2), 4);\n});\n"),
}
WRONG = {"python": "def double(x):\n    return x\n", "node": "exports.double = (x) => x;\n"}
RIGHT = {"python": "def double(x):\n    return x * 2\n", "node": "exports.double = (x) => x * 2;\n"}


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp("template")
    subprocess.run(["git", "init", "-q", "-b", "work", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q",
                    "--allow-empty", "-m", "x"], check=True)
    return path


@pytest.fixture
def repo(template, tmp_path):
    return shutil.copytree(template, tmp_path / "repo")


@pytest.mark.parametrize("stack,test_file,source", STACKS)
def test_a_new_project_runs_a_real_red_then_green(repo, stack, test_file, source):
    scaffold.scaffold(repo, stack)
    (repo / test_file).parent.mkdir(exist_ok=True)
    (repo / test_file).write_text(TESTS[stack], encoding="utf-8")
    (repo / source).write_text(WRONG[stack], encoding="utf-8")
    red = lanes.run_lane(repo, "focused", target=test_file)
    (repo / source).write_text(RIGHT[stack], encoding="utf-8")
    green = lanes.run_lane(repo, "focused", target=test_file)
    assert (red["status"], green["status"]) == ("failed", "passed")
    assert [t["outcome"] for t in red["tests"]] == ["failed"]
    assert [t["phase"] for t in red["tests"]] == ["assertion"]
    assert [t["outcome"] for t in green["tests"]] == ["passed"]


@pytest.mark.parametrize("stack,test_file,source", STACKS)
def test_cheap_with_no_tests_cannot_report_success(repo, stack, test_file, source):
    scaffold.scaffold(repo, stack)
    assert lanes.run_lane(repo, "cheap")["status"] == "incomplete"


@pytest.mark.parametrize("stack,test_file,source", STACKS)
def test_cheap_and_full_lanes_exist_and_start_no_mutation(repo, stack, test_file, source):
    scaffold.scaffold(repo, stack)
    declared = lanes.load(repo)
    assert {"focused", "cheap", "full"} <= set(declared)
    assert "mutate" not in json.dumps(declared["cheap"])


@pytest.mark.parametrize("word", ["## Testing", "Focused", "Cheap", "Full", "Milestone", "Report", "Prerequisites",
                                  "Selection fallback", "Gaps"])
def test_testing_section_lists_every_command_and_the_gaps(repo, word):
    scaffold.scaffold(repo, "python")
    assert word in (repo / "CLAUDE.md").read_text(encoding="utf-8")


def test_generated_conftest_blocks_the_network(repo):
    scaffold.scaffold(repo, "python")
    (repo / "tests" / "test_net.py").write_text(
        "import socket\nimport pytest\n\n\ndef test_connect_is_refused():\n"
        "    with pytest.raises(RuntimeError, match='network'):\n"
        "        socket.create_connection(('127.0.0.1', 9))\n", encoding="utf-8")
    assert lanes.run_lane(repo, "cheap")["status"] == "passed"


def test_existing_files_are_kept_and_named(repo):
    (repo / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (repo / ".testing.json").write_text('{"mutate": {"floor": 80}}', encoding="utf-8")
    kept = scaffold.scaffold(repo, "python")
    assert "pytest.ini" in kept
    assert (repo / "pytest.ini").read_text(encoding="utf-8") == "[pytest]\n"
    assert json.loads((repo / ".testing.json").read_text(encoding="utf-8"))["mutate"] == {"floor": 80}
    assert "cheap" in lanes.load(repo)
    assert (repo / "CLAUDE.md").read_text(encoding="utf-8").startswith("# mine\n")


def test_an_existing_testing_section_is_not_doubled(repo):
    (repo / "CLAUDE.md").write_text("## Testing\nmine\n", encoding="utf-8")
    scaffold.scaffold(repo, "python")
    assert (repo / "CLAUDE.md").read_text(encoding="utf-8") == "## Testing\nmine\n"


def test_an_unknown_stack_is_refused(repo):
    with pytest.raises(ValueError, match="rust"):
        scaffold.scaffold(repo, "rust")


def _git_commit(repo, message):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a",
                    "commit", "-q", "-m", message], check=True)


@pytest.mark.parametrize("stack,test_file,source", STACKS)
def test_scaffold_fast_defaults_keep_cheap_distinct_from_full(repo, stack, test_file, source):
    scaffold.scaffold(repo, stack)
    cfg = json.loads((repo / ".testing.json").read_text(encoding="utf-8"))
    assert cfg["lanes"]["cheap"]["argv"] != cfg["lanes"]["full"]["argv"]
    assert cfg["strategy"]["selection"] == {"mode": "active", "discovery": "static", "fallback_warning": True}
    assert cfg["strategy"]["checks"]["execution"] == "parallel"
    assert cfg["strategy"]["worktree_deps"]["enabled"] is True
    assert cfg["strategy"]["ui_evidence"]["scoped_exemptions"] is True


@pytest.mark.parametrize("stack,test_file,source", STACKS)
def test_freshly_scaffolded_repo_passes_doctor_clean(repo, stack, test_file, source):
    scaffold.scaffold(repo, stack)
    report = doctor.audit(repo)
    assert report["status"] == "pass"
    assert report["findings"] == []


def test_scaffolded_static_selector_narrows_to_impacted_tests(repo):
    scaffold.scaffold(repo, "python")
    (repo / "alpha.py").write_text("VAL = 1\n", encoding="utf-8")
    (repo / "beta.py").write_text("VAL = 2\n", encoding="utf-8")
    (repo / "tests" / "test_alpha.py").write_text("import alpha\ndef test_a(): assert alpha.VAL == 1\n", encoding="utf-8")
    (repo / "tests" / "test_beta.py").write_text("import beta\ndef test_b(): assert beta.VAL == 2\n", encoding="utf-8")
    _git_commit(repo, "base")
    (repo / "alpha.py").write_text("VAL = 3\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, "scripts/select_tests.py", "--stack", "python", "--base", "HEAD", "--list-only"],
                          cwd=str(repo), capture_output=True, text=True, check=True)
    assert proc.stdout.splitlines() == ["tests/test_alpha.py"]
    assert "full-suite fallback" not in proc.stderr


def test_scaffolded_static_selector_warns_on_full_suite_fallback(repo):
    scaffold.scaffold(repo, "python")
    (repo / "tests" / "test_alpha.py").write_text("def test_a(): assert 1 + 1 == 2\n", encoding="utf-8")
    _git_commit(repo, "base")
    (repo / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, "scripts/select_tests.py", "--stack", "python", "--base", "HEAD", "--list-only"],
                          cwd=str(repo), capture_output=True, text=True, check=True)
    assert "WARNING: full-suite fallback" in proc.stderr
    assert "tests/test_alpha.py" in proc.stdout.splitlines()


def test_scaffolded_worktree_dep_reuse_links_on_lockfile_match(repo, tmp_path):
    scaffold.scaffold(repo, "node")
    (repo / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
    _git_commit(repo, "base")
    (repo / "node_modules" / "pkg").mkdir(parents=True)
    (repo / "node_modules" / "pkg" / "index.js").write_text("exports.ok = true;\n", encoding="utf-8")
    wt = tmp_path / "wt-match"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "wt-match", str(wt)], check=True)
    proc = subprocess.run([sys.executable, "scripts/reuse_worktree_deps.py", "--stack", "node", "--base", "HEAD", "--json"],
                          cwd=str(wt), capture_output=True, text=True, check=True)
    assert json.loads(proc.stdout)["status"] == "linked"
    assert (wt / "node_modules" / "pkg" / "index.js").is_file()


def test_scaffolded_worktree_dep_reuse_requires_install_on_lockfile_mismatch(repo, tmp_path):
    scaffold.scaffold(repo, "node")
    (repo / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 1}\n', encoding="utf-8")
    _git_commit(repo, "base")
    (repo / "node_modules" / "pkg").mkdir(parents=True)
    wt = tmp_path / "wt-diff"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "wt-diff", str(wt)], check=True)
    (wt / "package-lock.json").write_text('{"lockfileVersion": 3, "v": 2}\n', encoding="utf-8")
    proc = subprocess.run([sys.executable, "scripts/reuse_worktree_deps.py", "--stack", "node", "--base", "HEAD", "--json"],
                          cwd=str(wt), capture_output=True, text=True, check=True)
    assert json.loads(proc.stdout)["status"] == "install_required"
    assert not (wt / "node_modules").exists()
