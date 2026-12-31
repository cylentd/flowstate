# Keeps the one shared dev server (devserver.py) running on http://127.0.0.1:8000/. Fires every 5 min
# (jobs.ps1, EveryMinutes) and is idempotent, so a run is always one of four outcomes:
#
#   ok         port 8000 answers /__devserver with this repo's version: nothing to do
#   restarted  it answers with an older version (a change landed on main): stop it, start the new one
#   started    nothing listens on 8000: start it
#   refused    something else holds 8000: log who, exit 1, touch nothing. Never kill a stranger.
#
# The server runs from a copy in ~/.agents/devserver, not from ~/.agent-config-code: run-job.ps1
# force-checks-out that tree before every job, and a server should not run out of a folder that
# moves under it. It is started through Win32_Process.Create, so it is nobody's child: it outlives
# this script, the wscript wrapper and the task, and no job object can take it down with them.
#
# Every run writes one line to ~/.agent-jobs/devserver.log, so the log's age is the job's health
# signal (install.ps1 -Check); the server adds an hourly heartbeat to the same file.

$ErrorActionPreference = "Stop"
$port = 8000
$dir = Join-Path $env:USERPROFILE ".agents\devserver"
$logFile = Join-Path $env:USERPROFILE ".agent-jobs\devserver.log"
# Every file the server runs from; devserver.py's CODE_FILES lists the same names in the same order.
$codeFiles = @("devserver.py", "looks_api.py", "looks_delivery.py", "looks_text.py", "looks_status.py", "looks_usage.py", "looks_dashboard.py", "looks_snapshot.py", "looks_public.py", "devserver_static.py")
$flowstatePageDir = Join-Path $env:USERPROFILE ".agent-config-code\scripts\flowstate_page"
$mounts = Join-Path $dir "mounts.json"

function Log($msg) {
    $line = "{0} job {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    try { Add-Content -Path $logFile -Value $line -Encoding utf8 } catch { }  # the server may be mid-trim
    Write-Host $line
}

function Get-Devserver {
    try { return Invoke-RestMethod "http://127.0.0.1:$port/__devserver" -TimeoutSec 5 -UseBasicParsing }
    catch { return $null }
}

New-Item -ItemType Directory -Force -Path $dir, (Split-Path $logFile) | Out-Null

# A fresh machine gets the seed mounts; after that the file belongs to the sessions that add to it.
if (-not (Test-Path $mounts)) {
    $seed = Get-Content (Join-Path $PSScriptRoot "devserver.seed.json") -Raw
    [IO.File]::WriteAllText($mounts, $seed.Replace("~/", ($HOME.Replace("\", "/") + "/")))
    Log "seeded $mounts"
}

# Migrate existing mounts. The server redirects the old looks URL.
$mountMap = Get-Content $mounts -Raw | ConvertFrom-Json
if (-not $mountMap.PSObject.Properties["flowstate"] -or $mountMap.PSObject.Properties["looks"]) {
    if (-not $mountMap.PSObject.Properties["flowstate"]) {
        $mountMap | Add-Member -NotePropertyName flowstate -NotePropertyValue ($flowstatePageDir -replace "\\", "/")
    }
    $mountMap.PSObject.Properties.Remove("looks")
    # No BOM: PowerShell 5.1's -Encoding utf8 writes one, and a BOM made read_mounts return {} (review 2026-11-19).
    [System.IO.File]::WriteAllText($mounts, ($mountMap | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
    Log "updated the Flowstate mount"
}

# devserver.py reports the first 12 hex digits of the sha256 over its code files, concatenated, as its version.
$bytes = foreach ($name in $codeFiles) { [System.IO.File]::ReadAllBytes((Join-Path $PSScriptRoot $name)) }
$want = ([System.BitConverter]::ToString([System.Security.Cryptography.SHA256]::Create().ComputeHash([byte[]]$bytes)) -replace "-", "").Substring(0, 12).ToLower()  # magic-ok: 12 hex digits, the length devserver.py reports as its version

$listener = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) | Select-Object -First 1
if ($listener) {
    $info = Get-Devserver
    if (-not $info -or $info.devserver -ne 1) {
        $owner = Get-Process -Id $listener.OwningProcess -ErrorAction SilentlyContinue
        Log "refused: port $port is held by pid $($listener.OwningProcess) ($($owner.ProcessName)), not the devserver"
        exit 1
    }
    if ($info.version -eq $want) {
        Log "ok pid=$($info.pid) version=$want"
        exit 0
    }
    Log "restarting pid=$($info.pid): it runs version $($info.version), main has $want"
    Stop-Process -Id $info.pid -Force -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 20 -and (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue); $i++) {
        Start-Sleep -Milliseconds 500
    }
}

foreach ($name in $codeFiles) { Copy-Item (Join-Path $PSScriptRoot $name) (Join-Path $dir $name) -Force }
$live = Join-Path $dir "devserver.py"

# pythonw has no console, so the server never draws a window. Same python as every other job: PATH's.
$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) {
    $py = (Get-Command python.exe -ErrorAction Stop).Source
    $pyw = Join-Path (Split-Path $py) "pythonw.exe"
}
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = "`"$pyw`" `"$live`" serve"; CurrentDirectory = $dir }
if ($r.ReturnValue -ne 0) {
    Log "start failed: Win32_Process.Create returned $($r.ReturnValue)"
    exit 1
}

for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    $info = Get-Devserver
    if ($info -and $info.devserver -eq 1) {
        Log "started pid=$($info.pid) version=$($info.version) http://localhost:$port/"
        exit 0
    }
}
Log "start failed: pid $($r.ProcessId) launched but http://127.0.0.1:$port/__devserver never answered (see server lines above)"
exit 1
