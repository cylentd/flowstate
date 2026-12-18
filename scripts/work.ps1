# `work`: cross-repo status board of every open branch and worktree under each $Root
# (default $HOME\Github and $HOME\Projects).
#
#   powershell -NoProfile -File scripts\work.ps1 [-Root <path>] [-All]
#   powershell -NoProfile -Command "& scripts\work.ps1 -Root <path>,<path>"   (-File takes one)
#
# Read-only. Runs only `git for-each-ref`, `git worktree list --porcelain`,
# `git status --porcelain`, `git check-attr`, `git branch --no-merged`, `git rev-list --count`,
# `git merge-base --is-ancestor` and `git config --get` against each repo's local
# refs -- never fetch, checkout, commit, stash, or a config write. Safe to run while
# another session or scheduled job holds a worktree.
#
# A cross-repo pair is recorded on the branch itself:
#   git config branch.<b>.description "pairs sample-api:<b>, lands after it"
# This script reads that description (never writes it) to resolve a branch's
# "waits on" state.
#
# Detached worktrees whose path starts with "$HOME\." (e.g. .sample-api-code,
# .worker-app-rebuild) belong to scheduled jobs, not open work -- they are excluded
# from every repo's worktree list before anything else runs.

[CmdletBinding()]
param(
    [string[]]$Root = @((Join-Path $HOME "Github"), (Join-Path $HOME "Projects")),
    [switch]$All
)

$ErrorActionPreference = "Stop"

function Normalize-Path([string]$p) {
    return ($p -replace '/', '\').TrimEnd('\')
}

# Job-owned worktrees live directly under $HOME\.<name> (e.g. .sample-api-code) --
# this is that prefix, dot included, so it never matches an ordinary repo path.
$homeDotPrefix = (Normalize-Path $HOME) + '\.'
$worktreePrefix = "worktree "

# Uncommitted tracked changes, minus build output. A repo marks its build output `merge=ours` in
# .gitattributes (worker-app's index.html, build.json, games/**), and its land script folds those
# in at land time, so they are not unfinished work and must not read as "dirty". The attributes
# are read from the base branch, not the worktree: a branch cut before a file was marked would
# otherwise call that file unfinished work until it rebases.
function Get-Dirt([string]$wtPath, [string]$base) {
    $lines = @(& git --no-optional-locks -C $wtPath status --porcelain --untracked-files=no 2>$null | Where-Object { $_ })
    if ($lines.Count -eq 0) { return @() }
    $paths = @($lines | ForEach-Object { $_.Substring(3).Trim('"') })
    $ours = @(& git -C $wtPath check-attr "--source=$base" merge -- @paths 2>$null |
        Where-Object { $_ -like "*: merge: ours" } | ForEach-Object { $_ -replace ': merge: ours$', '' })
    return @($paths | Where-Object { $_ -notin $ours })
}

function Get-Base([string]$repoPath) {
    $hasMain = & git -C $repoPath rev-parse --verify --quiet refs/heads/main 2>$null
    if ($LASTEXITCODE -eq 0) { return "main" }
    $hasMaster = & git -C $repoPath rev-parse --verify --quiet refs/heads/master 2>$null
    if ($LASTEXITCODE -eq 0) { return "master" }
    # Neither: an archive or a spike checkout. It has no base to compare against, so no board rows.
    return $null
}

# Where a directory link points, as a full path; a symlink may store a relative target.
function Resolve-LinkTarget($dir) {
    $target = [string]@($dir.Target)[0]
    if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path $dir.Parent.FullName $target }
    return Normalize-Path ([System.IO.Path]::GetFullPath($target))
}

