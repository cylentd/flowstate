# install.ps1 prints one line per guard here. These three live on the machine, outside this repo, and
# install.ps1 cannot set the firewall rule without admin, so a rebuild would lose them with nothing to
# say so. This file only reports; each row's Fix says how to get the guard back.

. "$PSScriptRoot\egress-guard.ps1"

$NPM_WAIT_DAYS = 7  # npm's unit; a new release must be this old before an install takes it
$BUN_WAIT_SECONDS = 604800  # bun's unit; the same 7 days
$UTF8_BOM = [char]0xFEFF  # npm ignores it at the start of a file

function Get-WaitSetting($path, $key, $section = "") {
    # The value the tool itself would use: UTF-8 text, exact-case key, in its own section, last one wins.
    # Decoding by hand keeps a UTF-16 file from reading as fine, because npm would not apply it. Anything that
    # is not a plain whole number, or a file that cannot be read, is 0, so the row fails and install.ps1 goes on.
    try {
        $text = [Text.Encoding]::UTF8.GetString([IO.File]::ReadAllBytes($path)).TrimStart($UTF8_BOM)
        $current = ""
        $wait = 0
        foreach ($line in ($text -split "\r?\n")) {
            if ($line -cmatch '^\s*\[(.+?)\]') { $current = $Matches[1].Trim(); continue }
            if ($current -cne $section -or $line -cnotmatch "^\s*$key\s*=(.*)$") { continue }
            $wait = if ($Matches[1] -cmatch '^\s*(\d+)\s*(#.*)?$') { [int]$Matches[1] } else { 0 }
        }
        $wait
    } catch { 0 }
}

function Get-GuardStatus($userHome) {
    [pscustomobject]@{
        Key = "firewall"
        Ok = (Test-EgressRule)
        Detail = "rule $RULE_NAME must be on"
        Fix = "In an admin PowerShell: <FLOWSTATE_HOME>\scripts\egress-guard.ps1"
    }
    [pscustomobject]@{
        Key = "npm"
        Ok = (Get-WaitSetting (Join-Path $userHome ".npmrc") "min-release-age") -ge $NPM_WAIT_DAYS
        Detail = "~/.npmrc must wait $NPM_WAIT_DAYS days for new releases"
        Fix = "Add min-release-age=$NPM_WAIT_DAYS to ~/.npmrc"
    }
    [pscustomobject]@{
        Key = "bun"
        Ok = (Get-WaitSetting (Join-Path $userHome ".bunfig.toml") "minimumReleaseAge" "install") -ge $BUN_WAIT_SECONDS
        Detail = "~/.bunfig.toml must wait $BUN_WAIT_SECONDS seconds for new releases"
        Fix = "Add minimumReleaseAge = $BUN_WAIT_SECONDS under [install] in ~/.bunfig.toml"
    }
}
