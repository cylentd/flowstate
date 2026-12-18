# Whether a job's last run failed, and where its log lives and how old it is.
# Dot-sourced by install.ps1 (-Check) and jobs-dashboard.ps1 so both give the same
# verdict on the same job.
#
# $job.Log is either one file (watch.log) or a directory of dated files. A directory
# may be shared by several jobs, so $job.LogFilter picks this job's files out of it.

# Newest log file by default. With -Since, the first file written at or after that time
# instead: the log of the run that started then, not of a manual run made afterwards.
function Get-JobLogFile($job, $Since) {
    if (-not (Test-Path $job.Log)) { return $null }
    $item = Get-Item $job.Log
    if (-not $item.PSIsContainer) { return $item }
    $filter = if ($job.LogFilter) { $job.LogFilter } else { "*" }
    $files = @(Get-ChildItem $job.Log -File -Filter $filter | Sort-Object LastWriteTime)
    if ($Since) {
        $match = $files | Where-Object { $_.LastWriteTime -ge $Since } | Select-Object -First 1
        if ($match) { return $match }
    }
    $files | Select-Object -Last 1
}

# Task Scheduler result codes that are not failures: success, running, not yet run,
# stopped by user. Any other LastTaskResult is a failed run.
$JobOkResults = @(0, 267009, 267011, 267014)

# A failed result as a sentence. A PowerShell script's exit code arrives as-is (1, 2...);
# the large values are Windows HRESULTs, which only mean something in hex.
function Get-JobFailureText($code) {
    if ($code -ge 0 -and $code -lt 65536) { return "the script exited with code $code" }
    return "Task Scheduler reported error 0x{0:X8}" -f $code
}

# Days in the order of Task Scheduler's DaysOfWeek bits: Sunday is 1, Saturday 64.
$JobWeekDays = @("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")

function Get-JobScheduleText($days, $time) {
    $short = @($days | ForEach-Object { $_ -replace "^(...).*$", '$1' })
    "$($short -join ' ') $time"
}

# Where an installed weekly trigger disagrees with jobs.ps1, as a sentence; nothing when it agrees.
# Task Scheduler keeps the trigger it was given, so a changed Day or At in jobs.ps1 stays on paper
# until install.ps1 re-registers the task, and it does that only for a job this reports (2026-10-30:
# worker-app-flake ran nightly for 24 days after it went weekly on 2026-10-06).
#
# New-ScheduledTaskTrigger stamps its start with today's UTC offset, and Task Scheduler then holds
# that instant through a clock change, so the job runs an hour off for half the year. A boundary
# with no offset is wall-clock time (checked by NextRunTime across the 2026-11-01 change).
function Get-JobLocalBoundary($boundary) {
    ([string]$boundary) -replace "[+-]\d\d:\d\d$", ""
}

# Register-ScheduledTask adds the offset back to a trigger object, so a local start needs the XML route.
function Get-JobLocalXml($xml) {
    ([string]$xml) -replace "(<StartBoundary>[^<]*?)[+-]\d\d:\d\d(</StartBoundary>)", '$1$2'
}

function Get-JobTriggerDrift($job, $task) {
    if (-not $job.Day) { return $null }
    $wantDays = @($JobWeekDays | Where-Object { @($job.Day) -contains $_ })
    $wantTime = ([datetime]$job.At).ToString("HH:mm")
    $trigger = @($task.Triggers)[0]
    $hasDays = @(0..6 | Where-Object { $trigger.DaysOfWeek -band (1 -shl $_) } | ForEach-Object { $JobWeekDays[$_] })
    $boundary = [string]$trigger.StartBoundary
    $hasTime = $boundary -replace "^.*T(\d\d:\d\d).*$", '$1'
    $has = Get-JobScheduleText $hasDays $hasTime
    $want = Get-JobScheduleText $wantDays $wantTime
    if ($has -ne $want) { return "installed $has, jobs.ps1 says $want" }
    $local = Get-JobLocalBoundary $boundary
    if ($local -ne $boundary) { return "installed $has at fixed offset $($boundary.Substring($local.Length)), jobs.ps1 says $want local time" }
    $null
}

function Get-JobLogAgeHours($job) {
    $file = Get-JobLogFile $job
    if (-not $file) { return $null }
    (New-TimeSpan -Start $file.LastWriteTime -End (Get-Date)).TotalHours
}
