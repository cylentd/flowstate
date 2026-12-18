"""#1531: a failing command on a corrupt ledger prints one stderr line even when T3CODE_THREAD_ID is set."""
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("conductor-ledger.py")


def test_corrupt_ledger_prints_one_error_line_when_a_t3_thread_is_set(tmp_path):
    (tmp_path / "ledger.json").write_text("{not json", encoding="utf-8")
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path), T3CODE_THREAD_ID="coord-thread")

    result = subprocess.run([sys.executable, str(SCRIPT), "list"], capture_output=True, text=True,
                            encoding="utf-8", env=env)

    assert result.returncode == 1
    assert len(result.stderr.strip().splitlines()) == 1
