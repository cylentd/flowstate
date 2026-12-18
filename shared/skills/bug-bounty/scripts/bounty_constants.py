"""Named values for the Bug Bounty skill. Every threshold lives here with where it came from."""

# Priority: P0 blocks the main task or loses data; P1 is obvious on a first visit or the main route; P2 is noticeable with a
# workaround; P3 is polish. Order matters: index 0 is the most severe.
PRIORITIES = ('P0', 'P1', 'P2', 'P3')
PRIORITY_MEANING = {
    'P0': 'blocks the main task or loses data',
    'P1': 'obvious on a first visit or the main route',
    'P2': 'noticeable, with a workaround',
    'P3': 'polish',
}

# A finding read off a picture alone is unconfirmed and capped at P2 until a fresh replay or a human confirms it.
METHOD_DETERMINISTIC = 'deterministic'
METHOD_VISION = 'vision'
CONFIRMED = 'confirmed'
UNCONFIRMED = 'unconfirmed'
VISION_PRIORITY_CAP = 'P2'
# A vision-only finding is filed only after independent confirmation: a valid fresh-context replay, or a passing
# deterministic check named in the finding's `confirmation`. Its opinion alone never files an issue.
CONFIRMATION_FIELD = 'confirmation'
CONFIRM_CHECK = 'deterministic-check'
VISION_NEEDS_CONFIRMATION = 'vision only: file after a fresh replay or a passing deterministic check confirms it'
# What the finding says, so the reader can judge it: the rule it breaks and what the user loses.
STANDARD_FIELD = 'standard'
EFFECT_FIELD = 'effect'

# Evidence pack: the fields every finding carries. A clip is added when the bug needs input or motion.
EVIDENCE_FIELDS = ('capture', 'measured', 'steps', 'seed', 'viewport', 'controls')
CLIP_FIELD = 'clip'
NEEDS_INPUT_FIELD = 'needs_input'

# Fingerprint = project + state + rule + control ids. Viewport is left out so one defect seen at
# five sizes is one issue.
FINGERPRINT_LEN = 12
FINGERPRINT_SEP = '|'

# Tracking: GitHub issues labelled bug-bounty, plus a priority label and the source.
LABEL_BASE = 'bug-bounty'
SOURCE_LABEL_PREFIX = 'source:'
FIX_TRAILER = 'Fixes #{n}'

# Triage replays each repro in a fresh context this many times. All must reproduce; a mix is unstable.
REPLAY_RUNS = 2
REPRODUCED = 'reproduced'
NOT_REPRODUCED = 'not_reproduced'
UNSTABLE = 'unstable'
UNREPLAYED = 'unreplayed'

# Triage actions.
FILE = 'file'
DUPLICATE = 'duplicate'
DROPPED = 'dropped'
SUPPRESSED = 'suppressed'
REJECTED = 'rejected'

# Suppressions carry a reason, an expiry and a reviewer who is not the owner. The expiry is at most this far out
# (one quarter; a longer suppression is a decision to revisit, not a setting).
SUPPRESSION_MAX_DAYS = 90
SUPPRESSION_FIELDS = ('fingerprint', 'reason', 'owner', 'expires', 'reviewed_by')

# Replay outcomes are booleans and nothing else: 1, "true" or None in a runs list is a malformed receipt.
INVALID = 'invalid'
# Every replay run records where it ran. Triage checks the claim: distinct contexts, measured-empty storage, and none of
# them the finder's own context.
FINDER_CONTEXT_FIELD = 'context_id'

# Only a confirmed deterministic finding at one of these priorities fails a gate. P2 and P3 are filed, never blocking.
BLOCKING_PRIORITIES = ('P0', 'P1')
# Priority an advisory finding (vision, human note) may carry into a merged entry: it can never lift a deterministic one.
ADVISORY_METHODS = (METHOD_VISION, 'human')

