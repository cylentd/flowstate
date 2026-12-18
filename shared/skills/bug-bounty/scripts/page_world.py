"""A page seen as a walker's world: a thumb on the move zone in, the lead's position out (see walk.py)."""
import discovery_constants as D
from walk import walk

# Where the thumb goes down: the centre of a drawn zone, or `walk_from` / `at` (viewport fractions) for a pad
# drawn nowhere. `walk_from` lets the walker start above a prompt that covers `at`, as a user's thumb would.
CENTER_JS = """(move) => {
  const start = move.walk_from || move.at;
  if (start) return [start[0] * innerWidth, start[1] * innerHeight];
  const zone = document.querySelector(move.selector);
  if (!zone) throw new Error(`no move zone on the page: ${move.selector}`);
  const r = zone.getBoundingClientRect();
  return [r.left + r.width / 2, r.top + r.height / 2];
}"""


def touch_point(cdp, kind, x, y):
    points = [] if kind == 'touchEnd' else [{'x': x, 'y': y}]
    cdp.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': points})


class PageWorld:
    """`drag` is a real touch from the zone centre, so the page's own hit-testing decides who receives it."""

    def __init__(self, page, move):
        self.page, self.move = page, move
        self.cdp = page.context.new_cdp_session(page)

    def position(self):
        x, z = self.page.evaluate(self.move['probe'])
        return (x, z)

    def drag(self, vx, vy, ms):
        x, y = self.page.evaluate(CENTER_JS, self.move)
        touch_point(self.cdp, 'touchStart', x, y)
        try:
            for index in range(1, D.DRAG_STEPS + 1):
                share = index / D.DRAG_STEPS
                touch_point(self.cdp, 'touchMove', x + vx * share, y + vy * share)
            self.page.wait_for_timeout(ms)
        finally:
            touch_point(self.cdp, 'touchEnd', 0, 0)


def walk_page(page, step):
    """The `walk_to` step: walk the lead to step['target'] (x, z) with the move zone in step['move']."""
    return walk(PageWorld(page, step['move']), tuple(step['target']), step.get('arrive', D.WALK_ARRIVE_UNITS))