function Get-Worktrees([string]$repoPath) {
    $raw = & git -C $repoPath worktree list --porcelain 2>$null
    $entries = @()
    $cur = $null
    foreach ($line in $raw) {
        if ($line -eq "") {
            if ($cur) { $entries += [pscustomobject]$cur }
            $cur = $null
            continue
        }
        if (-not $cur) { $cur = @{ path = ""; branch = $null; detached = $false; locked = $false } }
        if ($line.StartsWith($worktreePrefix)) { $cur.path = $line.Substring($worktreePrefix.Length) }
        elseif ($line -like "branch *") { $cur.branch = $line.Substring(7) -replace '^refs/heads/', '' }
        elseif ($line -eq "detached") { $cur.detached = $true }
        elseif ($line -like "locked*") { $cur.locked = $true }
    }
    if ($cur) { $entries += [pscustomobject]$cur }

    # Job-owned worktrees live directly under $HOME\.<name>; they are not open work. Neither is a
    # wake home (<repo>\.claude\wake-home, see claude/lead-settings.md): a permanent detached worktree.
    return $entries | Where-Object {
        $normalized = Normalize-Path $_.path
        -not $normalized.StartsWith($homeDotPrefix, [System.StringComparison]::OrdinalIgnoreCase) -and
        -not $normalized.EndsWith("\.claude\wake-home", [System.StringComparison]::OrdinalIgnoreCase)
    }
}

function Trim-Text([string]$s, [int]$len) {
    if (-not $s) { return "" }
    if ($s.Length -le $len) { return $s }
    return $s.Substring(0, $len)
}

$now = Get-Date

# repoPath -> base branch name, filled in as repos are scanned; reused when resolving pairs.
$baseCache = @{}
function Get-BaseCached([string]$repoPath) {
    $key = Normalize-Path $repoPath
    if (-not $baseCache.ContainsKey($key)) { $baseCache[$key] = Get-Base $repoPath }
    return $baseCache[$key]
}

$found = @(foreach ($r in $Root) {
    Get-ChildItem -LiteralPath $r -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName ".git") }
})
# A link to a repo that is already listed under its real path is the same repo, not a second one
# (~\Github\demo-app points at ~\Projects\demo-app).
$realPaths = @($found | Where-Object { -not $_.LinkType } | ForEach-Object { Normalize-Path $_.FullName })
$repos = @($found | Where-Object {
    -not $_.LinkType -or (Resolve-LinkTarget $_) -notin $realPaths
})

$rows = @()

foreach ($repoDir in $repos) {
    $repoName = $repoDir.Name
    $repoPath = $repoDir.FullName
    $repoPathNorm = Normalize-Path $repoPath
    $base = Get-BaseCached $repoPath
    if (-not $base) { continue }

    $worktrees = Get-Worktrees $repoPath
    $branchByWorktree = @{}
    foreach ($wt in $worktrees) { if ($wt.branch) { $branchByWorktree[$wt.branch] = $wt } }

    # Commit dates for every local branch, one call, no per-commit loop.
    $refLines = & git -C $repoPath for-each-ref "refs/heads" --format="%(refname:short)|%(committerdate:unix)" 2>$null
    $commitDate = @{}
    foreach ($l in $refLines) {
        $parts = $l -split '\|'
        if ($parts.Count -eq 2) { $commitDate[$parts[0]] = [long]$parts[1] }
    }

    # Candidates: unmerged into base, plus anything checked out in a worktree.
    $candidates = New-Object System.Collections.Generic.HashSet[string]
    $unmerged = & git -C $repoPath branch --no-merged $base --format="%(refname:short)" 2>$null
    foreach ($b in $unmerged) { if ($b) { [void]$candidates.Add($b) } }
    foreach ($wt in $worktrees) {
        if ($wt.branch -and $wt.branch -ne $base) { [void]$candidates.Add($wt.branch) }
    }

    # Base-checkout dirty row: find wherever $base itself is checked out.
    $baseWt = $worktrees | Where-Object { $_.branch -eq $base } | Select-Object -First 1
    if ($baseWt) {
        $dirty = Get-Dirt $baseWt.path $base
        if ($dirty) {
            $where = if ((Normalize-Path $baseWt.path) -eq $repoPathNorm) { "main checkout" } else { Split-Path $baseWt.path -Leaf }
            $age = if ($commitDate.ContainsKey($base)) { [math]::Floor(($now - [DateTimeOffset]::FromUnixTimeSeconds($commitDate[$base]).LocalDateTime).TotalDays) } else { 0 }
            $rows += [pscustomobject]@{
                Repo = $repoName; Branch = $base; Where = $where
                Age = "${age}d"; AgeDays = $age; Pair = ""; State = "base dirty"
            }
        }
    }

    foreach ($branch in $candidates) {
        $wt = $branchByWorktree[$branch]
        $where = if ($wt) {
            if ((Normalize-Path $wt.path) -eq $repoPathNorm) { "main checkout" } else { Split-Path $wt.path -Leaf }
        } else { "-" }

        $ageDays = 0
        if ($commitDate.ContainsKey($branch)) {
            $ageDays = [math]::Floor(($now - [DateTimeOffset]::FromUnixTimeSeconds($commitDate[$branch]).LocalDateTime).TotalDays)
            if ($ageDays -lt 0) { $ageDays = 0 }
        }

        $descRaw = & git -C $repoPath config --get "branch.$branch.description" 2>$null
        $desc = if ($LASTEXITCODE -eq 0) { $descRaw } else { "" }
        $pairDisplay = Trim-Text $desc 30

        $ahead = 0
        $aheadOut = & git -C $repoPath rev-list --count "$base..$branch" 2>$null
        if ($aheadOut) { $ahead = [int]$aheadOut }

        # state: first match wins.
        $state = $null

        if ($wt) {
            $dirty = Get-Dirt $wt.path $base
            if ($dirty) { $state = "dirty" }
        }

        if (-not $state -and $desc) {
            if ($desc -match '([A-Za-z0-9_.\-]+):([A-Za-z0-9_./\-]+)') {
                $pairRepo = $Matches[1]
                $pairBranch = $Matches[2]
                $pairRepoPath = $Root | ForEach-Object { Join-Path $_ $pairRepo } |
                    Where-Object { Test-Path (Join-Path $_ ".git") } | Select-Object -First 1
                if ($pairRepoPath) {
                    $exists = & git -C $pairRepoPath rev-parse --verify --quiet "refs/heads/$pairBranch" 2>$null
                    $pairBranchExists = ($LASTEXITCODE -eq 0)
                    $pairBase = Get-BaseCached $pairRepoPath
                    if ($pairBranchExists -and $pairBase) {
                        & git -C $pairRepoPath merge-base --is-ancestor $pairBranch $pairBase 2>$null
                        if ($LASTEXITCODE -ne 0) { $state = "waits on $pairDisplay" }
                    }
                }
            }
        }

        if (-not $state -and $ageDays -gt 3) { $state = "parked" }
        if (-not $state -and $ahead -gt 0) { $state = "ready" }
        if (-not $state) { $state = "empty" }

        $rows += [pscustomobject]@{
            Repo = $repoName; Branch = $branch; Where = $where
            Age = "${ageDays}d"; AgeDays = $ageDays; Pair = $pairDisplay; State = $state
        }
    }
}