# Evidence types (typed validation).
EVIDENCE_TEXT_FIELDS = ('project', 'state', 'rule', 'source', 'title', 'finder')  # always present, never blank
EVIDENCE_LIST_FIELDS = ('controls', 'steps')  # non-empty lists of non-blank strings
EVIDENCE_PATH_FIELDS = ('capture', CLIP_FIELD)  # files a reader opens
METHODS = (METHOD_DETERMINISTIC, METHOD_VISION, 'human')

# Existing-issue handling.
ISSUE_OPEN = 'open'
ISSUE_CLOSED = 'closed'
CONFIRM = 'confirm'
REOPEN = 'reopen'
LEAD = 'lead'
LEAD_DECISION_FIELDS = ('priority', 'decided_by', 'reason')
UNCONFIRMED_LABEL = 'unconfirmed'
ISSUE_ACTIONS = (FILE, CONFIRM, REOPEN, DUPLICATE)  # decisions that carry an issue body

# Persisted ledger: cumulative per-finder counts and every rejection (file written beside the issue store).
LEDGER_VERSION = 1
FINDER_COUNTERS = ('submitted', 'filed', 'duplicate', 'confirmed', 'reopened', 'suppressed', 'dropped', 'rejected', 'invalid',
                   'replayed', 'not_reproduced')

USAGE_EXIT = 2  # the exit code argparse uses for a bad command line

# Impact selection. A changed file no screen reaches runs a bounded critical set, never the full suite.
# 12 = the largest critical set a project's own screen sweep ran in one pass.
CRITICAL_RUNS_MAX = 12
IGNORABLE_PREFIXES = ('docs/', 'tests/', 'test/', '.github/')
IGNORABLE_SUFFIXES = ('.md', '.txt')

# Cost budgets per run. A run that reaches a limit stops and reports incomplete coverage.
BUDGET_COUNTERS = {'max_runs': 'runs', 'max_seconds': 'seconds', 'max_findings': 'findings', 'max_model_cost': 'model_cost'}
BUDGET_KEYS = tuple(BUDGET_COUNTERS)

# Retro: why the bug escaped. One reason from this list.
ESCAPE_REASONS = (
    'no-check-existed',
    'check-wrong-oracle',
    'check-not-selected',
    'check-suppressed',
    'check-flaky-ignored',
    'state-not-in-matrix',
    'found-late',
)
# The prevention check fails on the broken revision and passes on the fix.
CHECK_FAILS = 'fail'
CHECK_PASSES = 'pass'
RETRO_FIELDS = ('issue', 'fingerprint', 'escape_reason', 'why', 'prevention', 'link')
PREVENTION_FIELDS = ('check', 'broken_rev', 'fixed_rev', 'broken_result', 'fixed_result')
RECEIPT_SUFFIX = '.json'
SHORT_REV_LEN = 12  # the revision prefix that names a revision's replay folder, as git's abbreviated sha
LOCALHOST = '127.0.0.1'  # the address a history run binds and serves on

# Board automation contract (cross-repo GitHub Projects). Fields mirror the labels so the board can be rebuilt from issues.
BOARD_FIELDS = ('Priority', 'Source', 'Confidence', 'Fingerprint', 'Status')
BOARD_STATUSES = ('Triaged', 'Fixing', 'Retro due', 'Closed')
BOARD_SCOPE = 'project'  # the gh token scope `gh project` commands need
BOARD_OPTIONS = {'Priority': PRIORITIES, 'Confidence': (CONFIRMED, UNCONFIRMED), 'Status': BOARD_STATUSES}  # other fields are text
BOARD_EVENTS = ('labeled', 'closed')  # an issue gets a card when labelled bug-bounty; the card closes with the issue
BOARD_INITIAL_STATUS = BOARD_STATUSES[0]
FIXES_PATTERN = r'(?i)\bfixes\s+#{n}\b'  # a commit that fixes the issue says "Fixes #N"
