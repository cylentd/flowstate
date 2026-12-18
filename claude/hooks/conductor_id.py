"""Compatibility adapter for the portable Flowstate hook."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "shared" / "skills"))
from flowstate.hooks.conductor_id import *  # noqa: E402,F403
