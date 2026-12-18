"""Compatibility import for the skill-local model_fallback module."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "skills" / "flowstate" / "scripts"))
from flowstate_core import model_fallback as _implementation  # noqa: E402
# By-path loads star-export names; patching that shim does not patch the implementation.
from flowstate_core.model_fallback import *  # noqa: E402,F403

if __name__ in sys.modules:
    sys.modules[__name__] = _implementation
