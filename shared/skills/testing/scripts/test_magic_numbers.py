"""Tests for magic_numbers.gate_check, the land gate's `magic` check, on real throwaway git repos."""
import datetime
import json
import os
import subprocess
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import land_gate  # noqa: E402
import magic_numbers  # noqa: E402

AFTER = datetime.date(2026, 10, 20)
BEFORE = datetime.date(2026, 10, 1)
DEFAULT_DEADLINE = datetime.date(2026, 10, 15)
CAP = 30
BARE = "def f(x):\n    return x * 42\n"


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={repo.parent / 'nohooks'}", *args],
        capture_output=True, text=True, check=True,
    )


def write(repo, files):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
    git(repo, "add", "-A")


@pytest.fixture
def build(tmp_path):
    """build(base_files) -> repo on branch `work`, whose base commit holds base_files."""
    def make(base_files=None):
        r = tmp_path / "repo"
        r.mkdir()
        (tmp_path / "nohooks").mkdir()
        git(r, "init", "-q", "-b", "base")
        write(r, {"README.md": "x\n", **(base_files or {})})
        git(r, "commit", "-q", "-m", "base")
        git(r, "checkout", "-q", "-b", "work")
        return r
    return make


def commit(repo, files):
    write(repo, files)
    git(repo, "commit", "-q", "-m", "change")


def gate(repo, config=None, today=AFTER):
    return magic_numbers.gate_check(str(repo), "base", config or {}, today=today)


def run_cli(repo, *extra):
    return subprocess.run([sys.executable, os.path.join(HERE, "magic_numbers.py"), "--repo", str(repo),
                           "--base", "base", *extra], capture_output=True, text=True)


def with_change(build, files, config=None, today=AFTER, base_files=None):
    repo = build(base_files)
    commit(repo, files)
    return gate(repo, config, today)


# ------------------------------------------------------------------ what counts as a finding


def test_a_bare_literal_on_an_added_line_fails_on_or_after_fail_after(build):
    code, lines = with_change(build, {"src/app.py": BARE})
    assert code == 1
    assert 'src/app.py:2: 42 in "return x * 42"' in lines


def test_the_same_literal_before_fail_after_warns_and_passes(build):
    code, lines = with_change(build, {"src/app.py": BARE}, today=BEFORE)
    assert code == 0
    assert 'WARN src/app.py:2: 42 in "return x * 42"' in lines


def test_the_default_fail_after_is_2026_10_15(build):
    repo = build()
    commit(repo, {"src/app.py": BARE})
    day_before = gate(repo, today=DEFAULT_DEADLINE - datetime.timedelta(days=1))[0]
    on_day = gate(repo, today=DEFAULT_DEADLINE)[0]
    assert (day_before, on_day) == (0, 1)


def test_a_configured_fail_after_moves_the_deadline(build):
    code, _ = with_change(build, {"src/app.py": BARE}, {"magic": {"fail_after": "2026-12-01"}})
    assert code == 0


def test_an_old_unchanged_literal_is_ignored(build):
    old = {"src/app.py": "def f(x):\n    return x * 42\n"}
    code, lines = with_change(build, {"src/other.py": "y = 'a'\n"}, base_files=old)
    assert code == 0, lines


def test_a_new_line_beside_an_old_literal_is_judged_alone(build):
    old = {"src/app.py": "def f(x):\n    return x * 42\n"}
    code, lines = with_change(build, {"src/app.py": "def f(x):\n    return x * 42\n\n\ndef g(x):\n    return x + 7\n"},
                              base_files=old)
    assert code == 1
    assert [ln for ln in lines if ln.startswith("src/")] == ['src/app.py:6: 7 in "return x + 7"']


@pytest.mark.parametrize("literal", ["0", "1", "-1", "0.0", "1.0"])
def test_zero_one_and_minus_one_are_not_findings(build, literal):
    code, lines = with_change(build, {"src/app.py": f"y = f(x, {literal})\n"})
    assert code == 0, lines


@pytest.mark.parametrize("literal", ["2", "2.0", "-2"])
def test_two_is_not_a_finding(build, literal):
    """Owner 2026-10-07: halves, squares, pairs and exit code 2 are idiom, not tuning."""
    code, lines = with_change(build, {"src/app.py": f"y = f(x, {literal})\n"})
    assert code == 0, lines


