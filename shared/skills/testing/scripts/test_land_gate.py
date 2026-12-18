"""Tests for land_gate.py: the glob rules, then real throwaway git repos."""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPT = os.path.join(HERE, "land_gate.py")

import land_gate as gate  # noqa: E402

# ---------------------------------------------------------------- globs

GLOB_CASES = [
    ("**/tests/**", "tests/a.py", True),
    ("**/tests/**", "pkg/tests/deep/a.py", True),
    ("**/tests/**", "pkg/testsuite/a.py", False),
    ("**/*.py", "a.py", True),
    ("**/*.py", "x/y/a.py", True),
    ("**/*.py", "a.pyc", False),
    ("**/test_*.py", "x/test_a.py", True),
    ("**/test_*.py", "test_a.py", True),
    ("**/test_*.py", "x/a_test.py", False),
    ("**/*.test.*", "web/a.test.js", True),
    ("**/*.test.*", "web/a.js", False),
    ("dist/**", "dist/a.js", True),
    ("dist/**", "src/dist/a.js", False),
    ("docs/**", "docs/a/b.md", True),
    ("**/*.min.js", "static/a.min.js", True),
    ("**/src/test/**", "app/src/test/java/FooTest.java", True),
    ("**/src/test/**", "app/src/main/java/Foo.java", False),
    ("*.md", "README.md", True),
    ("*.md", "docs/README.md", False),
    ("a?.py", "ab.py", True),
    ("a?.py", "a/.py", False),
]


@pytest.mark.parametrize("pattern,path,expected", GLOB_CASES)
def test_glob_match(pattern, path, expected):
    assert gate.glob_match(pattern, path) is expected


def test_windows_separators_are_normalised():
    assert gate.glob_match("**/tests/**", "pkg\\tests\\a.py")
    assert gate.normalise(".\\a\\b.py") == "a/b.py"


CLASS_CASES = [
    ("tests/test_a.py", "test"),
    ("src/app.py", "source"),
    ("src/app.test.ts", "test"),
    ("src/__tests__/a.js", "test"),
    ("app/src/test/java/FooTest.java", "test"),
    ("app/src/main/java/Foo.java", "source"),
    ("pkg/foo_test.go", "test"),
    ("pkg/foo.go", "source"),
    ("scripts/land.ps1", "source"),
    ("scripts/run.sh", "source"),
    ("conftest.py", "test"),
    ("README.md", "ignore"),
    ("docs/guide.py", "ignore"),
    ("package.json", "ignore"),
    ("site/app.css", "ignore"),
    ("site/index.html", "ignore"),
    ("dist/bundle.js", "ignore"),
    ("static/a.min.js", "ignore"),
    ("tests/golden/render.json", "ignore"),
    ("Dockerfile", "other"),
    ("data/rows.csv", "other"),
]


@pytest.mark.parametrize("path,kind", CLASS_CASES)
def test_default_classification(path, kind):
    assert gate.classify(path, gate.load_config(None)) == kind


def test_config_overrides_one_key_and_keeps_the_others():
    cfg = gate.parse_config({"source": ["lib/**"], "tests": ["spec/**"]})
    assert gate.classify("lib/a.rb", cfg) == "source"
    assert gate.classify("spec/a_spec.rb", cfg) == "test"
    assert gate.classify("src/app.py", cfg) == "other"  # default source list was replaced
    assert gate.classify("README.md", cfg) == "ignore"  # ignore list kept


def test_config_rejects_a_wrong_shape():
    with pytest.raises(ValueError):
        gate.parse_config({"source": "lib/**"})
    with pytest.raises(ValueError):
        gate.parse_config(["lib/**"])


# ---------------------------------------------------------------- real repos


def git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check)


def make_repo(tmp_path):  # shape: allow also used by test_evidence_check.repo_template
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    nohooks = r / ".git" / "nohooks"
    nohooks.mkdir()
    git(r, "config", "core.hooksPath", ".git/nohooks")
    (r / "README.md").write_text("x\n")
    (r / "app.py").write_text("print('v1')\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


def commit(repo, files, message="change"):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def run_gate(repo, *extra, only="test-first"):
    picked = ["--only", only] if only else []
    return subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--base", "base", *picked, *extra],
                          capture_output=True, text=True, encoding="utf-8")


