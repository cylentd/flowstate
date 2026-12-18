"""Tests for codex_suite_rules.py: Codex's forbidden rules must stay a subset of what suite_check refuses."""
import itertools
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "shared" / "hooks"))
import codex_suite_rules  # noqa: E402
from suite_check import CODEX_PREFIXES, check  # noqa: E402


def _rules(text):
    """Run the rules file with prefix_rule stubbed; return the recorded calls."""
    calls = []
    exec(text, {"prefix_rule": lambda **kwargs: calls.append(kwargs)})
    return calls


def _argvs(pattern):
    """Every concrete argv a pattern matches (a list element is a set of alternatives)."""
    options = [p if isinstance(p, list) else [p] for p in pattern]
    return [list(argv) for argv in itertools.product(*options)]


def test_one_forbidden_rule_per_prefix():
    calls = _rules(codex_suite_rules.render())

    assert len(calls) == len(CODEX_PREFIXES)
    assert {c["decision"] for c in calls} == {"forbidden"}
    assert all(c["justification"] for c in calls)


def test_every_argv_codex_forbids_is_refused_by_suite_check():
    argvs = [argv for call in _rules(codex_suite_rules.render()) for argv in _argvs(call["pattern"])]

    assert argvs
    assert [a for a in argvs if check(" ".join(a)) is None] == []


def test_codex_forbids_the_two_unconditional_commands():
    argvs = [argv for call in _rules(codex_suite_rules.render()) for argv in _argvs(call["pattern"])]

    assert ["python", "scripts/run_suites.py"] in argvs
    assert ["npm", "run", "check"] in argvs


def test_main_writes_the_rules_file_and_check_passes_after(tmp_path, capsys):
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    rules = home / ".codex" / "rules" / "suite-guard.rules"

    assert codex_suite_rules.main(["--check"], home) == 1
    assert not rules.exists()
    assert codex_suite_rules.main([], home) == 0
    assert rules.read_text(encoding="utf-8") == codex_suite_rules.render()
    assert codex_suite_rules.main(["--check"], home) == 0
    assert "wrote" in capsys.readouterr().out


def test_a_machine_with_no_codex_is_left_alone(tmp_path):
    empty = tmp_path / "other"
    empty.mkdir()

    assert codex_suite_rules.main([], empty) == 0
    assert list(empty.iterdir()) == []
