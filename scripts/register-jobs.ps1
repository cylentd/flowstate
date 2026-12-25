<#
.SYNOPSIS
  Register the scheduled jobs declared in jobs.ps1 with Task Scheduler. Idempotent.

.DESCRIPTION
  Called by install.py. A job that is registered, enabled, pointed at its script and on its declared
  schedule is left alone; anything else is (re)registered. Jobs a project owns are only verified.
  Exit code is 0 when every selected job is in place, 1 otherwise.

.PARAMETER Check
  Report each job without registering anything.

.PARAMETER Only
  Comma-separated job names. Default: every job this repo owns.

.PARAMETER PreserveDisabledJobs
  Comma-separated task names to verify as already disabled, including tasks outside Only.

.PARAMETER Remove
  Unregister every job this repo owns, disabled ones included. With Check, only list them.
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [string]$Only,
    [string]$PreserveDisabledJobs,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$Here = Split-Path $PSScriptRoot -Parent
$OwnedHere = @("agent-config", "flowstate")
. "$PSScriptRoot\jobs.ps1"
. "$PSScriptRoot\job-log.ps1"

$selected = if ($Only) { @($Only -split ",") } else { @() }
$preserved = if ($PreserveDisabledJobs) { @($PreserveDisabledJobs -split "," | Select-Object -Unique) } else { @() }
$problems = 0

function Write-JobStatus($ok, $text) {
    Write-Host ("{0} job      {1}" -f $(if ($ok) { "OK " } else { "FIX" }), $text)
}

if ($Remove) {
    foreach ($job in $Jobs) {
        if ($job.Owner -notin $OwnedHere) { continue }
        # A task of the user's may share the name. Every task registered here runs through run-job.ps1.
        $ours = @(Get-ScheduledTask -TaskName $job.Name -ErrorAction SilentlyContinue | Where-Object {
            @($_.Actions | Where-Object { $_.Arguments -like "*run-job.ps1*" }).Count -gt 0 })
        if ($ours.Count -eq 0) { continue }
        $detail = "$($job.Name) (remove)"
        $removed = $false
        if (-not $Check) {
            try {
                $ours | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop
                $removed = $true
            } catch { $detail += "  FAILED: $($_.Exception.Message)" }
        }
        Write-JobStatus $removed $detail
        if (-not $removed) { $problems++ }
    }
    exit [int]($problems -gt 0)
}

foreach ($name in $preserved) {
    $tasks = @(Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue |
        Where-Object { $_.TaskName -eq $name })
    $disabled = $tasks.Count -gt 0 -and @($tasks | Where-Object { $_.State -ne "Disabled" }).Count -eq 0
    $detail = if ($disabled) { "DISABLED (preserved)" }
        elseif ($tasks.Count -eq 0) { "NOT REGISTERED" }
        else { "EXPECTED DISABLED" }
    Write-JobStatus $disabled "$name  $detail"
    if (-not $disabled) { $problems++ }
}
if ($problems -gt 0 -and -not $Check) {
    Write-Host "$problems job problem(s)"
    exit 1
}

# Every registered job runs out of $JobsRepo (~/.agent-config-code), so it must exist before any task fires.
$codeOk = Test-Path "$JobsRepo\scripts\run-job.ps1"
if (-not $codeOk -and -not $Check) {
    git -C $Here fetch --quiet origin main
    if (-not (Test-Path "$JobsRepo\.git")) { git -C $Here worktree add --detach $JobsRepo origin/main --quiet }
    else { git -C $JobsRepo checkout --detach --force --quiet origin/main }
    $codeOk = Test-Path "$JobsRepo\scripts\run-job.ps1"
}
Write-JobStatus $codeOk "$JobsRepo  (detached origin/main; the code every job runs)"
if (-not $codeOk) { $problems++ }

foreach ($job in $Jobs) {
    if ($job.Name -in $preserved) { continue }
    if ($selected.Count -gt 0 -and $job.Name -notin $selected) { continue }
    $owned = $job.Owner -in $OwnedHere
    $task = Get-ScheduledTask -TaskName $job.Name -ErrorAction SilentlyContinue
    $registered = $null -ne $task
    $enabled = $registered -and $task.State -ne "Disabled"
    $pointsRight = $true
    if ($registered -and $owned) {
        # A changed argument (such as a new safety flag) re-registers the task. Literal match, not -like.
        # A job registers one action; an extra one could still run the old command.
        $actions = @($task.Actions)
        $pointsRight = $actions.Count -eq 1 -and @($actions | Where-Object {
            $_.Arguments -like "*$($job.Script)*" -and $_.Arguments -like "*run-job.ps1*" -and
            (-not $job.Arguments -or $_.Arguments.Contains($job.Arguments)) }).Count -eq 1
    }
    $drift = $null
    if ($registered -and $owned) { $drift = Get-JobTriggerDrift $job $task }
    $ok = $registered -and $enabled -and $pointsRight -and -not $drift
    $detail = $job.Name
    if ($drift) { $detail += "  SCHEDULE DRIFT: $drift" }
    if (-not $registered) { $detail += "  NOT REGISTERED" }
    Write-JobStatus $ok $detail
    if ($ok) { continue }
    if (-not $owned) {
        Write-Host "     $($job.Owner) owns this one. Register with: $($job.Installer)"
        if ($job.Name -eq "TCG Restock Watch") {
            Write-Host "     first confirm no watch.py is already running -- two pollers on one IP get the IP blocked"
        }
        $problems++
        continue
    }
    if ($Check) { $problems++; continue }

    # A Hidden job goes through wscript, whose Run() can suppress the console window outright.
    $scriptArgs = if ($job.Arguments) { " $($job.Arguments)" } else { "" }
    $runJob = "$JobsRepo\scripts\run-job.ps1"
    if ($job.Hidden) {
        $action = New-ScheduledTaskAction -Execute "wscript.exe" `
            -Argument "//nologo `"$JobsRepo\scripts\run-hidden.vbs`" `"$runJob`" `"$($job.Script)`"$scriptArgs" `
            -WorkingDirectory $job.WorkDir
    } else {
        $action = New-ScheduledTaskAction -Execute "powershell.exe" `
            -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$runJob`" `"$($job.Script)`"$scriptArgs" `
            -WorkingDirectory $job.WorkDir
    }
    if ($job.EveryMinutes) {
        # TimeSpan::MaxValue is rejected by the 5.1 cmdlet; a decade is forever enough.
        $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) `
            -RepetitionInterval (New-TimeSpan -Minutes $job.EveryMinutes) `
            -RepetitionDuration (New-TimeSpan -Days 3650)  # magic-ok: a decade, as in the old install.ps1
    } else {
        $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $job.Day -At $job.At
    }
    if ($job.Until) { $trigger.EndBoundary = $job.Until }
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
    $settings.DisallowStartIfOnBatteries = $false
    $settings.StopIfGoingOnBatteries = $false
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    try {
        Register-ScheduledTask -TaskName $job.Name -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
        if (-not $job.EveryMinutes) {
            $localXml = Get-JobLocalXml (Export-ScheduledTask -TaskName $job.Name)
            Register-ScheduledTask -TaskName $job.Name -Xml $localXml -Force -ErrorAction Stop | Out-Null
        }
        Write-Host "     registered"
    } catch {
        Write-Host "     REGISTRATION FAILED: $($_.Exception.Message)"
        $problems++
    }
}

Write-Host "$problems job problem(s)"
exit [int]($problems -gt 0)
