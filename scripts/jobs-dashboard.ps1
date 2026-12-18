# Render a local status console for every scheduled job on this machine.
#
#   powershell -ExecutionPolicy Bypass -File scripts\jobs-dashboard.ps1
#   -> ~\.agent-jobs\dashboard.html   (opens with -Open)
#
# The page is self-contained: data is baked in at generation time, so it works from
# file:// with no server and no fetch (which file:// would block anyway). It cannot
# refresh itself, so instead it is honest about age -- the header counts up from the
# generation timestamp and turns amber, then red, as the data goes stale.
#
# Job facts come from scripts/jobs.ps1, the same declaration install.ps1 registers
# from, so the console can never show a job the machine does not actually have.

[CmdletBinding()]
# -Path writes somewhere else, for previewing a change without overwriting the live page.
param([switch]$Open, [string]$Path = (Join-Path $env:USERPROFILE ".agent-jobs\dashboard.html"))

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\jobs.ps1"

New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
$dest = $Path

. "$PSScriptRoot\job-log.ps1"

function When($dt) { $dt.ToString("ddd MMM d, h:mm tt") }

# ---------------------------------------------------------------- jobs
$jobRows = @()
foreach ($job in $Jobs) {
    $task = Get-ScheduledTask -TaskName $job.Name -ErrorAction SilentlyContinue
    $info = if ($task) { Get-ScheduledTaskInfo -TaskName $job.Name } else { $null }
    $logFile = Get-JobLogFile $job
    $age = Get-JobLogAgeHours $job
    $ran = $info -and $info.LastRunTime -gt [datetime]"2000-01-01"
    $neverRan = $info -and $info.LastTaskResult -eq 267011
    $state = if ($task) { [string]$task.State } else { "Absent" }
    # This page is being written by the dashboard job, so it always reads "Running".
    # That is true and useless; report it as idle between its own runs.
    if ($job.Name -eq "agent-jobs-dashboard" -and $state -eq "Running") { $state = "Ready" }

    # Each fault is a sentence the reader can act on, not a code to look up.
    $faults = @()
    $fixCmd = if ($job.Installer) { $job.Installer } else { "install.ps1" }
    if (-not $task) { $faults += "Not registered in Task Scheduler. Register it with $fixCmd." }
    elseif ($state -eq "Disabled") { $faults += "Disabled in Task Scheduler." }
    if ($info -and $info.LastTaskResult -notin $JobOkResults) {
        $faults += "Last run on $(When $info.LastRunTime) failed: $(Get-JobFailureText $info.LastTaskResult)."
    }
    if ($null -eq $age -and -not $neverRan) { $faults += "No log file found in $($job.Log)." }
    elseif ($null -ne $age -and $age -gt $job.MaxLogAgeHours) {
        $faults += "Log has not changed in {0:N0} hours. It should change at least every {1} hours." -f $age, $job.MaxLogAgeHours
    }

    # The end of the log is where a script says why it stopped. Only carried for a
    # job with a fault, so a healthy page stays short.
    $tail = $null
    if ($faults.Count -and $ran) { $logFile = Get-JobLogFile $job -Since $info.LastRunTime }
    if ($faults.Count -and $logFile) {
        $lines = @(Get-Content $logFile.FullName -Encoding UTF8)
        $tail = [ordered]@{
            path  = $logFile.FullName
            total = $lines.Count
            # "$_" strips the PSPath/ReadCount notes Get-Content attaches; left on, each
            # line serializes as an object and the page prints "[object Object]".
            lines = @($lines | Select-Object -Last 15 | ForEach-Object { "$_" })
        }
    }

    $days = @($job.Day)
    $atText = if ($job.At) { $job.At -replace '(\d)([AP]M)$', '$1 $2' }
    $jobRows += [ordered]@{
        name       = $job.Name
        group      = $job.Group
        owner      = $job.Owner
        blurb      = $job.Blurb
        # The week view places each run by these; schedule below is the same facts as words.
        kind       = $job.Kind      # null when unset; the page flags it for a group with a week calendar
        days       = if ($job.Day) { @($days | ForEach-Object { $_.Substring(0,3) }) } else { @() }
        at         = $atText
        everyMin   = $job.EveryMinutes
        schedule   = if ($job.Day -and $days.Count -eq 7) { "Daily $atText" }
                     elseif ($job.Day) { "$(($days | ForEach-Object { $_.Substring(0,3) }) -join ', ') $atText" }
                     elseif ($job.EveryMinutes) { "Every $($job.EveryMinutes) min" }
                     else { "Always on" }
        expires    = if ($job.Until) { ([datetime]$job.Until).ToString("MMM d, yyyy") } else { $null }
        state      = $state
        failed     = [bool]($info -and $info.LastTaskResult -notin $JobOkResults)
        lastRunIso = if ($ran) { $info.LastRunTime.ToString("o") } else { $null }
        nextRunIso = if ($info -and $info.NextRunTime) { $info.NextRunTime.ToString("o") } else { $null }
        logAgeH    = if ($null -ne $age) { [math]::Round($age, 2) } else { $null }
        faults     = $faults
        tail       = $tail
    }
}

