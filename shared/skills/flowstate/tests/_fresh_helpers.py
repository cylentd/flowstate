"""Shared helpers for the portability proofs. A uniquely named module, because two tests dirs
that both import `conftest` by name collide when pytest collects them in one run."""
import os
import subprocess
import sys
from pathlib import Path

from _ledger_write_guard import PROTECTED_LEDGER_ENV, WRITE_DENIED

FLOWSTATE = Path(__file__).resolve().parents[1]
REAL_LEDGER = Path.home() / ".agent-conductor" / "ledger.json"  # read at import, before any test changes anything
STRIPPED_PREFIXES = ("FLOWSTATE", "AGENT_CONDUCTOR", "CLAUDE_CONDUCTOR", "T3CODE", "GIT_")


def sandbox_env(home, *, guard_child=True):
    env = {name: value for name, value in os.environ.items() if not name.startswith(STRIPPED_PREFIXES)}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONDONTWRITEBYTECODE="1")
    if guard_child:
        entries = (str(FLOWSTATE / "tests"), env.get("PYTHONPATH"))
        env["PYTHONPATH"] = os.pathsep.join(filter(None, entries))
        env[PROTECTED_LEDGER_ENV] = str(REAL_LEDGER.resolve())
    return env


def write_brief(folder, attempt):
    """A brief the linter accepts: names the attempt and carries an Impact & Test Plan block."""
    path = Path(folder) / f"{attempt}-brief.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"Attempt {attempt}: build the unit.\n\nImpact & Test Plan:\n- Files to touch: app\n"
                    "- Expected land lane / fallback risk: scoped lane\n- Lowest test layer: unit\n"
                    "- Explicit skip/deferral: full suite at land\n", encoding="utf-8")
    return path


def run(args, env, cwd):
    done = subprocess.run([sys.executable, *map(str, args)], env=env, cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8")
    if PROTECTED_LEDGER_ENV in env and any(line.startswith(WRITE_DENIED) for line in done.stderr.splitlines()):
        raise AssertionError(done.stderr)
    return done
