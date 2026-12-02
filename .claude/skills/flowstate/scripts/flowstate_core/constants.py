"""Timing and exit values retained for legacy ledger callers."""

BUSY_RETRY_SECONDS = 0.05  # 40 retries cover roughly two seconds of Windows sharing violations.
LOCK_RETRY_SECONDS = 0.02  # Existing lock polling interval, in seconds.
EXIT_ALREADY_ANSWERED = 3  # First-answer-wins exit status, so a second answering channel can tell.
EXIT_INVALID_ITEM = 2  # Same exit status as the existing ledger item validation.
EXIT_BUSY = 4  # A ticket wake that lost the lease; distinct from 3 so a caller can tell it from "already answered".

DEFAULT_ASK_AGE_HOURS = 4  # Surface missed asks within a working day.
HOURS_PER_DAY = 24  # Standard duration for age display.
QUESTION_LINE_WIDTH = 240  # Line budget for one question or takeover row.