# ---------------------------------------------------------------- dev servers
$ports = @()
foreach ($c in (Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
                Where-Object { $_.LocalPort -ge 3000 -and $_.LocalPort -le 9999 })) {
    $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -in @("node", "python", "pythonw", "vite")) {
        $ports += [ordered]@{ port = $c.LocalPort; pid_ = $c.OwningProcess; name = $p.ProcessName }
    }
}
$ports = @($ports | Sort-Object { $_.port } -Unique)

# ---------------------------------------------------------------- work
# What every Lead and branch is doing, from three witnesses: the Lead ledger,
# the land time log, and `git work`. A missing file is "none yet" on the page, never an error.
function Read-JsonFile($p) {
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
    try { Get-Content -LiteralPath $p -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction Stop }
    catch { [pscustomobject]@{ unreadable = "$($_.Exception.Message)" } }
}
$timelogPath  = if ($env:AGENT_TIMELOG) { $env:AGENT_TIMELOG } else { Join-Path $env:USERPROFILE ".agent-timelog\lands.jsonl" }

# Ledger: open items only (landed and dropped are history), plus each repo's live Lead.
$ledger = [ordered]@{ present = $false; items = @(); conductors = @(); error = $null }
$led = $null
try {
    $flowstate = Join-Path (Split-Path -Parent $PSScriptRoot) "shared/skills/flowstate/scripts/flowstate.py"
    # Store "repo" keeps a ledger per repository, so ask from the repo that holds this script,
    # not from whatever folder the job started in. Stderr is dropped: the page reports the failure.
    $prevEap = $ErrorActionPreference
    Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
    try {
        $ErrorActionPreference = "Continue"
        $conductorDir = & python $flowstate store-path 2>$null
    } finally {
        $ErrorActionPreference = $prevEap
        Pop-Location
    }
    if ($LASTEXITCODE -ne 0 -or -not $conductorDir) { throw "Flowstate store-path failed" }
    $led = Read-JsonFile (Join-Path $conductorDir "ledger.json")
} catch {
    $ledger.error = "ledger store could not be resolved"
}
if ($led -and $led.unreadable) {
    $ledger.present = $true
    $ledger.error = "ledger unreadable"
} elseif ($led) {
    $ledger.present = $true
    $ledger.items = @($led.items | Where-Object { $_ -and $_.state -in @("queued", "running", "blocked", "needs-david") } |
        ForEach-Object { [ordered]@{
            id = $_.id; repo = $_.repo; title = $_.title; state = $_.state; owner = $_.owner
            branch = $_.branch; started = $_.started; updated = $_.updated; note = $_.note
        } })
    if ($led.conductors) {
        $ledger.conductors = @($led.conductors.PSObject.Properties | ForEach-Object {
            [ordered]@{ repo = $_.Name; session = $_.Value.session; seen = $_.Value.seen }
        })
    }
}

