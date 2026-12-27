"""AC5 CLI integration. Check both volumes before any output or launch."""
import json
from pathlib import Path
import re
import sys
from unittest.mock import patch

import pytest

from agent_storage_fixture import GIB, MARKER_CHILD, NORMAL, storage  # noqa: F401


FLOOR = 50 * GIB
WARNING = 100 * GIB
COMMANDS = ("status", "start", "asset", "run")
READINGS = [(FLOOR, True), (WARNING - 1, True), (WARNING, False)]
WARN_WORD = r"\bwarn(?:ing|ings)?\b"
LOW_SPACE = r"\b(?:low|limited|insufficient|below|under)\b"
SPACE_CONTEXT = r"\b(?:space|free|disk|volume|storage)\b|(?:\b|\d)gib\b"
STREAM_CHILD = """
import sys
print("child stdout")
print("child stderr", file=sys.stderr)
sys.exit(37)
"""


def is_warning(line):
    if re.search(r"\b(?:no|not|without)\s+(?:a\s+)?(?:warn\w*|low)\b", line, re.I):
        return False
    return bool(re.search(SPACE_CONTEXT, line, re.I) and
                re.search(f"{WARN_WORD}|{LOW_SPACE}", line, re.I))


def assert_clean_status(output):
    assert not re.search(WARN_WORD, output, re.I)
    assert not any(map(is_warning, output.splitlines())), output


@pytest.fixture()
def operations(storage):
    source = storage.base / "input.bin"
    source.write_bytes(b"sample")
    return {"status": (), "start": ("job",), "asset": (source,),
            "run": ("job", "--", sys.executable, "-B", "-c", MARKER_CHILD)}


def test_AC5_status_distinguishes_home_and_scratch(storage):
    storage.free = {storage.home: 123 * GIB, storage.root: 144 * GIB}
    output = storage.success("status").lower()
    assert_clean_status(output)
    assert re.search(r"home\D*123\b", output)
    assert re.search(r"scratch\D*144\b", output)
    assert "gib" in output


def threshold_output(storage, operations, command, volume, free, warn):
    storage.free[getattr(storage, volume)] = free
    result = storage.cli(command, *operations[command])
    assert result.returncode == 0, result.stderr
    assert any(map(is_warning, result.stderr.splitlines())) == warn, result.stderr
    assert not re.search(WARN_WORD, result.stderr, re.I) or warn, result.stderr
    return result.stdout


@pytest.mark.parametrize("volume", ["home", "root"])
@pytest.mark.parametrize("free,warn", READINGS)
def test_AC5_status_thresholds(storage, operations, volume, free, warn):
    output = threshold_output(storage, operations, 'status', volume, free, warn).strip()
    # One byte below 100 GiB can display as 99.x or round to 100.
    assert_clean_status(output)
    values = {FLOOR: "50", WARNING - 1: "(99|100)", WARNING: "100", NORMAL: "150"}
    assert re.search(rf"home\D*{values[storage.free[storage.home]]}\b", output.lower())
    assert re.search(rf"scratch\D*{values[storage.free[storage.root]]}\b", output.lower())
    assert "gib" in output.lower()


@pytest.mark.parametrize("volume", ["home", "root"])
@pytest.mark.parametrize("free,warn", READINGS)
def test_AC5_start_thresholds(storage, operations, volume, free, warn):
    output = threshold_output(storage, operations, 'start', volume, free, warn).strip()
    directory = Path(output)
    assert directory.is_absolute() and directory.is_dir()
    assert storage.root in directory.resolve().parents


@pytest.mark.parametrize("volume", ["home", "root"])
@pytest.mark.parametrize("free,warn", READINGS)
def test_AC5_asset_thresholds(storage, operations, volume, free, warn):
    output = threshold_output(storage, operations, 'asset', volume, free, warn).strip()
    cached = Path(output)
    assert cached.parent == storage.root / "cache"
    assert cached.is_file()
    assert cached.read_bytes() == b"sample"


@pytest.mark.parametrize("volume", ["home", "root"])
@pytest.mark.parametrize("free,warn", READINGS)
def test_AC5_run_thresholds(storage, operations, volume, free, warn):
    output = threshold_output(storage, operations, 'run', volume, free, warn)
    assert output == ""
    assert (storage.base / "ran").read_bytes() == b"child ran"


@pytest.mark.parametrize("volume", ["home", "root"])
def test_AC5_warning_stays_on_stderr_alongside_exact_child_streams(storage, volume):
    storage.free[getattr(storage, volume)] = FLOOR
    result = storage.piped_run(STREAM_CHILD)
    assert result.returncode == 37, result.stderr
    assert result.stdout == "child stdout\n"
    assert result.stderr.count("child stderr") == 1 and "child stdout" not in result.stderr
    lines = result.stderr.splitlines(keepends=True)
    assert any(map(is_warning, lines)), result.stderr
    assert [line for line in lines if not is_warning(line)] == ["child stderr\n"]


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("volume", ["home", "root"])
@pytest.mark.parametrize("free", [FLOOR - 1, None])
def test_AC5_critical_or_unreadable_blocks_writes_and_launch(storage, operations, command, volume, free):
    storage.free[getattr(storage, volume)] = free
    before = storage.snapshot()
    with patch("subprocess.Popen") as launch:
        storage.rejected(r"\b(?:space|volume|disk|gib|free)\b", command, *operations[command])
    launch.assert_not_called()
    assert storage.snapshot() == before


@pytest.mark.parametrize("free", [0, None])
def test_AC5_read_only_operations_still_work(storage, free):
    storage.report.write_text('{"summary":"empty","rows":[]}', encoding="utf-8")
    storage.free = dict.fromkeys(storage.free, free)
    assert storage.success("sample", 2).split() == ["0", "1"]
    report = storage.success("review")
    assert json.loads(report) == {"outcomes": {}, "manual_review": [], "protected": []}


@pytest.mark.parametrize("command", ["start", "run", "asset"])
@pytest.mark.parametrize("config", [None, "{}", '{"agent_storage":{}}'])
def test_AC5_unconfigured_scratch_blocks_heavy_commands(storage, operations, command, config):
    if config is None:
        storage.config.unlink()
    else:
        storage.config.write_text(config, encoding="utf-8")
    before = storage.snapshot()
    with patch("subprocess.Popen") as launch:
        storage.rejected("config|scratch", command, *operations[command])
    launch.assert_not_called()
    assert storage.snapshot() == before
