"""A pytest plugin: `--shuffle SEED` runs the collected tests in a seeded random order.

    PYTHONPATH=<this dir> python -m pytest -p pytest_shuffle --shuffle 42

The same seed gives the same order, on every xdist worker too (xdist needs every worker to
collect identically, and a fixed seed over a deterministic collection does). Modules are
shuffled, then the tests inside each module, so a module's fixtures are still set up once.
Without the flag the plugin does nothing. flake.py passes a distinct seed per run and reports
it, so a failure reproduces with the line above.
"""
import random


def shuffle_ids(ids, seed):
    """`ids` (pytest node ids) in a random order that depends only on `seed` and the ids."""
    rng = random.Random(seed)
    modules = {}
    for nodeid in ids:
        modules.setdefault(nodeid.split("::", 1)[0], []).append(nodeid)
    order = list(modules)
    rng.shuffle(order)
    out = []
    for module in order:
        tests = modules[module]
        rng.shuffle(tests)
        out.extend(tests)
    return out


def pytest_addoption(parser):
    parser.getgroup("shuffle").addoption(
        "--shuffle", type=int, default=None, metavar="SEED",
        help="run modules, then the tests in each, in an order seeded by SEED")


def pytest_report_header(config):
    seed = config.getoption("shuffle")
    return None if seed is None else f"shuffle seed: {seed}"


def pytest_collection_modifyitems(config, items):
    seed = config.getoption("shuffle")
    if seed is None:
        return
    by_id = {item.nodeid: item for item in items}
    items[:] = [by_id[nodeid] for nodeid in shuffle_ids([item.nodeid for item in items], seed)]
