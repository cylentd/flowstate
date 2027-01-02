"""Timing and exit values retained for legacy ledger callers."""

from datetime import date

BUSY_RETRY_SECONDS = 0.05  # 40 retries cover roughly two seconds of Windows sharing violations.
LOCK_RETRY_SECONDS = 0.02  # Existing lock polling interval, in seconds.
LEDGER_LOCK_WAIT = 10.0  # Existing deadline for a contended ledger write.
LEDGER_LOCK_STALE = 30.0  # Existing recovery threshold for an abandoned ledger lock.
LEDGER_RETRIES = 40  # Existing retry count for Windows ledger sharing violations.
ATTEMPT_EXPIRY_HOURS = 24  # Release stale attempts one day after dispatch or delivery.
ATTEMPT_REPORT_WIDTH = 240  # Ledger #1171 S2: one short excerpt per attempt on the default read.
LEDGER_TOKEN_BYTES = 8  # Existing lock token suffix size.
REAP_TOKEN_BYTES = 4  # Existing stale lock filename suffix size.
EXIT_ALREADY_ANSWERED = 3  # First-answer-wins exit status used by the look page.
EXIT_INVALID_ITEM = 2  # Same exit status as the existing ledger item validation.
EXIT_BUSY = 4  # A ticket wake that lost the lease; distinct from 3 so a caller can tell it from "already answered".
EXIT_UNAUTHORIZED = 7  # The caller's role may not run this privileged command, or an approval is missing.
EXIT_IDLE_WITH_WORK = 6  # #1498: `idle-check` found a live Lead idle with eligible queued work; 5 is a write refusal.
DEFAULT_PRIORITY = 2  # Flowstate defaults omitted/None priority to P2.
SELF_PULL_PRIORITIES = (1, 2)  # P1 and P2 are eligible for continuous self-pull; P3 and lower are not (#1498).
SECONDS_PER_MINUTE = 60  # Unit conversion for minute-based ages.
MINUTES_PER_HOUR = 60  # Unit conversion for hour-based expiry compared in minutes.
DELIVERED_GRACE_MINUTES = 10  # #1503: how long a Lead gets to close a delivered worker before `idle-check` reports it.
UNSETTLED_GRACE_MINUTES = 10  # #1508: how long a retiring Lead's thread gets to be settled before `idle-check` reports it.
UNSETTLED_WINDOW_HOURS = 48  # #1508: older unsettled retirements are debris, not a live miss.
ANSWER_GRACE_MINUTES = 10  # #1505: how long a Lead gets to act on a fresh answer before `idle-check` reports it.
ROTATION_GRACE_MINUTES = 5  # How long a prepared Lead rotation may stay unrestored before `idle-check` reports it.
OPERATIONAL_HOLD_HOURS = 24  # A hold with no --until ends in a day, so a forgotten one never stops work for good.
STANDING_ROTATION = "standing-rotation-2026-12-26"  # Owner, 2026-12-26: rotate an Orchestrator or EA without asking.
ROTATE_HOST_RUNS = 200  # Owner, 2026-12-26: an Orchestrator is due at this many runs, counted by the host.
EA_INBOX_ROWS = 20  # One inbox read stays short; the rest is counted under `more`.
CHALLENGE_FIELD_CHARS = 240  # One readable line per challenge field, the same width as a ledger note line.
MAX_REPORTED_ITEMS = 5  # Cap on queued item IDs a block message or idle-check lists per Lead.
STUCK_ASK_MINUTES = 30  # #1841: a Lead idle this long behind an unanswered ask or stated block is flagged stuck.
QUIET_MINUTES = 30  # #2753: how long a thread and its newest running label are both silent before the wake job reports it.
STUCK_ASK_WIDTH = 80  # #1841: clip the ask text in a stuck flag to one short headline.
STUCK_INPUT_MARKERS = (  # #1841: phrases that mean "blocked on an input from you" in a note or a thread's last message.
    "blocked on an input", "blocked on input", "waiting on input", "waiting for input", "awaiting input",
    "needs input", "need your input", "awaiting your", "waiting on your", "waiting for your")