def test_source_and_test_changed_passes(repo):
    commit(repo, {"app.py": "print('v2')\n", "tests/test_app.py": "def test_a():\n    assert 1\n"})
    r = run_gate(repo)
    assert r.returncode == 0, r.stdout + r.stderr


def test_source_only_fails_and_names_the_files_and_the_fix(repo):
    commit(repo, {"app.py": "print('v2')\n", "lib/util.py": "x = 1\n"})
    r = run_gate(repo)
    assert r.returncode == 1
    assert "app.py" in r.stdout and "lib/util.py" in r.stdout
    assert "Test-Exempt: <reason>" in r.stdout


def test_exempt_trailer_passes_and_prints_the_reason(repo):
    commit(repo, {"app.py": "print('v2')\n"},
           "rename a variable\n\nNo behaviour change.\n\nTest-Exempt: pure rename, no behaviour\n")
    r = run_gate(repo)
    assert r.returncode == 0
    assert "pure rename, no behaviour" in r.stdout


def test_exempt_trailer_on_an_earlier_branch_commit_counts(repo):
    commit(repo, {"app.py": "print('v2')\n"}, "first\n\nTest-Exempt: copy change")
    commit(repo, {"app.py": "print('v3')\n"}, "second")
    r = run_gate(repo)
    assert r.returncode == 0 and "copy change" in r.stdout


def test_exempt_trailer_with_an_empty_reason_fails(repo):
    commit(repo, {"app.py": "print('v2')\n"}, "change\n\nTest-Exempt:\n\nMore text on a later line.\n")
    r = run_gate(repo)
    assert r.returncode == 1


def test_exempt_trailer_with_only_spaces_fails(repo):
    commit(repo, {"app.py": "print('v2')\n"}, "change\n\nTest-Exempt:    \n")
    assert run_gate(repo).returncode == 1


def test_trailer_must_start_the_line(repo):
    commit(repo, {"app.py": "print('v2')\n"}, "mention Test-Exempt: nope in prose")
    assert run_gate(repo).returncode == 1


def test_exempt_trailer_on_the_base_does_not_count(repo):
    git(repo, "checkout", "-q", "base")
    git(repo, "commit", "-q", "--allow-empty", "-m", "old\n\nTest-Exempt: stale")
    git(repo, "checkout", "-q", "-B", "feature2")
    commit(repo, {"app.py": "print('v2')\n"})
    assert run_gate(repo).returncode == 1


def test_ignore_only_changes_pass_with_no_source_message(repo):
    commit(repo, {"README.md": "y\n", "config.json": "{}\n", "docs/a.md": "z\n", "style.css": "a{}\n"})
    r = run_gate(repo)
    assert r.returncode == 0
    assert "no source changes" in r.stdout


def test_tests_only_changes_pass(repo):
    commit(repo, {"tests/test_new.py": "def test_a():\n    assert 1\n"})
    assert run_gate(repo).returncode == 0


def test_no_changes_at_all_passes(repo):
    r = run_gate(repo)
    assert r.returncode == 0 and "no source changes" in r.stdout


def test_a_deleted_source_file_needs_no_test(repo):
    git(repo, "rm", "-q", "app.py")
    git(repo, "commit", "-q", "-m", "remove app")
    assert run_gate(repo).returncode == 0


def test_a_deleted_test_does_not_satisfy_the_gate(repo):
    git(repo, "checkout", "-q", "base")
    commit(repo, {"tests/test_old.py": "def test_a():\n    assert 1\n"}, "add test on base")
    git(repo, "checkout", "-q", "-B", "feature3")
    git(repo, "rm", "-q", "tests/test_old.py")
    commit(repo, {"app.py": "print('v2')\n"})
    assert run_gate(repo).returncode == 1