@pytest.mark.parametrize("path, line", [
    ("src/app.py", "y = round(x, 3)\n"),
    ("src/app.py", "y = round(f(x, g), 4)\n"),
    ("src/app.py", "y = df.round(3)\n"),
    ("src/app.js", "const y = x.toFixed(3);\n"),
    ("src/app.js", "const y = x.toPrecision(5);\n"),
])
def test_rounding_digits_are_not_findings(build, path, line):
    """Display precision, not a threshold (Owner 2026-10-07)."""
    code, lines = with_change(build, {path: line})
    assert code == 0, lines


def test_a_number_being_rounded_is_still_a_finding(build):
    code, lines = with_change(build, {"src/app.py": "y = round(x * 7, 3)\n"})
    assert code == 1
    assert [ln for ln in lines if ln.startswith("src/")] == ['src/app.py:1: 7 in "y = round(x * 7, 3)"']


def test_a_number_as_a_non_last_argument_of_round_is_a_finding(build):
    code, _ = with_change(build, {"src/app.py": "y = round(3, x)\n"})
    assert code == 1


@pytest.mark.parametrize("literal, shown", [("0xFF", "0xFF"), ("3.14", "3.14"), ("1_000", "1_000"),
                                            ("1e6", "1e6"), ("-5", "-5")])
def test_ints_floats_hex_and_negatives_are_findings(build, literal, shown):
    code, lines = with_change(build, {"src/app.py": f"y = f(x, {literal})\n"})
    assert code == 1
    assert f"src/app.py:1: {shown} in" in "\n".join(lines)


def test_a_binary_minus_is_not_part_of_the_literal(build):
    code, lines = with_change(build, {"src/app.py": "y = n-5\n"})
    assert code == 1
    assert "src/app.py:1: 5 in" in "\n".join(lines)


def test_digits_inside_identifiers_are_not_literals(build):
    code, lines = with_change(build, {"src/app.py": "x2 = h1 + y_3 + a.b4\n"})
    assert code == 0, lines


@pytest.mark.parametrize("path, text", [
    ("src/a.py", "y = f(x, 42)\n"),
    ("src/a.js", "const y = f(x, 42);\n"),
    ("src/a.ts", "const y = f(x, 42);\n"),
    ("src/A.java", "int y = f(x, 42);\n"),
    ("src/a.go", "y := f(x, 42)\n"),
    ("src/a.ps1", "$y = f $x 42\n"),
    ("src/a.sh", "sleep 42\n"),
])
def test_a_bare_literal_is_found_in_every_source_language(build, path, text):
    code, _ = with_change(build, {path: text})
    assert code == 1


# ------------------------------------------------------------------ strings and comments


@pytest.mark.parametrize("path, text", [
    ("src/a.py", "y = 'port 8080'\n"),
    ("src/a.py", 'y = "port 8080"\n'),
    ("src/a.py", "y = f'port {x} 8080'\n"),
    ("src/a.py", "y = f(x)  # retry 8080 times\n"),
    ("src/a.py", '"""Docs.\n\nexit 8080 here\n"""\n'),
    ("src/a.js", "const y = `port ${x} 8080`;\n"),
    ("src/a.js", "const y = f(x); // retry 8080 times\n"),
    ("src/a.js", "const y = f(x); /* 8080 */\n"),
    ("src/a.js", "/*\n * wait 8080\n */\nconst y = f(x);\n"),
    ("src/a.go", "y := `raw 8080`\n"),
    ("src/a.ps1", "$y = 'port 8080'\n"),
    ("src/a.ps1", "$y = f $x # retry 8080\n"),
    ("src/a.sh", "echo \"port 8080\"\n"),
    ("src/a.sh", "echo ok # retry 8080\n"),
])
def test_literals_inside_strings_and_comments_pass(build, path, text):
    code, lines = with_change(build, {path: text})
    assert code == 0, lines


def test_a_literal_after_a_string_on_the_same_line_is_still_found(build):
    code, _ = with_change(build, {"src/app.py": "y = f('a', 42)\n"})
    assert code == 1


