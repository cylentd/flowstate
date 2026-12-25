"""Fixtures a suite imports by name. They live outside a conftest.py so scripts/run_suites.py can
batch this directory: `repo` is module-scoped, so no suite sees another's copy. Not runtime."""
import pytest


@pytest.fixture(scope='module')
def repo(tmp_path_factory):
    """One git repo per test module (building it is the slow part); tests only read it."""
    from closure_kit import build_repo
    return build_repo(tmp_path_factory.mktemp('repo'))


@pytest.fixture
def case(tmp_path, repo):
    from closure_kit import Case
    return Case(tmp_path, repo)


@pytest.fixture
def make_finding():
    """A complete deterministic finding; a test overrides only the field it is about."""
    def build(**over):
        base = {
            'project': 'myapp', 'state': 'first-visit', 'rule': 'overlap', 'controls': ['welcome-card', 'build-button'],
            'priority': 'P1', 'source': 'layout-finder', 'finder': 'crew-a', 'method': 'deterministic',
            'title': 'welcome card covers Build', 'viewport': {'width': 390, 'height': 844}, 'seed': 'empty-storage',
            'steps': ['open / at 390x844 touch'], 'measured': {'sharedPx': '50x30'}, 'capture': 'boxed.png',
            'needs_input': False, 'clip': None,
            'standard': 'a prompt must not cover a control the user needs', 'effect': 'the user cannot reach Build',
        }
        return {**base, **over}
    return build
