"""Tests for the honest_tests.py command line: walking, exit codes, --diff."""
import os
import re
import subprocess
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "honest_tests.py")


# ---------------------------------------------------------------- command line


def run(*args, cwd=None):
    return subprocess.run([sys.executable, SCRIPT, *map(str, args)], capture_output=True,
                          text=True, cwd=cwd)


def put(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text), encoding="utf-8")
    return p


BAD = """\
    import time

    def test_a():
        time.sleep(1)
        assert 1 + 1 == 2
    """


def test_cli_clean_tree_exits_zero(tmp_path):
    put(tmp_path, "tests/test_ok.py", "def test_a():\n    assert 1 + 1 == 2\n")
    r = run(tmp_path / "tests")
    assert (r.returncode, r.stdout) == (0, "clean: 1 test files\n")


def test_cli_clean_run_counts_every_test_file(tmp_path):
    put(tmp_path, "tests/test_a.py", "def test_a():\n    assert 1 + 1 == 2\n")
    put(tmp_path, "tests/sub/test_b.py", "def test_b():\n    assert 2 + 2 == 4\n")
    r = run(tmp_path / "tests")
    assert (r.returncode, r.stdout) == (0, "clean: 2 test files\n")


def test_cli_no_test_files_found_is_a_usage_error(tmp_path):
    put(tmp_path, "src/app.py", "x = 1\n")
    r = run(tmp_path / "src")
    assert r.returncode == 2
    assert r.stdout == ""
    assert "no test files found under" in r.stderr


def test_cli_findings_exit_one_and_print_path_line_code(tmp_path):
    p = put(tmp_path, "tests/test_bad.py", BAD)
    r = run(tmp_path / "tests")
    assert r.returncode == 1
    lines = r.stdout.strip().splitlines()
    assert len(lines) == 1
    m = re.fullmatch(r"(.+):(\d+): ([A-Z]+) (.+)", lines[0])
    assert m, lines[0]
    assert m.group(1) == p.as_posix()
    assert (m.group(2), m.group(3)) == ("4", "SLEEP")


def test_cli_walks_directories_recursively_and_only_checks_test_files(tmp_path):
    put(tmp_path, "tests/deep/er/test_bad.py", BAD)
    put(tmp_path, "tests/deep/helper_data.json", "{}")
    put(tmp_path, "src/app.py", BAD)  # not under the given path, not a test
    r = run(tmp_path)
    assert r.returncode == 1
    assert r.stdout.count("SLEEP") == 1
    assert "app.py" not in r.stdout


def test_cli_skips_vendor_directories(tmp_path):
    for d in ("node_modules", ".git", "dist", "build", "__pycache__", ".venv"):
        put(tmp_path, f"tests/{d}/test_bad.py", BAD)
    put(tmp_path, "tests/test_ok.py", "def test_a():\n    assert 1 + 1 == 2\n")
    r = run(tmp_path / "tests")
    assert (r.returncode, r.stdout) == (0, "clean: 1 test files\n")


def test_cli_only_vendor_directories_is_no_test_files(tmp_path):
    put(tmp_path, "tests/node_modules/test_bad.py", BAD)
    r = run(tmp_path / "tests")
    assert r.returncode == 2


def test_cli_explicit_file_is_checked(tmp_path):
    p = put(tmp_path, "weird_name.py", BAD)
    r = run(p)
    assert r.returncode == 1 and "SLEEP" in r.stdout


def test_cli_checks_js_and_java_files_in_a_tree(tmp_path):
    put(tmp_path, "tests/a.test.js", "it.only('a', () => { expect(1).toBe(2 - 1); });\n")
    put(tmp_path, "src/test/java/FooTest.java",
        "class FooTest {\n    @Test\n    void a() {\n        run();\n    }\n}\n")
    r = run(tmp_path)
    assert r.returncode == 1
    assert "FOCUS" in r.stdout and "NOASSERT" in r.stdout


def test_cli_missing_path_is_a_usage_error(tmp_path):
    r = run(tmp_path / "nope")
    assert r.returncode == 2


def test_cli_no_arguments_is_a_usage_error():
    assert run().returncode == 2


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def make_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "base")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    nohooks = tmp_path / "nohooks"
    nohooks.mkdir()
    git(repo, "config", "core.hooksPath", str(nohooks))
    return repo


def test_cli_diff_checks_only_test_files_changed_since_base(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "tests/test_old.py", BAD)  # already on base: not this branch's problem
    put(repo, "README.md", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    put(repo, "tests/test_new.py", BAD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feature")
    r = run(repo / "tests", "--diff", "base")
    assert r.returncode == 1
    assert "test_new.py" in r.stdout and "test_old.py" not in r.stdout
    assert r.stdout.count("SLEEP") == 1


def test_cli_diff_with_no_changed_tests_is_clean(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "tests/test_old.py", BAD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    put(repo, "README.md", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feature")
    r = run(repo / "tests", "--diff", "base")
    assert (r.returncode, r.stdout) == (0, "clean: 0 changed test files\n")


def test_cli_diff_with_clean_changed_tests_counts_them(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "README.md", "x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feature")
    put(repo, "tests/test_new.py", "def test_a():\n    assert 1 + 1 == 2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feature")
    r = run(repo / "tests", "--diff", "base")
    assert (r.returncode, r.stdout) == (0, "clean: 1 changed test files\n")


def test_cli_diff_with_an_unknown_base_is_a_git_error(tmp_path):
    repo = make_repo(tmp_path)
    put(repo, "tests/test_old.py", BAD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    r = run(repo / "tests", "--diff", "no-such-ref")
    assert r.returncode == 2