def test_an_added_line_inside_an_old_docstring_is_a_string(build):
    old = {"src/app.py": '"""Docs.\n\nend\n"""\n'}
    code, lines = with_change(build, {"src/app.py": '"""Docs.\n\nretry 8080 times\nend\n"""\n'}, base_files=old)
    assert code == 0, lines


# ------------------------------------------------------------------ the ways out


@pytest.mark.parametrize("path, text", [
    ("src/a.py", "MAX_RETRIES = 42\n"),
    ("src/a.py", "MAX_RETRIES: int = 42\n"),
    ("src/a.py", "SEED, DRAWS = 42, 7\n"),
    ("src/a.js", "const MAX_RETRIES = 42;\n"),
    ("src/a.ts", "export const MAX_RETRIES = 42;\n"),
    ("src/a.ps1", "$MAX_RETRIES = 42\n"),
    ("src/A.java", "private static final int MAX_RETRIES = 42;\n"),
    ("src/a.go", "const MAX_RETRIES = 42\n"),
])
def test_a_line_defining_an_upper_case_constant_passes(build, path, text):
    code, lines = with_change(build, {path: text})
    assert code == 0, lines


def test_a_lower_case_assignment_is_not_a_constant_definition(build):
    code, _ = with_change(build, {"src/app.py": "max_retries = 42\n"})
    assert code == 1


@pytest.mark.parametrize("path", ["src/constants.py", "src/config.js", "lib/settings.ts", "tokens.py",
                                  "src/constants_net.py"])
def test_files_matching_the_default_constants_globs_pass(build, path):
    code, lines = with_change(build, {path: "x = 42\n"})
    assert code == 0, lines


def test_configured_constants_globs_replace_the_defaults(build):
    code, _ = with_change(build, {"src/constants.py": "x = 42\n"}, {"magic": {"constants": ["lib/**"]}})
    assert code == 1


def test_a_file_under_a_configured_constants_glob_passes(build):
    code, lines = with_change(build, {"lib/tuning.py": "x = 42\n"}, {"magic": {"constants": ["lib/**"]}})
    assert code == 0, lines


@pytest.mark.parametrize("path, text", [
    ("src/a.py", "y = f(x, 42)  # magic-ok: the vendor's page size\n"),
    ("src/a.js", "const y = f(x, 42); // magic-ok: the vendor's page size\n"),
    ("src/a.ps1", "$y = f $x 42 # magic-ok: the vendor's page size\n"),
])
def test_a_suppression_comment_with_a_reason_passes(build, path, text):
    code, lines = with_change(build, {path: text})
    assert code == 0, lines


@pytest.mark.parametrize("text", [
    "y = f(x, 42)  # magic-ok:\n",
    "y = f(x, 42)  # magic-ok:   \n",
    "y = f(x, 42)  # magic-ok\n",
])
def test_a_suppression_comment_without_a_reason_still_fails(build, text):
    code, _ = with_change(build, {"src/app.py": text})
    assert code == 1


def test_the_suppression_text_inside_a_string_does_not_suppress(build):
    code, _ = with_change(build, {"src/app.py": "y = f(x, 42, '# magic-ok: nope')\n"})
    assert code == 1


def test_a_number_in_the_allow_list_passes(build):
    code, lines = with_change(build, {"src/app.py": BARE}, {"magic": {"allow": [42]}})
    assert code == 0, lines


def test_a_negative_number_in_the_allow_list_passes(build):
    code, lines = with_change(build, {"src/app.py": "y = f(x, -5)\n"}, {"magic": {"allow": [-5]}})
    assert code == 0, lines


def test_a_number_beside_an_allowed_one_still_fails(build):
    code, _ = with_change(build, {"src/app.py": "y = f(7, 42)\n"}, {"magic": {"allow": [42]}})
    assert code == 1


# ------------------------------------------------------------------ scope


def test_test_files_are_ignored(build):
    code, lines = with_change(build, {"tests/test_app.py": "def test_a():\n    assert f(2) == 42\n"})
    assert code == 0, lines


