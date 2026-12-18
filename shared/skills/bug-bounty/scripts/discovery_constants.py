"""Named values for blind discovery, replay and historical replay. Every threshold lives here with where it came from."""
from bounty_constants import PRIORITIES

# Journeys: ordinary user routes, run in a fresh context, with detectors that know no control by name.
JOURNEY_MAP_VERSION = 1
JOURNEY_SCOPE_NIGHTLY = 'nightly'
JOURNEY_SCOPE_CHANGED = 'changed'
PROVISIONAL = 'provisional'
PROVISIONAL_JOURNEY_ID = 'first-visit'
SIGHTING_FIELDS = ('viewport', 'finder', 'state', 'steps', 'measured', 'capture', 'clip')  # one device's view of a defect
NOT_RUN_BUDGET = 'budget reached'
NOT_RUN_UNSELECTED = 'not selected by the diff'
DEFAULT_VIEWPORTS = (  # the provisional journey runs on these; a phone and a desktop QA viewport
    {'id': 'phone', 'width': 390, 'height': 844, 'touch': True},
    {'id': 'desktop', 'width': 1500, 'height': 920, 'touch': False},
)
TITLES = {'partial-cover': '{1} covers {0}', 'input-intercepted': '{1} takes the touches meant for {0}'}  # {0} is the control hit, {1} what hit it
ERROR_MAX = 200  # characters of an error message kept in a receipt
STATE_FIRST_VISIT = 'first-visit'  # the state right after the page loads, the same name on every journey and viewport
STATE_AT_PREFIX = 'at-'  # a state reached by walking to a named place
SOURCE_BLIND = 'blind-journey'
SEED_EMPTY = 'empty-storage'
WALK_SAVE = '_walk'  # where a walk_to step leaves its result for the next step or check
STEP_SETTLE_MS = 400  # let the page paint after a step, before detectors look

# The walker: a thumb on a move pad steers toward a waypoint.
WALK_PROBE_PX = 40  # a thumb drag this long when the walker measures how the screen maps to the world
WALK_STEP_MS = 600  # one steering step
WALK_MIN_STEP_MS = 60  # the shortest hold when the walker trims a step near the waypoint
WALK_ARRIVE_UNITS = 6  # arrived when the lead is this close to the waypoint, in world units
WALK_MAX_STEPS = 220  # steering steps before the walker gives up on a waypoint
WALK_STALL_UNITS = 0.05  # a step that moves the lead less than this is a stalled step
WALK_SINGULAR = 1e-9  # a determinant this small is no inverse
WALK_STALL_LIMIT = 12  # consecutive stalled steps before the walker stops (an obstacle, not a bug in the skill)

# Detectors.
DETECTOR_MIN_OVERLAP_PX = 4  # a covered strip thinner than this is not a cover
DETECTOR_FILE = 'detectors.js'
DETECTOR_MAX_SAMPLES = 400  # hit-test points per control: a 60x40 button is sampled about every 2 px
DETECTOR_SCRIM_SHARE = 0.9  # an overlay this share of the viewport or more is a scrim, not a card
DETECTOR_NAME_MAX = 24  # a control is named by its id, aria-label or short text; longer text is not a name
RULE_PARTIAL_COVER = 'partial-cover'
RULE_INPUT_INTERCEPTED = 'input-intercepted'
MOVE_ZONE_NAME = 'move zone'  # the name of a move pad that is drawn nowhere and declared only by where a thumb starts it
MOVE_SPREAD_PX = 24  # a thumb covers about this much around its start point (half of a 48 px touch target)
# A detector's default priority; a journey flagged main_route raises a cover to P1 (obvious on the main route).
DETECTOR_PRIORITY = {RULE_PARTIAL_COVER: PRIORITIES[2], RULE_INPUT_INTERCEPTED: PRIORITIES[1]}
MAIN_ROUTE_PRIORITY = PRIORITIES[1]

# Replay runner.
DEFAULT_TIMEOUT_MS = 30000
BOX_COLOR = '#e5252a'
BOX_WIDTH_PX = 3
DRAG_STEPS = 6
DRAG_SETTLE_MS = 400  # let the page run frames after the last touchMove
POLL_MS = 100  # wait-step poll interval
BOX_OVERLAY_ID = 'bounty-boxes'
TRACE_ENV = 'BOUNTY_TRACE'
DURATION_DIGITS = 3  # per-run runtime, in seconds, to the millisecond
PREVENTION_FILE = 'prevention.json'  # history's receipt, written beside the per-revision captures
PHONE_MAX_WIDTH = 700  # a viewport this narrow or less is a touch phone
CLIP_SUFFIX = '.webm'
CAPTURE_SUFFIX = '.png'

# Historical replay servers.
SERVER_WAIT_S = 60
SERVER_POLL_S = 0.2
PROBE_TIMEOUT_S = 2
SERVER_SETTLE_S = 0.5  # after the first answer, a server that was never ours or has died shows by now
STOP_WAIT_S = 5
