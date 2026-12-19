import ast
from pathlib import Path
import subprocess
import sys

import pytest

import pr_gate as gate

SCRIPTS = Path(__file__).resolve().parent
TEMPLATE = SCRIPTS.parent / "shared/templates/flowstate-pr-gate.yml"


def _sibling_imports(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    return sorted(n for n in names if (SCRIPTS / f"{n}.py").is_file())


def test_pr_gate_runs_isolated_beside_only_its_sibling_modules(tmp_path):
    for name in ["pr_gate", *_sibling_imports(SCRIPTS / "pr_gate.py")]:
        (tmp_path / f"{name}.py").write_text((SCRIPTS / f"{name}.py").read_text(encoding="utf-8"), encoding="utf-8")
    run = subprocess.run([sys.executable, "-I", str(tmp_path / "pr_gate.py"), "--help"],
                         capture_output=True, text=True, cwd=tmp_path)
    assert (run.returncode, "ModuleNotFoundError" in run.stderr) == (0, False), run.stderr


def test_adopter_template_fetches_every_sibling_module_pr_gate_imports():
    template = TEMPLATE.read_text(encoding="utf-8")
    siblings = _sibling_imports(SCRIPTS / "pr_gate.py")
    assert "leak_scan" in siblings
    assert [n for n in siblings if f"scripts/{n}.py" not in template] == []


def test_committed_leak_blocks_even_with_clean_worktree(batch, tmp_path):
    file = tmp_path / ".env"
    file.write_text("needs-david --david\nAsk " + "Da" + "vid\n")
    _commit_all()
    file.write_text("clean")
    assert gate.check("HEAD^", "HEAD") == [".env:2: personal name"]


@pytest.mark.parametrize("lines,level", [(1199, "pass"), (1200, "warn"), (2500, "warn"), (2501, "fail")])
def test_handwritten_cap(lines, level):
    stats = f"{lines}\t0\tapp.py\09999\t0\tyarn.lock\09999\t0\tx.generated.ts\0-\t-\tx.bin\0"
    assert gate.size(stats) == (level, lines)


def test_exclusion_returns_path_to_repo_owner():
    scopes = {"ui": {"paths": ["ui/**"], "exclude": ["ui/shared/**"]}}
    assert gate.ownership(scopes, ["ui/index.js"]) == []
    assert gate.ownership(scopes, ["ui/index.js", "ui/shared/x.js", "README.md"]) == []
    scopes["api"] = {"paths": ["api/**"]}
    assert gate.ownership(scopes, ["ui/index.js", "api/x.py"]) == ["Split changes by owner: api, ui"]


def test_lost_assertion_needs_both_disclosures():
    path = "tests/test_a.py"
    before = "def test_a():\n    assert result\n"
    after = "def test_a():\n    pass\n"
    trailers = "Test-Reapproved: tests/test_a.py obsolete case"
    assert gate.disclosures(path, before, after, trailers) == ["Assertion-Removed: <reason>"]
    assert gate.disclosures(path, before, after, trailers + "\nAssertion-Removed: obsolete") == []


def _commit_all():
    subprocess.run(["git", "add", "-f", "."], check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-m", "change"], check=True)


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-b", "seed"], check=True)
    (tmp_path / "flowstate.json").write_text('{"scopes":{"a":{"paths":["a"]},"b":{"paths":["b"]}}}')
    (tmp_path / "test_a.py").write_text("def test_a(): assert True\n")
    _commit_all()
    (tmp_path / ".gitattributes").write_text("a linguist-generated -diff\n")
    (tmp_path / "a").write_text("line\n" * 2501)
    (tmp_path / "b").write_text("another scope\n")
    (tmp_path / "test_a.py").write_text("def test_a(): pass\n")
    _commit_all()


def test_head_attributes_cannot_hide_additions(batch):
    assert "Split the PR to stay within 2500 additions." in gate.check("HEAD^", "HEAD")


def test_merge_group_only_checks_disclosures(batch):
    assert gate.check("HEAD^", "HEAD", "merge_group") == [
        "test_a.py: add commit trailer Test-Reapproved: test_a.py <reason>",
        "test_a.py: add commit trailer Assertion-Removed: <reason>",
    ]
