#!/usr/bin/env python3
"""Run or load the skill CLI in this namespace for legacy by-path consumers."""
import sys
from pathlib import Path

_entry = Path(__file__).resolve().parents[1] / "shared" / "skills" / "flowstate" / "scripts" / "flowstate.py"
sys.path.insert(0, str(_entry.parent))
# Unlike the star-export shims, this entry point executes the CLI in its own namespace.
exec(compile(_entry.read_bytes(), str(_entry), "exec"), globals())