ORCHESTRATOR_ROTATE_RUNS = 200  # #1841: an Orchestrator that dispatched this many runs should rotate (one ran 291 and compacted 3x).
ORCHESTRATOR_ROTATE_ITEMS = 1500  # #1841: ...or that filed this many items (the same one saw 2,020).

DEFAULT_ASK_AGE_HOURS = 4  # Ledger #760: surface missed asks within a working day.
ASK_TITLE_LIMIT = 80  # Owner's 2026-12-03 request for short headlines on the looks page.
LOOKS_CONFIG_KEYS = ("link_url", "looks_url")  # #1499: the user-config keys that hold the looks link base, in order.
MAX_TASTE_FIXES = 5 # #1490: a taste verdict ranks at most five fixes.
MAX_TASTE_ITERATIONS = 2  # #1490: a Lead iterates twice on taste, then parks with the verdict.
TASTE_REVIEWER = "taste-reviewer"  # #1496: the only subagent whose taste-record call earns a receipt.
TASTE_LEDGER = "~/.flowstate/taste-ledger.jsonl"  # #1496: permits the PreToolUse hook writes.
TASTE_PERMIT_SECONDS = 600  # #1496: a hook permit covers one taste-record run started within ten minutes.
HOURS_PER_DAY = 24 # Standard duration for age display.
QUESTION_LINE_WIDTH = 240  # Match the greeting's line budget for ledger notes.
PROMPT_QUESTION_LIMIT = 8  # Ledger #760: leave room in each turn for the user's prompt.

REVIEW_ROLLUP_DAYS = 7  # #758: rolling weekly verdict window.
REVIEW_ROLLUP_MIN_FAILS = 3  # #758: minimum reviewer FAILs in a repeating category.
REVIEW_ROLLUP_MIN_ITEMS = 2  # #758: failures must span distinct work items.
REVIEW_ROLLUP_MAX_EXAMPLES = 5  # #758: cap the example verdict notes in a proposal.
REVIEW_TRIAL_START = date(2026, 12, 3)  # #1176: inclusive UTC review close dates.
REVIEW_TRIAL_END = date(2026, 12, 17)
PATH_MARKS = ("/", "\\", ":", "~")  # A repo key is a name; any of these means a path was given.
COORDINATOR_RENEW_SECONDS = 300  # #1531: a Coordinator call restamps last-seen when it is older than this.
REMOTE_MAX_FILE_BYTES = 16 * 1024  # #1734: an assignment or receipt is one short JSON object.
REMOTE_MAX_REPORT_CHARS = 4000  # #1734: 15 report lines; keeps the escaped receipt under the file cap.
REMOTE_CORRELATION_BYTES = 16  # #1734: 128 random bits bind one assignment to one receipt.
DEFAULT_WORKER_ENVIRONMENT_CAP = 8  # Default parallel remote worker slots per linked host when cap is omitted.
MAX_HOST_CPU_PERCENT = 90  # 2026-12-24: a host at 92-100% CPU still reported pressure "none", so CPU needs its own limit.
SLOT_HOLD_HOURS = 4  # 99% of 3,097 finished attempts through 2026-12-24 took under 2.7 hours; an older open one is dead.
LEDGER_FREE_COMMANDS = (  # Commands that never write ledger.json and skip post-command lease renewal.
    "store-path", "routing-status", "route", "owner-vision", "routing-set", "worker-hosts", "select-worker-host",
    "daily-retro",
)
INDEX_MIN_LEDGER_BYTES = 65_536  # Below 64 KB ledger.json parses in <0.2 ms; skip extra sidecar file in tiny stores.
DEFAULT_LEDGER_ARCHIVE_DAYS = 14  # Retain two weeks of closed attempts/settled tombstones in hot ledger.json.
