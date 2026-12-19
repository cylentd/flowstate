"""Tests for compound_check and the Claude adapter. Run: python test_compound_check.py"""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from compound_check import check  # noqa: E402

CLAUDE_HOOK = os.path.join(HERE, "..", "..", "claude", "hooks", "block-compound-bash.py")

# (command, expected_allowed)
CASES = [
    ("ls -la", True),
    ('git commit -m "a; b | c"', True),
    ("git add . && git commit -m x && git push", True),
    ("find . -name '*.md' -exec head -5 {} \\;", True),
    ("find . \\( -name a -o -name b \\) -print", True),
    ("grep -n foo\\|bar file.txt", True),
    ("python script.py 2>&1", True),
    ("cat file 2>/dev/null", True),
    ("cd foo && npm test | tail -5", False),
    ("ls; pwd", False),
    ("echo $(date)", False),
    ("cat <<EOF", False),
    ("echo hi > out.txt", False),
    ("sleep 5 &", False),
    ("(cd foo; ls)", False),
    ("for f in *.md; do cat $f; done", False),
    ("git add . && npm test", False),
]

# (case, stdin, expected_denied)
ADAPTER_CASES = [
    ("simple", json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls -la"}}), False),
    ("compound", json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls && pwd"}}), True),
    ("find-exec", json.dumps({"tool_name": "Bash", "tool_input": {"command": "find . -exec cat {} \\;"}}), False),
    ("malformed", "not json", False),
]


@pytest.mark.parametrize("command, allowed", CASES)
def test_check_allows_only_one_simple_command(command, allowed):
    assert (not check(command)) == allowed


@pytest.mark.parametrize("case, stdin, denied", ADAPTER_CASES, ids=[c[0] for c in ADAPTER_CASES])
def test_adapter_exits_zero_and_denies_only_compound_commands(case, stdin, denied, tmp_path):
    hooks = tmp_path / ".agents" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(os.path.join(HERE, "compound_check.py"), hooks)
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    done = subprocess.run([sys.executable, CLAUDE_HOOK], input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)

    assert done.returncode == 0
    assert ('"deny"' in done.stdout) == denied


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