function SortKey([string]$state) {
    if ($state -eq "ready") { return 0 }
    if ($state -eq "dirty" -or $state -eq "base dirty") { return 1 }
    if ($state -like "waits on*") { return 2 }
    if ($state -eq "empty") { return 3 }
    if ($state -eq "parked") { return 4 }
    return 5
}

# Footer counts reflect every real row, before parked rows collapse.
$counts = @{}
foreach ($r in $rows) {
    $bucket = if ($r.State -eq "base dirty") { "dirty" } elseif ($r.State -like "waits on*") { "waits" } else { $r.State }
    if (-not $counts.ContainsKey($bucket)) { $counts[$bucket] = 0 }
    $counts[$bucket]++
}

$display = @()
if ($All) {
    $display = $rows
} else {
    $parked = $rows | Where-Object { $_.State -eq "parked" }
    $other = $rows | Where-Object { $_.State -ne "parked" }
    $display = $other
    $parkedByRepo = $parked | Group-Object Repo
    foreach ($g in $parkedByRepo) {
        $oldest = ($g.Group | Measure-Object -Property AgeDays -Maximum).Maximum
        $display += [pscustomobject]@{
            Repo = $g.Name; Branch = "($($g.Count) parked)"; Where = "-"
            Age = "${oldest}d"; AgeDays = $oldest; Pair = ""; State = "parked"
        }
    }
}

$display = $display | Sort-Object @{Expression = { SortKey $_.State }}, Repo, Branch

$display | Format-Table -AutoSize -Property Repo, Branch, Where, Age, Pair, State | Out-Host

$footerParts = @()
foreach ($k in @("ready", "dirty", "waits", "empty", "parked")) {
    $v = if ($counts.ContainsKey($k)) { $counts[$k] } else { 0 }
    $footerParts += "$k`: $v"
}
Write-Host ($footerParts -join "  ")
