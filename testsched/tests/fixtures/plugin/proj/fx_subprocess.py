import subprocess
import sys


def test_runs_a_child():
    assert subprocess.run([sys.executable, "-c", "pass"]).returncode == 0
