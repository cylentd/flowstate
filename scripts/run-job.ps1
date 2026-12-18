# Every agent-config scheduled job starts here: bring ~/.agent-config-code to origin/main, then run
# the job's script from it. Registered by install.ps1 as `run-job.ps1 <script.ps1> [args...]`.
#
#
# The copy is detached and holds nothing of its own (logs and data live elsewhere), so every run may
# reset it. A failed fetch or a busy index (two jobs starting in the same second) is not fatal: the
# job runs on the code already there, which was origin/main as of the last successful refresh.
# A plain param block, not [Parameter()]: that would make this an advanced script, which has no
# $args. Anything after the script path (`-Kind morning`) lands in $args and is forwarded with its
# parameter names intact.
param([string]$Script)

$ErrorActionPreference = "Continue"
. "$PSScriptRoot\repo-home.ps1"
$canonical = Get-RepoHome
$code = Join-Path $env:USERPROFILE ".agent-config-code"

git -C $canonical fetch --quiet origin main 2>$null
if (-not (Test-Path (Join-Path $code ".git"))) {
    git -C $canonical worktree add --detach $code origin/main --quiet 2>$null
}
$want = (git -C $canonical rev-parse origin/main 2>$null)
$have = (git -C $code rev-parse HEAD 2>$null)
if ($want -and $want -ne $have) {
    git -C $code checkout --detach --force --quiet $want 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Warning "run-job: could not move $code to origin/main; running on $have" }
}

# The registered path names the script inside $code, so this is the refreshed copy.
if (-not $Script) { Write-Error "usage: run-job.ps1 <script.ps1> [args...]"; exit 2 }
& $Script @args
exit $LASTEXITCODE