def test_docs_json_and_css_are_ignored(build):
    code, lines = with_change(build, {"docs/a.md": "x 42\n", "data.json": '{"a": 42}\n', "s.css": "a { top: 42px }\n"})
    assert code == 0, lines


# ------------------------------------------------------------------ configuration errors


@pytest.mark.parametrize("block", [
    "text",
    {"allow": "42"},
    {"allow": ["42"]},
    {"allow": [True]},
    {"constants": "lib/**"},
    {"constants": [3]},
    {"fail_after": "soon"},
    {"fail_after": 20261015},
    {"nonsense": 1},
])
def test_a_malformed_magic_block_is_code_2(build, block):
    code, lines = with_change(build, {"src/app.py": BARE}, {"magic": block})
    assert code == 2
    assert "magic" in "\n".join(lines)


def test_an_unknown_base_is_code_2(build):
    repo = build()
    code, _ = magic_numbers.gate_check(str(repo), "nope", {}, today=AFTER)
    assert code == 2


# ------------------------------------------------------------------ output


def test_no_findings_prints_the_count_of_added_source_lines(build):
    code, lines = with_change(build, {"src/app.py": "x = 'a'\ny = 'b'\n"})
    assert (code, lines) == (0, ["ok: no magic numbers in 2 added lines"])


def test_findings_end_with_one_fix_line(build):
    _, lines = with_change(build, {"src/app.py": BARE})
    fixes = [ln for ln in lines if ln.startswith("Fix:")]
    assert fixes == ["Fix: name it in a constants file with a comment saying where it came from, "
                     "or end the line with `# magic-ok: <reason>`."]


def test_findings_past_the_cap_collapse_into_a_count(build):
    extra = 2
    body = "".join(f"y{i} = f(x, 42)\n" for i in range(CAP + extra))
    _, lines = with_change(build, {"src/app.py": body})
    shown = [ln for ln in lines if ln.startswith("src/")]
    assert (len(shown), f"+{extra} more" in lines) == (CAP, True)


def test_a_line_with_two_literals_reports_each(build):
    _, lines = with_change(build, {"src/app.py": "y = f(7, 42)\n"})
    assert [ln for ln in lines if ln.startswith("src/")] == [
        'src/app.py:1: 7 in "y = f(7, 42)"', 'src/app.py:1: 42 in "y = f(7, 42)"']


# ------------------------------------------------------------------ the land gate and the command line


def test_land_gate_registers_magic_after_lint_as_a_fast_check():
    names = [c[0] for c in land_gate.CHECKS]
    row = land_gate.CHECKS[names.index("magic")]
    assert (row, names.index("magic")) == (("magic", "magic_numbers", "gate_check", False), names.index("lint") + 1)


def test_land_gate_resolves_the_magic_check_to_the_gate_function():
    assert land_gate.resolve("magic_numbers", "gate_check") is magic_numbers.gate_check


def test_the_command_line_exits_1_and_prints_findings_past_the_deadline(build):
    repo = build()
    commit(repo, {"src/app.py": BARE, ".testing.json": json.dumps({"magic": {"fail_after": "1999-01-01"}})})
    r = run_cli(repo)
    assert r.returncode == 1
    assert "src/app.py:2: 42" in r.stdout


def test_the_command_line_exits_0_before_the_deadline(build):
    repo = build()
    commit(repo, {"src/app.py": BARE, ".testing.json": json.dumps({"magic": {"fail_after": "2999-01-01"}})})
    assert run_cli(repo).returncode == 0


def test_the_command_line_exits_2_on_an_unknown_base(build):
    repo = build()
    r = subprocess.run([sys.executable, os.path.join(HERE, "magic_numbers.py"), "--repo", str(repo),
                        "--base", "nope"], capture_output=True, text=True)
    assert r.returncode == 2


def test_the_json_flag_prints_the_code_and_the_findings(build):
    repo = build()
    commit(repo, {"src/app.py": BARE, ".testing.json": json.dumps({"magic": {"fail_after": "1999-01-01"}})})
    data = json.loads(run_cli(repo, "--json").stdout)
    assert (data["code"], data["findings"]) == (1, [
        {"path": "src/app.py", "line": 2, "literal": "42", "text": "return x * 42"}])
