# Blocks outbound TCP to the public internet except on the ports listed below, and logs what it drops.
# Run once from an admin PowerShell; -Remove undoes it. Windows keeps the rule across restarts.
#
# The list came from one snapshot of live connections on 2026-11-01 (80, 443, 5228), this PC's Riot and
# Steam logs, and Riot's and Steam's published ports. Anything else that breaks shows up in the drop log:
# add its port below and run this again. Git uses HTTPS in every repo and ~/.ssh holds no key, so no
# real work needs port 22. The Cursor marketplace payload (2026-10-29) needed 22 for its reverse tunnel
# and 8099 for its beacon, and both stop here.
#
# Limit: 443 stays open, so malware that sends data over HTTPS still gets out. This narrows the exits
# and keeps a record; it does not close them. UDP is not touched, so Discord voice and QUIC keep working.
#
# Tailnet, LAN and loopback addresses are outside $PUBLIC_RANGES, so local work keeps every port.

param([switch]$Remove)

$RULE_NAME = "agent-guard-block-odd-ports"
$TOP_PORT = 65535
$WEB_PORTS = @(53, 80, 443)  # DNS over TCP, HTTP, HTTPS
$CHROME_PUSH_PORTS = @(5228, 5229, 5230)  # Google FCM; 5228 seen live on 2026-11-01
$RIOT_PORTS = @(2099, 5222, 5223, 8088) + (8393..8400)  # Riot client, chat, spectator, patcher
$STEAM_PORTS = 27015..27050  # Steam login and downloads
$ALLOWED_PORTS = $WEB_PORTS + $CHROME_PUSH_PORTS + $RIOT_PORTS + $STEAM_PORTS
$PUBLIC_RANGES = @(
    "1.0.0.0-9.255.255.255",
    "11.0.0.0-100.63.255.255",
    "100.128.0.0-126.255.255.255",
    "128.0.0.0-169.253.255.255",
    "169.255.0.0-172.15.255.255",
    "172.32.0.0-192.167.255.255",
    "192.169.0.0-223.255.255.255",
    "2000::-3fff:ffff:ffff:ffff:ffff:ffff:ffff:ffff"
)

function Get-BlockedPorts {
    $start = 1
    foreach ($port in ($ALLOWED_PORTS | Sort-Object) + ($TOP_PORT + 1)) {
        if ($port -gt $start) {
            if ($port - 1 -eq $start) { "$start" } else { "$start-$($port - 1)" }
        }
        $start = $port + 1
    }
}

function Test-EgressRule {
    # Reading a rule needs no admin. guard_watch.py and guard-status.ps1 both ask here, so the name stays
    # in one place. A rule that is missing or disabled blocks nothing, so both count as off.
    $rules = @(Get-NetFirewallRule -DisplayName $RULE_NAME -ErrorAction SilentlyContinue)
    $rules.Count -gt 0 -and @($rules | Where-Object { $_.Enabled -ne "True" }).Count -eq 0
}

function Invoke-EgressGuard {
    # Every firewall cmdlet names -ErrorAction: a function's preference does not reach module cmdlets,
    # and a rejected rule must never print "On:".
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Needs an admin PowerShell. Nothing changed."
    }
    Get-NetFirewallRule -DisplayName $RULE_NAME -ErrorAction SilentlyContinue |
        Remove-NetFirewallRule -ErrorAction Stop
    if ($Remove) {
        Set-NetFirewallProfile -Profile Domain, Private, Public -LogBlocked False -ErrorAction Stop
        Write-Host "Removed $RULE_NAME and turned drop logging off."
        return
    }
    New-NetFirewallRule -DisplayName $RULE_NAME -Direction Outbound -Action Block -Protocol TCP `
        -RemotePort (Get-BlockedPorts) -RemoteAddress $PUBLIC_RANGES -Profile Any -ErrorAction Stop | Out-Null
    $log = [Environment]::ExpandEnvironmentVariables((Get-NetFirewallProfile -Profile Private).LogFileName)
    New-Item -ItemType Directory -Force (Split-Path $log) -ErrorAction Stop | Out-Null
    Set-NetFirewallProfile -Profile Domain, Private, Public -LogBlocked True -ErrorAction Stop
    Write-Host "On: outbound TCP to public addresses is limited to $($ALLOWED_PORTS.Count) ports."
    Write-Host "Drop log: $log"
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-EgressGuard }