def test_testing_json_overrides_the_globs(repo):
    commit(repo, {".testing.json": json.dumps({"source": ["lib/**"], "tests": ["spec/**"]}),
                  "lib/a.rb": "x\n"})
    assert run_gate(repo).returncode == 1
    commit(repo, {"spec/a_spec.rb": "x\n"})
    assert run_gate(repo).returncode == 0


def test_testing_json_ignore_hides_a_source_file(repo):
    commit(repo, {".testing.json": json.dumps({"ignore": ["generated/**"]}),
                  "generated/out.py": "x = 1\n"})
    r = run_gate(repo)
    assert r.returncode == 0 and "no source changes" in r.stdout


def test_a_configured_source_glob_shadowed_by_the_default_ignore_is_found():
    cfg = {"source": ["site/*.html"]}
    assert gate.shadowed(cfg, ["site/index.html", "site/app.py"]) == [("source", "site/*.html", "site/index.html")]


def test_a_configured_tests_glob_shadowed_by_an_ignore_is_found():
    cfg = {"tests": ["golden/*.json"], "ignore": ["**/*.json"]}
    assert gate.shadowed(cfg, ["golden/a.json"]) == [("tests", "golden/*.json", "golden/a.json")]


def test_a_broad_glob_that_still_reaches_some_files_is_not_shadowed():
    cfg = {"tests": ["tests/**"]}
    assert gate.shadowed(cfg, ["tests/.frozen.json", "tests/test_a.py"]) == []


def test_a_default_source_glob_hidden_by_the_default_ignore_is_intended():
    assert gate.shadowed({}, ["docs/guide.py", "site/index.html"]) == []


def test_an_explicit_ignore_without_the_pattern_clears_the_shadow():
    cfg = {"source": ["site/*.html"], "ignore": ["docs/**"]}
    assert gate.shadowed(cfg, ["site/index.html"]) == []


def test_the_globs_check_fails_on_a_shadowed_source_glob(repo):
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py", "site/*.html"]}),
                  "site/index.html": "<p>x</p>\n"})
    r = run_gate(repo, only="globs")
    assert r.returncode == 1 and "site/*.html" in r.stdout


def test_a_glob_that_matches_no_file_is_not_shadowed():
    assert gate.shadowed({"source": ["site/*.html"]}, ["app.py"]) == []


def test_the_globs_check_fails_on_the_branch_that_adds_a_dead_glob(repo):
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py"]}), "site/index.html": "<p>x</p>\n"},
           "clean config on base")
    git(repo, "branch", "-f", "base")
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py", "site/*.html"]})})
    assert run_gate(repo, only="globs").returncode == 1


def test_the_globs_check_passes_on_the_branch_that_fixes_a_dead_glob(repo):
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py", "site/*.html"]}),
                  "site/index.html": "<p>x</p>\n"}, "dead glob on base")
    git(repo, "branch", "-f", "base")
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py", "site/*.html"], "ignore": ["docs/**"]})})
    assert run_gate(repo, only="globs").returncode == 0


def test_the_globs_check_passes_when_nothing_is_shadowed(repo):
    commit(repo, {".testing.json": json.dumps({"source": ["**/*.py"]})})
    assert run_gate(repo, only="globs").returncode == 0


def test_bad_testing_json_is_a_usage_error(repo):
    commit(repo, {".testing.json": "{not json", "app.py": "print('v2')\n"})
    assert run_gate(repo).returncode == 2


def test_unknown_base_is_a_git_error(repo):
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--base", "nope",
                        "--only", "test-first"], capture_output=True, text=True)
    assert r.returncode == 2
    assert "unknown base ref 'nope'" in r.stdout


def test_not_a_repo_is_a_git_error(tmp_path):
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(tmp_path), "--base", "base"],
                       capture_output=True, text=True)
    assert r.returncode == 2


def test_repo_defaults_to_the_current_directory(repo):
    commit(repo, {"app.py": "print('v2')\n"})
    r = subprocess.run([sys.executable, SCRIPT, "--base", "base", "--only", "test-first"],
                       capture_output=True, text=True, cwd=repo)
    assert r.returncode == 1


