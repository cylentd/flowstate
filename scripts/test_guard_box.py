"""guard-watch.ps1: the queue survives until the click, newer findings outlive an old box, one box at a time."""
import os
import subprocess
import uuid

from powershell_fixture import POWERSHELL

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "guard-watch.ps1")
LOCK = "agent-guard-box-test"
LINES_OVER_LIMIT = 3


def powershell(home, code):
    env = {**os.environ, "USERPROFILE": str(home)}
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", f". '{SCRIPT}'; {code}"],
                          capture_output=True, encoding="utf-8", env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def queue(home, text):
    (home / ".agent-guard").mkdir(exist_ok=True)
    (home / ".agent-guard" / "unseen.txt").write_text(text, encoding="utf-8")
    return home / ".agent-guard" / "unseen.txt"


def test_the_queue_is_still_on_disk_while_the_box_is_open(tmp_path):
    path = queue(tmp_path, "tasks: \\SysMon\n")
    said = powershell(tmp_path, "Show-Queue { Write-Output (Test-Path $unseen) }")
    assert said == "True"
    assert not path.exists()


def test_a_box_that_dies_leaves_the_queue_for_the_next_run(tmp_path):
    path = queue(tmp_path, "tasks: \\SysMon\n")
    said = powershell(tmp_path, "try { Show-Queue { throw 'killed' } } catch { 'box died' }; 'done'")
    assert said.split() == ["box", "died", "done"]
    assert path.read_text() == "tasks: \\SysMon\n"


def test_findings_queued_while_the_box_was_open_are_kept(tmp_path):
    path = queue(tmp_path, "tasks: \\SysMon\n")
    powershell(tmp_path, "Show-Queue { Add-Content -Encoding Ascii $unseen 'startup: a.cmd' }")
    assert path.read_text().strip() == "startup: a.cmd"


def test_no_queue_shows_no_box(tmp_path):
    said = powershell(tmp_path, "Show-Queue { Write-Output 'box' }")
    assert said == ""


def test_a_name_outside_ascii_reaches_the_box(tmp_path):
    queue(tmp_path, "startup: 日本.cmd\n")
    said = powershell(tmp_path, "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Show-Queue { param($t) $t }")
    assert "startup: 日本.cmd" in said


def test_a_long_queue_says_how_many_it_left_out(tmp_path):
    limit = int(powershell(tmp_path, "$MAX_LINES"))
    lines = [f"startup: {number}.cmd" for number in range(limit + LINES_OVER_LIMIT)]
    said = powershell(tmp_path, f"Format-Findings '{chr(10).join(lines)}'")
    assert f"...and {LINES_OVER_LIMIT} more" in said
    assert lines[limit] not in said


def test_a_second_process_cannot_open_a_second_box(tmp_path):
    env = {**os.environ, "USERPROFILE": str(tmp_path)}
    name = f"{LOCK}-{uuid.uuid4().hex}"
    holder = subprocess.Popen(
        [POWERSHELL, "-NoProfile", "-Command", f". '{SCRIPT}'; Enter-BoxLock {name}; [Console]::In.ReadLine()"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert holder.stdout.readline().strip() == "True"
        assert powershell(tmp_path, f"Enter-BoxLock {name}") == "False"
    finally:
        try:
            holder.communicate("\n", timeout=10)
        except subprocess.TimeoutExpired:
            holder.kill()
            holder.communicate()


def test_the_lock_is_free_after_the_holder_exits(tmp_path):
    name = f"{LOCK}-{uuid.uuid4().hex}"
    assert powershell(tmp_path, f"Enter-BoxLock {name}") == "True"
    assert powershell(tmp_path, f"Enter-BoxLock {name}") == "True"
