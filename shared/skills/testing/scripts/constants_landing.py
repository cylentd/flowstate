"""Owner-requested five-minute progress checkpoint; not a gate timeout or waiver."""
from pathlib import Path

CHECKPOINT_SECONDS = 300
CANCELLATION_GRACE_SECONDS = 5
INTERRUPTED_EXIT_CODE = 130
SLOTS_ENV = "LAND_SLOTS"
DEFAULT_SLOTS = 1
SLOT_POLL_SECONDS = 5
RUN_ARGS_MIN = 3  # "run", "--", then at least one command word
SLOTS_HOME = Path.home() / ".agent-land" / "slots"
REPO_KEY_HASH_LENGTH = 12
GIT_REPO_TIMEOUT_SECONDS = 10
