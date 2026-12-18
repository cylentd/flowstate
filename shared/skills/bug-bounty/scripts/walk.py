"""Walk a user to a waypoint with a thumb on a pad, the way a person is used: no teleport, no camera knowledge.

The walker learns how a pad throw turns into world movement (a 2x2 matrix, so a rotated or mirrored camera is
fine), throws the pad toward the waypoint, watches where the user actually went, and corrects the matrix from
that. A `world` has `position() -> (x, z)` and `drag(vx, vy, ms)`; the page adapter lives in discover.py.
"""
import math

import discovery_constants as D


def norm(vector):
    return math.hypot(vector[0], vector[1])


def multiply(matrix, vector):
    return (matrix[0][0] * vector[0] + matrix[0][1] * vector[1], matrix[1][0] * vector[0] + matrix[1][1] * vector[1])


def solve(matrix, target):
    """The vector v with matrix @ v = target, or None when the matrix cannot be inverted."""
    det = matrix[0][0] * matrix[1][1] - matrix[0][1] * matrix[1][0]
    if abs(det) < D.WALK_SINGULAR:
        return None
    return ((matrix[1][1] * target[0] - matrix[0][1] * target[1]) / det, (-matrix[1][0] * target[0] + matrix[0][0] * target[1]) / det)


def steer(matrix, delta):
    """The full-throw pad vector (screen px) whose movement points along `delta` (world units)."""
    wanted = solve(matrix, delta) or delta
    length = norm(wanted)
    if length == 0:
        return (0.0, 0.0)
    return (wanted[0] * D.WALK_PROBE_PX / length, wanted[1] * D.WALK_PROBE_PX / length)


def update(matrix, vector, observed):
    """Rank-one correction so the matrix reproduces what the last throw really did."""
    predicted = multiply(matrix, vector)
    scale = vector[0] ** 2 + vector[1] ** 2
    error = (observed[0] - predicted[0], observed[1] - predicted[1])
    return tuple(tuple(matrix[row][col] + error[row] * vector[col] / scale for col in range(2)) for row in range(2))


def hold_ms(matrix, vector, distance):
    """How long to hold the throw: a full step, or a shorter one when a full step would overshoot the waypoint."""
    reach = norm(multiply(matrix, vector))
    if reach <= distance:
        return D.WALK_STEP_MS
    return max(D.WALK_MIN_STEP_MS, round(D.WALK_STEP_MS * distance / reach))


def difference(after, before):
    return (after[0] - before[0], after[1] - before[1])


def calibrate(world):
    """Two probe throws, right then down, measured. Returns (matrix, position), or (None, position) if nothing moved."""
    start = world.position()
    world.drag(D.WALK_PROBE_PX, 0, D.WALK_STEP_MS)
    middle = world.position()
    world.drag(0, D.WALK_PROBE_PX, D.WALK_STEP_MS)
    end = world.position()
    right, down = difference(middle, start), difference(end, middle)
    if norm(right) < D.WALK_STALL_UNITS and norm(down) < D.WALK_STALL_UNITS:
        return None, end
    return ((right[0] / D.WALK_PROBE_PX, down[0] / D.WALK_PROBE_PX), (right[1] / D.WALK_PROBE_PX, down[1] / D.WALK_PROBE_PX)), end


def result(status, steps, position, target):
    return {'status': status, 'steps': steps, 'position': list(position), 'distance': norm(difference(target, position))}


def walk(world, target, arrive=D.WALK_ARRIVE_UNITS):
    """Walk to `target` (x, z), `arrive` world units close.
    Status: arrived, no_response (the pad moved nothing), stalled (blocked), steps (ran out)."""
    position = world.position()
    if norm(difference(target, position)) <= arrive:
        return result('arrived', 0, position, target)
    matrix, position = calibrate(world)
    if matrix is None:
        return result('no_response', 0, position, target)
    stalls = 0
    for step in range(1, D.WALK_MAX_STEPS + 1):
        delta = difference(target, position)
        if norm(delta) <= arrive:
            return result('arrived', step - 1, position, target)
        vector = steer(matrix, delta)
        held = hold_ms(matrix, vector, norm(delta))
        world.drag(vector[0], vector[1], held)
        after = world.position()
        moved = difference(after, position)
        stalls = stalls + 1 if norm(moved) < D.WALK_STALL_UNITS else 0
        if stalls >= D.WALK_STALL_LIMIT:
            return result('stalled', step, after, target)
        full = (moved[0] * D.WALK_STEP_MS / held, moved[1] * D.WALK_STEP_MS / held)  # what a full-length hold would have moved
        matrix = update(matrix, vector, full) if stalls == 0 else matrix
        position = after
    return result('steps', D.WALK_MAX_STEPS, position, target)
