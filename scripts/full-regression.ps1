# The nightly full regression: every suite, testsched's included, on origin/main. A land runs only the suites
# its diff selects (scripts/impact.py), so this run is what catches a suite the map should have selected. A
# failure exits non-zero, which the dashboard shows and job-doctor retries.
$logs = Join-Path $env:USERPROFILE ".agent-jobs"
$log = Join-Path $logs ("full-regression-" + (Get-Date -Format "yyyy-MM-dd") + ".txt")
$checkout = Split-Path -Parent $PSScriptRoot
$receipt = Join-Path $env:USERPROFILE ".flowstate/regression/agent-config.json"

# Cleanup retries: 10 x 6 s covers a pytest worker or git child that outlives the runner by a minute.
$removeAttempts = 10  # magic-ok: 10 tries x 6 s = 60 s, enough for a straggler to release the checkout (2026-12-10 log)
$removeWaitSeconds = 6  # magic-ok: pause between delete retries, same reason

function Get-CleanRevision($path) {
    $changes = git -C $path status --porcelain --untracked-files=normal 2>$null
    if ($LASTEXITCODE -ne 0 -or $changes) { return }
    $headRevision = git -C $path rev-parse --verify HEAD 2>$null
    if ($LASTEXITCODE -eq 0) { $headRevision }
}

function Write-JobWarning($message) {
    Add-Content -LiteralPath $log -Value $message
    Write-Warning $message
}

$suiteExit = 1
$scratch = $null
$snapshot = $null
$completion = $null
try {
    [IO.File]::WriteAllText($log, "")
    $revision = git -C $checkout rev-parse --verify HEAD 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $revision) { throw "could not resolve the jobs checkout revision" }
    $scratchName = "full-regression-" + [IO.Path]::GetRandomFileName()
    $scratchPath = Join-Path ([IO.Path]::GetTempPath()) $scratchName
    $scratch = (New-Item -ItemType Directory -Path $scratchPath -ErrorAction Stop).FullName
    $snapshot = Join-Path $scratch "checkout"
    $completion = Join-Path $scratch "completed"
    git -C $checkout -c core.logAllRefUpdates=true worktree add --detach --quiet $snapshot $revision *>> $log
    if ($LASTEXITCODE -ne 0) { throw "could not create the regression checkout at $revision" }
    if ((Get-CleanRevision $snapshot) -ne $revision) { throw "could not verify a clean regression checkout at $revision" }

    # The private HEAD reflog changes even if a suite switches revisions and switches back.
    $headLog = git -C $snapshot rev-parse --path-format=absolute --git-path logs/HEAD 2>$null
    if ($LASTEXITCODE -ne 0) { throw "could not locate the regression checkout HEAD reflog" }
    $initialLog = (Get-FileHash -LiteralPath $headLog -ErrorAction Stop).Hash
    $shallow = git -C $snapshot rev-parse --is-shallow-repository 2>$null
    $landCount = $null
    if ($LASTEXITCODE -eq 0 -and $shallow -eq "false") {
        $count = git -C $snapshot rev-list --first-parent --count $revision 2>$null
        if ($LASTEXITCODE -eq 0) { $landCount = $count }
    }

    Push-Location -LiteralPath $snapshot -ErrorAction Stop
    try {
        # Seed the native exit code in case Python cannot start. A script-local
        # assignment shadows subsequent native updates when run-job.ps1 calls us.
        $global:LASTEXITCODE = 1
        # The suites take the machine-wide land slot, so a land and the nightly never overlap.
        & python (Join-Path $snapshot "shared/skills/testing/scripts/land_slot.py") run -- python (Join-Path $snapshot "scripts/run_suites.py") --full --completion-file $completion *>> $log
        $suiteExit = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $completedAt = [DateTime]::UtcNow.ToString("o", [Globalization.CultureInfo]::InvariantCulture)

    # Read the marker once; a failed read (for example a lock) leaves $markerValue null and falls through to the mismatch handling.
    $markerValue = $null
    $markerState = "missing"
    if ([IO.File]::Exists($completion)) {
        $markerState = "unreadable"
        try { $markerValue = [IO.File]::ReadAllText($completion); $markerState = "'$markerValue'" } catch { $markerValue = $null }
    }
    Add-Content -LiteralPath $log -Value "full-regression: runner exit $suiteExit, marker $markerState"
    if ($suiteExit -notin (0, 1) -or $null -eq $markerValue -or $markerValue -cne [string]$suiteExit) {
        $marker = if ($null -ne $markerValue) { "marker '$markerValue'" } elseif ($markerState -eq "missing") { "no marker" } else { "marker unreadable" }
        throw "runner did not complete (exit $suiteExit, $marker)"
    }
    if (-not $landCount) { throw "could not verify complete history for $revision" }
    if ((Get-CleanRevision $snapshot) -ne $revision -or
        (Get-FileHash -LiteralPath $headLog -ErrorAction SilentlyContinue).Hash -ne $initialLog) {
        # The checkout is deleted below, so this is the only record of what changed.
        git -C $snapshot status --porcelain --untracked-files=normal *>> $log
        Get-Content -LiteralPath $headLog -Tail 3 -ErrorAction SilentlyContinue | Add-Content -LiteralPath $log  # magic-ok: the last few HEAD moves are enough to name the culprit
        throw "checkout changed during the run (started at $revision)"
    }

    $result = if ($suiteExit -eq 0) { "pass" } else { "fail" }
    $writer = Join-Path $snapshot "shared/scripts/full_suite_receipt.py"
    & python $writer $receipt --completed-at $completedAt --result $result --land-count $landCount *>> $log
    if ($LASTEXITCODE -ne 0) { throw "receipt writer exited $LASTEXITCODE for $receipt" }
} catch {
    Write-JobWarning "Full-suite receipt not published: $($_.Exception.Message)"
} finally {
    try {
        if ($scratch) {
            $root = Get-Item -LiteralPath $scratch -ErrorAction Stop
            if ($root.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "scratch directory was redirected" }
            if (Test-Path -LiteralPath $snapshot) {
                $target = Get-Item -LiteralPath $snapshot -ErrorAction Stop
                if ($target.Parent.FullName -ne $scratch -or ($target.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw "regression checkout moved outside its scratch directory"
                }
                # A straggler child can hold the checkout open after the runner exits; wait for it to let go.
                # The first git attempt unregisters the worktree, then fails on the held directory; later attempts
                # delete the directory itself (the .NET call removes a link without following it).
                git -C $checkout worktree remove --force $target.FullName *>> $log
                for ($attempt = 1; (Test-Path -LiteralPath $snapshot) -and $attempt -le $removeAttempts; $attempt++) {
                    try { [IO.Directory]::Delete($snapshot, $true) } catch { Start-Sleep -Seconds $removeWaitSeconds }
                }
                if (Test-Path -LiteralPath $snapshot) { throw "could not remove regression checkout $snapshot" }
                git -C $checkout worktree prune *>> $log
            }
            [IO.File]::Delete($completion)
            [IO.Directory]::Delete($scratch)
        }
    } catch {
        Write-JobWarning "Full-regression cleanup failed: $($_.Exception.Message)"
    }
}

exit $suiteExit
