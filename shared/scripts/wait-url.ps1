# Wait until a URL answers, then exit 0. Exit 1 after -Seconds without an answer.
#   wait-url.ps1 http://127.0.0.1:8188/system_stats [-Seconds 300]
param([Parameter(Mandatory)][string]$Url, [int]$Seconds = 300)
$deadline = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $deadline) {
    try {
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 $Url | Out-Null
        Write-Output "up: $Url"
        exit 0
    } catch { Start-Sleep -Seconds 2 }
}
Write-Output "timeout: $Url did not answer in $Seconds s"
exit 1