def test_a_path_with_spaces_and_unicode_is_classified(repo):
    commit(repo, {"my app/café.py": "x = 1\n"})
    r = run_gate(repo)
    assert r.returncode == 1 and "my app/café.py" in r.stdout


# ---------------------------------------------------------------- the check runner


def fake(code, calls=None, name="x"):
    def check(root, base, config):
        if calls is not None:
            calls.append((name, base, config))
        return code, [f"{name} said {code}"]
    return check


def test_every_check_runs_in_order_and_gets_the_config(repo, capsys):
    commit(repo, {".testing.json": json.dumps({"lint": {"paths": ["tests"]}})})
    calls = []
    code = gate.main(["--repo", str(repo), "--base", "base"],
                     checks=[("a", fake(0, calls, "a"), False), ("b", fake(0, calls, "b"), False)])
    assert code == 0
    assert calls == [("a", "base", {"lint": {"paths": ["tests"]}}), ("b", "base", {"lint": {"paths": ["tests"]}})]
    out = capsys.readouterr().out
    assert "[a] PASS" in out and "a said 0" in out and out.rstrip().endswith("land gate: PASS")


def test_the_worst_code_wins_and_the_failures_are_named(repo, capsys):
    code = gate.main(["--repo", str(repo), "--base", "base"],
                     checks=[("a", fake(1), False), ("b", fake(0), False), ("c", fake(2), False)])
    assert code == 2
    assert "land gate: FAIL (a, c)" in capsys.readouterr().out


def test_a_slow_check_is_skipped_after_a_failure_and_runs_after_passes(repo, capsys):
    calls = []
    assert gate.main(["--repo", str(repo), "--base", "base"],
                     checks=[("a", fake(1), False), ("slow", fake(0, calls, "slow"), True)]) == 1
    assert calls == [] and "[slow] skipped: a failed first" in capsys.readouterr().out
    assert gate.main(["--repo", str(repo), "--base", "base"],
                     checks=[("a", fake(0), False), ("slow", fake(0, calls, "slow"), True)]) == 0
    assert [c[0] for c in calls] == ["slow"]


def test_a_crashing_check_is_an_error_not_a_pass(repo, capsys):
    def boom(root, base, config):
        raise KeyError("lint")
    assert gate.main(["--repo", str(repo), "--base", "base"], checks=[("a", boom, False)]) == 2
    assert "crashed: KeyError" in capsys.readouterr().out


def test_a_check_that_is_not_installed_is_an_error(repo, capsys):
    assert gate.main(["--repo", str(repo), "--base", "base"], checks=[("a", None, False)]) == 2
    assert "not installed" in capsys.readouterr().out


def test_only_and_skip_pick_checks_by_name(repo):
    calls = []
    checks = [(n, fake(0, calls, n), False) for n in ("test-first", "lint", "freeze")]
    gate.main(["--repo", str(repo), "--base", "base", "--only", "lint,freeze", "--skip", "freeze"], checks=checks)
    assert [c[0] for c in calls] == ["lint"]


def test_an_unknown_check_name_is_a_usage_error(repo):
    r = run_gate(repo, only="lnt")
    assert r.returncode == 2 and "unknown check lnt" in r.stderr


def test_every_registered_check_resolves_to_a_function_or_none():
    for name, module, func, slow in gate.CHECKS:
        fn = gate.resolve(module, func)
        assert fn is None or callable(fn), name
    assert gate.resolve("land_gate", "check_test_first") is gate.check_test_first


# ---------------------------------------------------------------- the shrink-only backlog

import backlog  # noqa: E402


def backlog_commit(repo, data, message="change"):
    """Commit a backlog and, so no entry is stale, a file for every path an entry names."""
    files = {backlog.FILE: json.dumps(data)}
    for items in data.values():
        for entry in items:
            files[entry.split("::")[0]] = "x = 1\n"
    commit(repo, files, message)


