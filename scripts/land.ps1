<#
.SYNOPSIS
  Compatibility entry point for scripts/land.py.
.PARAMETER DryRun
  Print the landing plan without running checks or pushing.
.PARAMETER Yes
  Confirm landing a diff that requires consent.
#>
param(
    [switch]$DryRun,
    [switch]$Yes,
    [switch]$Direct,
    [switch]$PreparePR,
    [string]$RemoteTests
)

$ErrorActionPreference = "Stop"
$argv = @((Join-Path $PSScriptRoot "land.py"))
if ($DryRun) { $argv += "--dry-run" }
if ($Yes) { $argv += "--yes" }
if ($Direct) { $argv += "--direct" }
if ($PreparePR) { $argv += "--prepare-pr" }
if ($RemoteTests) { $argv += @("--remote-tests", $RemoteTests) }
& python @argv
exit $LASTEXITCODE
