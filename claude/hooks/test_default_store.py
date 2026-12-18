"""Hook tests never reach the real ledger: conftest clears the store variables and moves HOME."""
import os
from pathlib import Path

import conductor_id

REAL_HOME = Path(os.path.expanduser("~"))  # read at import, before the autouse fixture runs


def test_nothing_set_means_the_store_is_agent_conductor_in_a_temp_home():
    store = conductor_id.store_dir()

    assert store == Path(os.path.expanduser("~")) / ".agent-conductor"
    assert Path(os.path.expanduser("~")) != REAL_HOME


def test_the_store_overrides_are_cleared():
    assert not {"FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"} & set(os.environ)
