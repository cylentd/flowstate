# Where this repo's checkout lives. Dot-sourced by install.ps1 and run-job.ps1.
#
# repo_home.py resolves the checkout. Keep the legacy names for install.ps1 and rename preflight.

$RepoOldRelative = ("Github" + "/agent-config")
$RepoNewRelative = ("Projects" + "/flowstate")

function Test-Junction($path) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    return ($null -ne $item) -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)
}

function Get-RepoHome([string]$UserHome = $env:USERPROFILE) {
    if ($env:FLOWSTATE_HOME) { return $env:FLOWSTATE_HOME }
    $result = & python (Join-Path $PSScriptRoot "repo_home.py") --json "--user-home=$UserHome"
    if ($LASTEXITCODE -ne 0 -or -not $result) { throw "repo_home.py could not resolve the Flowstate checkout" }
    $selection = $result | ConvertFrom-Json
    if ($selection.warning) { [Console]::Error.WriteLine($selection.warning) }
    return $selection.path
}

# True when stub text imports $RelPath from either name of the checkout, under the old or new root.
function Test-StubImport([string]$Text, [string]$RelPath) {
    $names = ($RepoOldRelative, $RepoNewRelative | ForEach-Object { [regex]::Escape($_) }) -join "|"
    return [bool]($Text -match ("~/(" + $names + ")/" + [regex]::Escape($RelPath)))
}
