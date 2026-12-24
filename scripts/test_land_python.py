"""land.py restarts itself under the Python version CI uses."""
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import land

ROOT = Path(__file__).resolve().parents[1]
OLDER = (3, 12)
NOT_INSTALLED = ["no-such-python-launcher"]
WITHOUT_PACKAGES = [sys.executable, "-IS"]
RESTART = """\
import sys
sys.path.insert(0, sys.argv[1])
import land
sys.exit(land.switch_python(["--no-such-option"], version=(3, 12), find=lambda: sys.executable))
"""


def test_land_python_matches_the_version_ci_installs():
    workflow = yaml.safe_load((ROOT / ".github/workflows/platform.yml").read_text(encoding="utf-8"))
    version, = [step["with"]["python-version"] for step in workflow["jobs"]["pr"]["steps"]
                if step.get("uses", "").startswith("actions/setup-python@")]
    assert ".".join(map(str, land.CI_PYTHON)) == version


@pytest.mark.parametrize("version", [(3, 13), (3, 14)])
def test_current_python_is_kept_when_new_enough(version):
    assert land.switch_python([], version=version, find=lambda: pytest.fail("searched for another Python")) is None


def test_older_python_restarts_land_with_its_arguments_and_exit_code():
    result = subprocess.run([sys.executable, "-c", RESTART, str(ROOT / "scripts")],
                            capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode == 2, result.stderr  # argparse's usage error, raised by the restarted land.py
    assert "unrecognized arguments: --no-such-option" in result.stderr


def test_missing_ci_python_warns_and_carries_on(capsys):
    assert land.switch_python([], version=OLDER, find=lambda: None) is None
    assert "Python 3.13 with pytest and pytest-xdist was not found" in capsys.readouterr().err


def test_search_skips_a_launcher_that_is_not_installed():
    found = land.find_ci_python([NOT_INSTALLED, [sys.executable]])
    assert Path(found).samefile(sys.executable)


def test_search_skips_a_launcher_that_cannot_start(tmp_path):
    broken = tmp_path / "broken.exe"
    broken.touch(mode=0o755)
    found = land.find_ci_python([[str(broken)], [sys.executable]])
    assert Path(found).samefile(sys.executable)


@pytest.mark.parametrize("launcher", [NOT_INSTALLED, WITHOUT_PACKAGES])
def test_search_finds_nothing_when_no_launcher_can_run_the_tests(launcher):
    assert land.find_ci_python([launcher]) is None