def test_a_backlog_entry_added_on_the_branch_fails(repo):
    git(repo, "checkout", "-q", "base")
    backlog_commit(repo, {"lint": ["tests/test_a.py::test_x::NOASSERT"]}, "backlog")
    git(repo, "checkout", "-q", "-B", "feature4")
    backlog_commit(repo, {"lint": ["tests/test_a.py::test_x::NOASSERT", "tests/test_b.py::test_y::SLEEP"]})
    r = run_gate(repo, only="backlog")
    assert r.returncode == 1
    assert "lint: tests/test_b.py::test_y::SLEEP" in r.stdout
    assert "test_a.py" not in r.stdout.split("added")[1]


def test_a_backlog_that_shrinks_passes_and_counts_the_fixes(repo):
    git(repo, "checkout", "-q", "base")
    backlog_commit(repo, {"lint": ["a.py::x::NOASSERT", "b.py::y::SLEEP"]}, "backlog")
    git(repo, "checkout", "-q", "-B", "feature5")
    backlog_commit(repo, {"lint": ["a.py::x::NOASSERT"]})
    r = run_gate(repo, only="backlog")
    assert r.returncode == 0 and "1 entries, 1 fixed" in r.stdout


def test_a_new_check_may_start_its_backlog_once(repo):
    git(repo, "checkout", "-q", "base")
    backlog_commit(repo, {"lint": []}, "backlog")
    git(repo, "checkout", "-q", "-B", "feature6")
    backlog_commit(repo, {"lint": [], "limits": ["t.py::slow", "t.py::slower"]})
    r = run_gate(repo, only="backlog")
    assert r.returncode == 0 and "first backlog for 'limits': 2 entries" in r.stdout


def test_growth_is_judged_against_the_merge_base_not_the_base_tip(repo):
    git(repo, "checkout", "-q", "base")
    backlog_commit(repo, {"lint": ["a.py::x::NOASSERT", "b.py::y::SLEEP"]}, "backlog")
    git(repo, "checkout", "-q", "-B", "feature7")
    commit(repo, {"app.py": "print('v2')\n"})
    git(repo, "checkout", "-q", "base")
    backlog_commit(repo, {"lint": ["a.py::x::NOASSERT"]}, "base fixes b")
    git(repo, "checkout", "-q", "feature7")
    r = run_gate(repo, only="backlog")
    assert r.returncode == 0, r.stdout


def test_an_entry_naming_an_untracked_file_fails_and_names_it(repo):
    commit(repo, {backlog.FILE: json.dumps({"lint": ["Github/worker-app/tests/test_a.py::test_x::NOASSERT"],
                                            "limits": ["tests/test_a.py::test_y", "whole/missing.py"]}),
                  "tests/test_a.py": "x = 1\n"})
    r = run_gate(repo, only="backlog")
    assert r.returncode == 1
    assert "lint: Github/worker-app/tests/test_a.py::test_x::NOASSERT" in r.stdout
    assert "limits: whole/missing.py" in r.stdout
    assert "tests/test_a.py::test_y" not in r.stdout
    assert "remove or correct these entries" in r.stdout


def test_entries_naming_tracked_files_pass(repo):
    backlog_commit(repo, {"lint": ["app.py::x::NOASSERT"], "limits": ["README.md"]})
    assert run_gate(repo, only="backlog").returncode == 0


def test_a_malformed_backlog_is_an_error(repo):
    commit(repo, {backlog.FILE: json.dumps({"lint": "not a list"})})
    assert run_gate(repo, only="backlog").returncode == 2


def test_partition_splits_new_findings_from_fixed_entries():
    assert backlog.partition(["a", "b"], {"b", "c"}) == (["a"], ["c"])


def test_write_replaces_one_check_and_keeps_the_others(tmp_path):
    (tmp_path / backlog.FILE).write_text(json.dumps({"limits": ["t::slow"]}), encoding="utf-8")
    backlog.write(tmp_path, "lint", ["z", "a", "a"])
    assert backlog.load(tmp_path) == {"limits": ["t::slow"], "lint": ["a", "z"]}
    assert backlog.entries(tmp_path, "lint") == {"a", "z"}
