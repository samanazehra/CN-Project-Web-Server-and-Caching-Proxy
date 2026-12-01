<#
  show_routing.ps1 - prints and saves the routing evidence required by the project
  (routing table, interface addresses, forwarding state, ping + traceroute).

    powershell -ExecutionPolicy Bypass -File scripts\show_routing.ps1 -Role A
    powershell -ExecutionPolicy Bypass -File scripts\show_routing.ps1 -Role B

  Output: evidence\routing_laptopA.txt / routing_laptopB.txt  (take a screenshot of the window too)
#>
param([Parameter(Mandatory = $true)][ValidateSet("A", "B")][string]$Role)

$root = Split-Path -Parent $PSScriptRoot
$outDir = Join-Path $root "evidence"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$out = Join-Path $outDir "routing_laptop$Role.txt"

if ($Role -eq "A") {
    $targets = @("192.168.30.1", "192.168.30.10"); $src = "192.168.10.10"
} else {
    $targets = @("192.168.10.10", "192.168.20.10"); $src = "192.168.30.10"
}

$sections = @()
$sections += "===== Laptop $Role ($(if ($Role -eq 'A') {'R1: client + proxy'} else {'R2: origin server'})) - $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ====="
$sections += "`n----- ipconfig (project interfaces) -----"
$sections += (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -like "LAN-*" -or $_.InterfaceAlias -like "Wi-Fi*" } |
    Format-Table InterfaceAlias, IPAddress, PrefixLength -AutoSize | Out-String)
$sections += "----- forwarding (router mode) -----"
$sections += (Get-NetIPInterface -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -like "LAN-*" -or $_.InterfaceAlias -like "Wi-Fi*" } |
    Format-Table InterfaceAlias, Forwarding, WeakHostSend, WeakHostReceive -AutoSize | Out-String)
$sections += "----- route print -4 -----"
$sections += (route print -4 | Out-String)
foreach ($t in $targets) {
    $sections += "----- ping -n 4 -S $src $t -----"
    $sections += (ping -n 4 -S $src $t | Out-String)
    $sections += "----- tracert -d -w 1000 $t -----"
    $sections += (tracert -d -w 1000 -h 8 $t | Out-String)
}
$text = $sections -join "`n"
$text | Out-File -Encoding utf8 $out
Write-Host $text
Write-Host "`nSaved to $out" -ForegroundColor Green
