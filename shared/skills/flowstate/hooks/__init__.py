"""Portable Flowstate hooks for Claude Code."""
from pathlib import Path

BUNDLED_CLI = Path(__file__).resolve().parents[1] / "scripts" / "flowstate.py"
# Retain the legacy subprocess limit for ledger hello and brief.
LEDGER_TIMEOUT_SECONDS = 20
# A source checkout places this file in shared/skills/flowstate/hooks/.
SHARED_DIRECTORY_DEPTH = 3
# Context notices display decimal thousands of tokens.
TOKENS_PER_K = 1_000
