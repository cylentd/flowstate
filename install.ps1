<#
.SYNOPSIS
  Install Flowstate's linked user configuration. Python implements the installer.
.PARAMETER Check
  Report installation drift without changing anything.
.PARAMETER Capture
  Capture Claude settings and statusline in the canonical checkout.
.PARAMETER Extras
  The optional parts to have: all, none, or any of rules, git-hooks, jobs.
.PARAMETER Uninstall
  Take out what installs added and put back what they replaced.
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Capture,
    [switch]$Rollback,
    [switch]$Uninstall,
    [string]$UpgradeFrom,
    [string[]]$ArchiveConfig,
    [string]$UserHome,
    [string]$Repo,
    [switch]$AllJobs,
    [string[]]$Extras
)

$ErrorActionPreference = "Stop"
$InstallerArgs = @()
if ($Check) { $InstallerArgs += "--check" }
if ($Capture) { $InstallerArgs += "--capture" }
if ($Rollback) { $InstallerArgs += "--rollback" }
if ($Uninstall) { $InstallerArgs += "--uninstall" }
if ($Extras) { $InstallerArgs += @("--extras", ($Extras -join ",")) }
if ($UpgradeFrom) { $InstallerArgs += @("--upgrade-from", $UpgradeFrom) }
foreach ($item in $ArchiveConfig) { $InstallerArgs += @("--archive-config", $item) }
if ($UserHome) { $InstallerArgs += @("--user-home", $UserHome) }
if ($Repo) { $InstallerArgs += @("--repo", $Repo) }
if ($AllJobs) { $InstallerArgs += "--all-jobs" }
& python "$PSScriptRoot/install.py" @InstallerArgs
exit $LASTEXITCODE
