<#
.SYNOPSIS
  One-shot snapshot of what is using CPU and memory on this Windows machine.
  Read-only: it never stops or changes a process.

.PARAMETER SampleSeconds
  How long to measure live CPU. Default 3.

.PARAMETER Top
  Rows per table. Default 10.
#>
param(
    [int]$SampleSeconds = 3,
    [int]$Top = 10
)

$ErrorActionPreference = 'SilentlyContinue'
$cores = [Environment]::ProcessorCount
$now = Get-Date

function Section($title) { "`n=== $title ===" }
function Short($s, $n = 110) { if (-not $s) { return '' }; $s = $s -replace '\s+', ' '; if ($s.Length -gt $n) { $s.Substring(0, $n) + '...' } else { $s } }

# --- system totals ---
$os = Get-CimInstance Win32_OperatingSystem
$totalGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
$freeGB = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
$commitLimitGB = [math]::Round($os.TotalVirtualMemorySize / 1MB, 1)
$commitUsedGB = [math]::Round(($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB, 1)
$compress = Get-Process -Name 'Memory Compression'
$compressGB = if ($compress) { [math]::Round($compress.WorkingSet64 / 1GB, 1) } else { 0 }

# --- live CPU: two samples of TotalProcessorTime ---
$procs = Get-Process
$t0 = @{}
foreach ($p in $procs) { if ($p.TotalProcessorTime) { $t0[$p.Id] = $p.TotalProcessorTime.TotalMilliseconds } }
Start-Sleep -Seconds $SampleSeconds
$procs = Get-Process
$cim = @{}
Get-CimInstance Win32_Process | ForEach-Object { $cim[[int]$_.ProcessId] = $_ }

$rows = foreach ($p in $procs) {
    $c = $cim[$p.Id]
    $before = $t0[$p.Id]
    $cpuNow = if ($null -ne $before -and $p.TotalProcessorTime) {
        ($p.TotalProcessorTime.TotalMilliseconds - $before) / ($SampleSeconds * 1000) * 100
    } else { 0 }
    $ageH = if ($p.StartTime) { ($now - $p.StartTime).TotalHours } else { $null }
    [pscustomobject]@{
        Name      = $p.Name
        Id        = $p.Id
        ParentId  = if ($c) { [int]$c.ParentProcessId } else { $null }
        CpuNowPct = [math]::Round($cpuNow)            # 100 = one full core
        CpuMin    = if ($p.TotalProcessorTime) { [math]::Round($p.TotalProcessorTime.TotalMinutes) } else { 0 }
        AgeH      = if ($null -ne $ageH) { [math]::Round($ageH, 1) } else { $null }
        WsMB      = [math]::Round($p.WorkingSet64 / 1MB)
        PrivMB    = [math]::Round($p.PrivateMemorySize64 / 1MB)
        Threads   = $p.Threads.Count
        Cmd       = if ($c) { $c.CommandLine } else { '' }
    }
}

$cpuTotal = [math]::Round((($rows | Measure-Object CpuNowPct -Sum).Sum) / $cores)

Section 'SYSTEM'
"RAM      $freeGB GB free of $totalGB GB"
"Commit   $commitUsedGB GB used of $commitLimitGB GB limit (RAM + pagefile)"
"Compress $compressGB GB in Memory Compression (high = RAM pressure, pages squeezed)"
"CPU      $cpuTotal% of $cores logical cores over ${SampleSeconds}s"
"Uptime   $([math]::Round(($now - $os.LastBootUpTime).TotalDays, 1)) days"

Section "CPU NOW (top $Top, 100 = one core)"
$rows | Where-Object CpuNowPct -gt 0 | Sort-Object CpuNowPct -Descending | Select-Object -First $Top |
    Format-Table Name, Id, CpuNowPct, CpuMin, AgeH, Threads, @{n = 'Cmd'; e = { Short $_.Cmd 70 } } -AutoSize | Out-String -Width 220

Section "APPS BY PRIVATE MEMORY (commit, summed per name)"
$rows | Group-Object Name | ForEach-Object {
    [pscustomobject]@{
        Name   = $_.Name
        Count  = $_.Count
        PrivMB = ($_.Group | Measure-Object PrivMB -Sum).Sum
        WsMB   = ($_.Group | Measure-Object WsMB -Sum).Sum
        CpuNow = ($_.Group | Measure-Object CpuNowPct -Sum).Sum
    }
} | Sort-Object PrivMB -Descending | Select-Object -First $Top | Format-Table -AutoSize | Out-String -Width 220

Section "SINGLE PROCESSES BY PRIVATE MEMORY (PrivMB >> WsMB means it is paged out)"
$rows | Sort-Object PrivMB -Descending | Select-Object -First $Top |
    Format-Table Name, Id, PrivMB, WsMB, AgeH, @{n = 'Cmd'; e = { Short $_.Cmd 90 } } -AutoSize | Out-String -Width 220

Section "LIFETIME CPU HOGS (CPU minutes per hour alive; 60 = one core flat out)"
$rows | Where-Object { $_.AgeH -gt 1 } |
    Select-Object Name, Id, CpuMin, AgeH, @{n = 'CpuMinPerH'; e = { [math]::Round($_.CpuMin / $_.AgeH, 1) } }, Threads, @{n = 'Cmd'; e = { Short $_.Cmd 70 } } |
    Sort-Object CpuMinPerH -Descending | Select-Object -First $Top | Format-Table -AutoSize | Out-String -Width 220

Section "DUPLICATE COMMAND LINES (orphan suspects; browsers and svchost skipped)"
$skip = 'chrome', 'msedge', 'svchost', 'conhost', 'RuntimeBroker', 'Discord', 'Notion', 'steamwebhelper', 'Code'
$dups = $rows | Where-Object { $_.Cmd -and $skip -notcontains $_.Name } | Group-Object Cmd | Where-Object Count -gt 1
if ($dups) {
    foreach ($g in $dups) {
        "x$($g.Count)  $(Short $g.Name 120)"
        $g.Group | Sort-Object AgeH -Descending | ForEach-Object {
            "      pid $($_.Id)  age $($_.AgeH)h  cpuNow $($_.CpuNowPct)%  cpuMin $($_.CpuMin)  threads $($_.Threads)  priv $($_.PrivMB)MB"
        }
    }
} else { '(none)' }

Section "LISTENING PORTS for the processes above"
$ids = ($dups | ForEach-Object { $_.Group.Id }) + ($rows | Sort-Object CpuNowPct -Descending | Select-Object -First 5).Id | Sort-Object -Unique
$ports = Get-NetTCPConnection -State Listen | Where-Object { $ids -contains $_.OwningProcess }
if ($ports) { $ports | Sort-Object OwningProcess | Format-Table OwningProcess, LocalAddress, LocalPort -AutoSize | Out-String } else { '(none)' }
