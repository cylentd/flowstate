"""Get-JobTriggerDrift: an installed trigger that no longer matches jobs.ps1 is named, so install.ps1 re-registers it."""
import json
import os
import subprocess

from powershell_fixture import POWERSHELL

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "job-log.ps1")

MON_TO_SUN = 127
WEDNESDAY = 8
AT_330 = "2026-10-05T03:30:00-07:00"
LOCAL_330 = "2026-10-05T03:30:00"


def drift(job, trigger):
    """Run against plain objects shaped like jobs.ps1 and the installed trigger."""
    code = f"""
        . '{SCRIPT}'
        $j = '{json.dumps(job)}' | ConvertFrom-Json
        $job = @{{}}; $j.PSObject.Properties | ForEach-Object {{ $job[$_.Name] = $_.Value }}
        $task = [pscustomobject]@{{ Triggers = @('{json.dumps(trigger)}' | ConvertFrom-Json) }}
        $task.Triggers[0].StartBoundary = '{trigger["StartBoundary"]}'
        $out = Get-JobTriggerDrift $job $task
        if ($out) {{ $out }} else {{ 'none' }}
    """
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_a_nightly_trigger_on_a_wednesday_job_is_named_with_both_schedules():
    said = drift({"Day": "Wednesday", "At": "3:30AM"}, {"DaysOfWeek": MON_TO_SUN, "StartBoundary": LOCAL_330})
    assert said == "installed Sun Mon Tue Wed Thu Fri Sat 03:30, jobs.ps1 says Wed 03:30"


def test_a_trigger_that_matches_is_not_drift():
    said = drift({"Day": "Wednesday", "At": "3:30AM"}, {"DaysOfWeek": WEDNESDAY, "StartBoundary": LOCAL_330})
    assert said == "none"


def test_a_day_list_is_compared_as_a_set():
    said = drift({"Day": ["Thursday", "Monday"], "At": "9:15PM"},
                 {"DaysOfWeek": 18, "StartBoundary": "2026-10-04T21:15:00"})
    assert said == "none"


def test_a_moved_time_is_drift():
    said = drift({"Day": "Wednesday", "At": "4:00AM"}, {"DaysOfWeek": WEDNESDAY, "StartBoundary": LOCAL_330})
    assert said == "installed Wed 03:30, jobs.ps1 says Wed 04:00"


def test_a_job_with_no_day_has_no_weekly_trigger_to_compare():
    assert drift({"EveryMinutes": 10}, {"StartBoundary": AT_330}) == "none"


def test_a_fixed_utc_offset_is_drift_because_it_moves_the_job_an_hour_at_a_clock_change():
    said = drift({"Day": "Wednesday", "At": "3:30AM"}, {"DaysOfWeek": WEDNESDAY, "StartBoundary": AT_330})
    assert said == "installed Wed 03:30 at fixed offset -07:00, jobs.ps1 says Wed 03:30 local time"


def test_a_local_boundary_loses_its_offset():
    code = f". '{SCRIPT}'; Get-JobLocalBoundary '{AT_330}'"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", code], capture_output=True, text=True)
    assert done.stdout.strip() == "2026-10-05T03:30:00"