# Land times: the median of a (repo, kind)'s last 10 lands. Whether n is enough to trust is
# the page's call, so every group is passed with its n.
$lands = [ordered]@{ present = $false; groups = @() }
if (Test-Path -LiteralPath $timelogPath -PathType Leaf) {
    $records = @(Get-Content $timelogPath -Encoding UTF8 | ForEach-Object {
        try { if ($_.Trim()) { $_ | ConvertFrom-Json } } catch { }
    } | Where-Object { $_ -and $_.repo -and $null -ne $_.minutes })
    if ($records.Count) {
        $lands.present = $true
        $lands.groups = @($records | Group-Object { "$($_.repo)|$(if ($_.kind) { $_.kind } else { 'other' })" } | ForEach-Object {
            $last = @($_.Group | Sort-Object { [datetime]$_.landed } -Descending | Select-Object -First 10)
            $mins = @($last | ForEach-Object { [double]$_.minutes } | Sort-Object)
            $n = $mins.Count
            $med = if ($n % 2) { $mins[($n - 1) / 2] } else { ($mins[$n / 2 - 1] + $mins[$n / 2]) / 2 }
            $first = $last[0]
            [ordered]@{
                repo = $first.repo; kind = if ($first.kind) { $first.kind } else { "other" }
                n = $n; median = [math]::Round($med, 1)
            }
        } | Sort-Object { $_.repo }, { $_.kind })
    }
}

# Open branches: work.ps1 is a script that prints a table, not a library, so it is run
# dot-sourced inside this function with the two printing commands shadowed. A function
# outranks a cmdlet of the same name, so work.ps1 does all its gathering and sorting
# unchanged and its display step hands the rows over instead of drawing them.
function Get-WorkBoard {
    $script:wbRows = @()
    function Format-Table { $script:wbRows = @($input) }
    function Write-Host { }
    . "$PSScriptRoot\work.ps1"
    return [ordered]@{
        rows   = @($script:wbRows | ForEach-Object { [ordered]@{
            repo = $_.Repo; branch = $_.Branch; where = $_.Where; age = $_.Age; pair = $_.Pair; state = $_.State } })
        counts = $counts
    }
}
$branches = [ordered]@{ rows = @(); counts = @{}; error = $null }
try {
    $wb = Get-WorkBoard
    $branches.rows = $wb.rows
    $branches.counts = $wb.counts
} catch {
    $branches.error = "$($_.Exception.Message)"
}
$work = [ordered]@{ ledger = $ledger; lands = $lands; branches = $branches }

# ---------------------------------------------------------------- emit
$faultCount = @($jobRows | Where-Object { $_.faults.Count -gt 0 }).Count
$payload = [ordered]@{
    generated  = (Get-Date).ToString("o")
    generatedH = (Get-Date).ToString("ddd dd MMM HH:mm:ss")
    host       = $env:COMPUTERNAME
    faults     = $faultCount
    jobs       = $jobRows
    ports      = $ports
    work       = $work
} | ConvertTo-Json -Depth 8 -Compress
# Log tails are arbitrary text; a "</script>" inside one would end the data block early.
$payload = $payload.Replace("</", "<\/")

# Structure, style and behaviour are three files, inlined here into one page so it
# still opens from file:// with nothing beside it.
# -Encoding UTF8 on the read matters: PS 5.1 otherwise decodes the template as ANSI,
# and every non-ASCII glyph in it comes out the far side as mojibake.
function Part($name) { Get-Content "$PSScriptRoot\jobs-dashboard.$name" -Raw -Encoding UTF8 }
$page = (Part "template.html").Replace("/*__CSS__*/", (Part "css")).Replace("/*__JS__*/", (Part "js"))
Set-Content -Path $dest -Value $page.Replace("/*__DATA__*/null", $payload) -Encoding utf8

Write-Output "$faultCount fault(s) -> $dest"
if ($Open) { Start-Process $dest }
