<#
.SYNOPSIS
  Install Flowstate's linked user configuration. Python implements the installer.
.PARAMETER Check
  Report installation drift without changing anything.
.PARAMETER Capture
  Capture Claude settings and statusline in the canonical checkout.
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Capture,
    [switch]$Rollback,
    [string]$UpgradeFrom,
    [string[]]$ArchiveConfig,
    [string]$UserHome,
    [string]$Repo,
    [switch]$AllJobs
)

$ErrorActionPreference = "Stop"
$InstallerArgs = @()
if ($Check) { $InstallerArgs += "--check" }
if ($Capture) { $InstallerArgs += "--capture" }
if ($Rollback) { $InstallerArgs += "--rollback" }
if ($UpgradeFrom) { $InstallerArgs += @("--upgrade-from", $UpgradeFrom) }
foreach ($item in $ArchiveConfig) { $InstallerArgs += @("--archive-config", $item) }
if ($UserHome) { $InstallerArgs += @("--user-home", $UserHome) }
if ($Repo) { $InstallerArgs += @("--repo", $Repo) }
if ($AllJobs) { $InstallerArgs += "--all-jobs" }
& python "$PSScriptRoot/install.py" @InstallerArgs
exit $LASTEXITCODE
