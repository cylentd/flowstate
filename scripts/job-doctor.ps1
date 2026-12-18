# Re-run the scheduled jobs whose last run failed, once a day.
#
#   powershell -ExecutionPolicy Bypass -File scripts\job-doctor.ps1 [-WhatIf]
#   -> ~\.agent-jobs\doctor-<date>.txt
#
# Why this exists: a Windows task's LastTaskResult is frozen until its NEXT scheduled
# run. Fix the bug by hand at noon and the dashboard still shows the 6:30 AM failure --
# for a weekly job, for six more days. Both faults visible on 2026-09-19 were already
# fixed code still showing red. Re-running the task is the only thing that clears it,
# and it is also the cheapest real repair: half these failures are one bad fetch.
#
# It fixes nothing a human would have to fix. A failure that survives its retry stays
# on the dashboard with its log tail, which is where a code fix starts anyway.
#
# Retry is per-job ($job.Retry in jobs.ps1), never blanket: a job that posts to Discord
# must not post twice, and a second poller on one IP is how the Target 403 happened.

[CmdletBinding()]
param(
    # Print what would be retried, start nothing.
    [switch]$WhatIf,
    # Give up on a retry after this long. The slowest job (sample morning) takes ~6 min.
    [int]$TimeoutMinutes = 20
)

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\jobs.ps1"
. "$PSScriptRoot\job-log.ps1"

$logDir = Join-Path $env:USERPROFILE ".agent-jobs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir ("doctor-{0}.txt" -f (Get-Date -Format "yyyy-MM-dd"))

function Log($msg) {
    $line = "{0}  {1}" -f (Get-Date -Format "HH:mm:ss"), $msg
    Add-Content -Path $logFile -Value $line -Encoding utf8
    Write-Output $line
}

Log "=== job doctor ==="

# A job is sick when its last run failed, or when its log stopped moving. The log-age
# check is the one that catches a job sitting Ready with exit code 0 having done nothing.
function Get-Sickness($job) {
    $task = Get-ScheduledTask -TaskName $job.Name -ErrorAction SilentlyContinue
    if (-not $task) { return "not registered in Task Scheduler" }
    if ($task.State -eq "Disabled") { return "disabled in Task Scheduler" }
    if ($task.State -eq "Running") { return $null }
    $info = Get-ScheduledTaskInfo -TaskName $job.Name
    if ($info.LastTaskResult -notin $JobOkResults) {
        return "last run {0:ddd MMM d h:mm tt} failed: {1}" -f $info.LastRunTime, (Get-JobFailureText $info.LastTaskResult)
    }
    $age = Get-JobLogAgeHours $job
    if ($null -eq $age) {
        if ($info.LastTaskResult -eq 267011) { return $null }   # never ran, nothing to heal
        return "no log file in $($job.Log)"
    }
    if ($age -gt $job.MaxLogAgeHours) {
        return "log has not changed in {0:N0}h, budget {1}h" -f $age, $job.MaxLogAgeHours
    }
    return $null
}

$sick = @()
foreach ($job in $Jobs) {
    $why = Get-Sickness $job
    if ($why) { $sick += [pscustomobject]@{ Job = $job; Why = $why } }
}

if (-not $sick.Count) {
    Log "all $($Jobs.Count) jobs healthy. Nothing to do."
    exit 0
}

$healed = 0
$stillSick = @()
foreach ($case in $sick) {
    $job = $case.Job
    Log "$($job.Name): $($case.Why)"

    if (-not $job.Retry) {
        Log "  not retry-safe by declaration. Left for a human."
        $stillSick += $case
        continue
    }
    $task = Get-ScheduledTask -TaskName $job.Name -ErrorAction SilentlyContinue
    if (-not $task -or $task.State -eq "Disabled") {
        Log "  cannot retry a task that is absent or disabled. Run install.ps1."
        $stillSick += $case
        continue
    }
    if ($WhatIf) {
        Log "  would retry (-WhatIf)."
        continue
    }

    # Start-ScheduledTask, not the script directly: only a run through the task updates
    # LastTaskResult, which is the field the dashboard and install.ps1 -Check read.
    Log "  retrying..."
    Start-ScheduledTask -TaskName $job.Name
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    do {
        Start-Sleep -Seconds 15
        $state = (Get-ScheduledTask -TaskName $job.Name).State
    } while ($state -eq "Running" -and (Get-Date) -lt $deadline)

    if ($state -eq "Running") {
        Log "  still running after $TimeoutMinutes min. Left alone; tomorrow's run checks again."
        $stillSick += $case
        continue
    }
    $after = Get-ScheduledTaskInfo -TaskName $job.Name
    if ($after.LastTaskResult -in $JobOkResults) {
        Log "  HEALED. Exit 0; the dashboard fault clears on its next render."
        $healed++
    } else {
        Log "  retry failed too: $(Get-JobFailureText $after.LastTaskResult). This one needs a code fix."
        $stillSick += $case
    }
}

Log ("{0} sick, {1} healed, {2} still sick" -f $sick.Count, $healed, $stillSick.Count)
foreach ($case in $stillSick) { Log "  still sick: $($case.Job.Name)" }

# Exit 0 even with a job still sick: this job's own health is whether it ran and looked,
# and a non-zero exit would put the doctor itself on the dashboard as the fault.
exit 0
