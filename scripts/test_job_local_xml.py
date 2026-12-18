"""Get-JobLocalXml: a task's exported XML loses its UTC offset, the one route Task Scheduler keeps as local time."""
import os
import subprocess

from powershell_fixture import POWERSHELL

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "job-log.ps1")


def local_xml(xml):
    code = f". '{SCRIPT}'; Get-JobLocalXml '{xml}'"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_a_start_boundary_loses_its_offset_so_the_job_keeps_local_time_at_a_clock_change():
    said = local_xml("<StartBoundary>2026-10-31T09:35:00-07:00</StartBoundary>")
    assert said == "<StartBoundary>2026-10-31T09:35:00</StartBoundary>"


def test_a_local_start_boundary_is_unchanged():
    said = local_xml("<StartBoundary>2026-10-31T09:35:00</StartBoundary>")
    assert said == "<StartBoundary>2026-10-31T09:35:00</StartBoundary>"


def test_other_elements_keep_their_offset():
    said = local_xml("<EndBoundary>2027-01-01T00:00:00-08:00</EndBoundary>")
    assert said == "<EndBoundary>2027-01-01T00:00:00-08:00</EndBoundary>"
