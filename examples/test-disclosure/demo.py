"""Build a two-commit repository with a disclosed test change, then list the disclosures.

Usage: python demo.py <new-empty-directory>
"""
import subprocess
import sys
from pathlib import Path

LOG = ["git", "log", "--extended-regexp", "--grep=^(Test-Reapproved|Test-Tightened):",
       "--format=%h %s%n%b"]
LOG_TEXT = "git log --extended-regexp --grep='^(Test-Reapproved|Test-Tightened):' --format='%h %s%n%b'"
IDENTITY = ["-c", "user.name=Demo", "-c", "user.email=demo@example.invalid", "-c", "commit.gpgsign=false"]

CODE = "def count(text):\n    return len(text.split())\n"
WEAK = "from code import count\n\n\ndef test_count():\n    assert count('a b') > 0\n"
STRONG = "from code import count\n\n\ndef test_count():\n    assert count('a b') == 2\n"
DISCLOSURE = "Test-Tightened: test_count asserts the exact count, not just a positive one"


def git(root, *args):
    done = subprocess.run(["git", *IDENTITY, *args], cwd=root, capture_output=True, text=True,
                          encoding="utf-8")
    if done.returncode:
        sys.exit(done.stderr)
    return done.stdout


def main(target):
    root = Path(target)
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "feature")
    (root / "code.py").write_text(CODE, encoding="utf-8")
    (root / "test_code.py").write_text(WEAK, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "Add count with a weak test")
    (root / "test_code.py").write_text(STRONG, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "Tighten the count test", "-m", DISCLOSURE)
    print(f"$ {LOG_TEXT}")
    print(git(root, *LOG[1:]), end="")
    print("$ git diff HEAD~1 HEAD -- test_code.py   # the reviewer compares this to the disclosure")
    print(git(root, "diff", "HEAD~1", "HEAD", "--", "test_code.py"), end="")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
