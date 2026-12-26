"""One `flowstate` for the whole pytest process: the CLI module, which also holds the skill's subpackages."""
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL / "scripts"))
import flowstate  # noqa: E402  (scripts/flowstate.py)

# CLI tests use `import flowstate`; hook tests use `from flowstate.hooks` and `from flowstate.scripts`.
flowstate.__path__ = [str(SKILL)]
