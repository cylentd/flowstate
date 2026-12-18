# Fires every 15 min (jobs.ps1, EveryMinutes). guard_watch.py queues anything new that gives code a way
# back onto this PC in ~/.agent-guard/unseen.txt; this wrapper shows the queue in a box that stays on
# screen until dismissed, because a toast is gone by the time you unlock the PC. Only the text shown is
# removed, and only after the click, so a killed box returns and newer findings wait for the next box.
# The 2 h task limit can kill the task and leave the box's process alive, so a named mutex keeps it to
# one box. ~/.agent-guard/alerts.log keeps every finding; ~/.agent-guard/watch.log is the health signal.
#
# -Test shows a sample box, to prove a box reaches the desktop.

param([switch]$Test)

$ErrorActionPreference = "Stop"
$MAX_LINES = 20  # keeps the box on screen; alerts.log has the rest
$BOX_LOCK = "agent-guard-box"
$TITLE = "agent-guard: check this PC"
$guardDir = Join-Path $env:USERPROFILE ".agent-guard"
$unseen = Join-Path $guardDir "unseen.txt"

function Format-Findings($text) {
    $lines = @($text -split "`r?`n" | Where-Object { $_ })
    $body = @($lines | Select-Object -First $MAX_LINES) -join "`n"
    if ($lines.Count -gt $MAX_LINES) { $body += "`n...and $($lines.Count - $MAX_LINES) more" }
    "$body`n`nHistory: $guardDir\alerts.log"
}

function Show-Box($text) {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show($text, $TITLE,
        [System.Windows.Forms.MessageBoxButtons]::OK, [System.Windows.Forms.MessageBoxIcon]::Warning,
        [System.Windows.Forms.MessageBoxDefaultButton]::Button1,
        [System.Windows.Forms.MessageBoxOptions]::DefaultDesktopOnly)
}

function Show-Queue($showBox) {
    if (-not (Test-Path $unseen)) { return }
    $shown = Get-Content -Raw -Encoding UTF8 $unseen
    & $showBox (Format-Findings $shown)
    $rest = (Get-Content -Raw -Encoding UTF8 $unseen).Substring($shown.Length)
    if ($rest) { [IO.File]::WriteAllText($unseen, $rest) } else { Remove-Item $unseen }
}

function Enter-BoxLock($name) {
    # Stays held until this process exits, which is the point: the box lives as long as the process.
    $script:lock = New-Object System.Threading.Mutex($false, $name)
    try { return $script:lock.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { return $true }
}

if ($MyInvocation.InvocationName -ne '.') {
    if ($Test) {
        Show-Box (Format-Findings "Test only. Nothing was found.")
        exit 0
    }
    & python (Join-Path $PSScriptRoot "guard_watch.py")
    $code = $LASTEXITCODE
    # A failed scan still shows what is queued, then fails the run.
    if (Enter-BoxLock $BOX_LOCK) { Show-Queue ${function:Show-Box} }
    exit $code
}
