"""The closed-loop walker: a thumb on a pad steers toward a waypoint with no knowledge of the camera."""
import math

import pytest

import discovery_constants as D
from walk import steer, update, walk

IDENTITY = ((1.0, 0.0), (0.0, 1.0))


class World:
    """A simulated user. A drag of v px for the step moves it by R(theta) F v * gain; the camera may keep turning."""

    def __init__(self, flip=1, theta=0.0, turn=0.0, gain=0.05, wall=None, deaf=False):
        self.x = self.z = 0.0
        self.flip, self.theta, self.turn, self.gain, self.wall, self.deaf = flip, theta, turn, gain, wall, deaf
        self.drags = 0

    def position(self):
        return (self.x, self.z)

    def drag(self, vx, vy, ms):
        self.drags += 1
        if not self.deaf:
            held = ms / D.WALK_STEP_MS  # a shorter hold moves the user proportionally less
            dx, dz = vx * self.gain * held, vy * self.flip * self.gain * held
            nx = self.x + dx * math.cos(self.theta) - dz * math.sin(self.theta)
            nz = self.z + dx * math.sin(self.theta) + dz * math.cos(self.theta)
            if self.wall is None or nx < self.wall:
                self.x, self.z = nx, nz
        self.theta += self.turn


def test_steer_throws_the_pad_the_full_distance_toward_the_target():
    vx, vy = steer(IDENTITY, (3.0, 4.0))
    assert (round(vx, 3), round(vy, 3)) == (D.WALK_PROBE_PX * 0.6, D.WALK_PROBE_PX * 0.8)


def test_steer_undoes_a_rotated_and_flipped_mapping():
    matrix = ((0.0, 1.0), (-1.0, 0.0))
    vx, vy = steer(matrix, (0.0, 5.0))
    assert (round(vx, 3), round(vy, 3)) == (-D.WALK_PROBE_PX, 0.0)


def test_update_makes_the_matrix_reproduce_the_last_observation():
    matrix = update(IDENTITY, (10.0, 0.0), (0.0, 7.0))
    assert (matrix[0][0] * 10.0 + matrix[0][1] * 0.0, matrix[1][0] * 10.0 + matrix[1][1] * 0.0) == (0.0, 7.0)


@pytest.mark.parametrize('world', [World(), World(flip=-1), World(theta=2.1), World(turn=0.04), World(flip=-1, theta=-1.0, turn=-0.03, gain=0.02), World(gain=0.6), World(gain=0.45), World(gain=0.7, theta=1.0)])
def test_the_walker_reaches_a_waypoint_whatever_the_camera_does(world):
    got = walk(world, (30.0, -20.0))
    assert got['status'] == 'arrived'
    assert got['distance'] <= D.WALK_ARRIVE_UNITS
    assert got['steps'] < D.WALK_MAX_STEPS


@pytest.mark.parametrize('world', [World(), World(theta=2.1), World(gain=0.7, theta=1.0)])
def test_a_place_can_ask_for_a_closer_arrival_than_the_default(world):
    got = walk(world, (30.0, -20.0), arrive=D.WALK_ARRIVE_UNITS / 4)
    assert (got['status'], got['distance'] <= D.WALK_ARRIVE_UNITS / 4) == ('arrived', True)


def test_a_wall_ends_the_walk_as_stalled_not_as_a_hang():
    got = walk(World(wall=5.0), (30.0, 0.0))
    assert (got['status'], got['steps'] <= D.WALK_STALL_LIMIT + 2 + D.WALK_STALL_LIMIT) == ('stalled', True)


def test_a_pad_that_moves_nothing_is_reported_as_no_response():
    world = World(deaf=True)
    got = walk(world, (30.0, 0.0))
    assert (got['status'], world.drags <= 2) == ('no_response', True)


def test_a_walker_already_at_the_waypoint_does_not_move():
    world = World()
    assert (walk(world, (0.0, 0.0))['status'], world.drags) == ('arrived', 0)
