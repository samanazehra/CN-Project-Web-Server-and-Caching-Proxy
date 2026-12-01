<#
  setup_router.ps1  -  turns this Windows laptop into router R1 (Laptop A) or R2 (Laptop B)

  What it does (everything is undone by teardown_router.ps1):
    1. Finds the Microsoft KM-TEST Loopback adapter(s) you installed and names them
         Laptop A : LAN-CLIENT (192.168.10.0/24)  and  LAN-PROXY (192.168.20.0/24)
         Laptop B : LAN-SERVER (192.168.30.0/24)
    2. Gives each LAN a router address (.1) and a host address (.10)
    3. Enables IPv4 forwarding (router mode) + weak-host send/receive on Wi-Fi and the LANs
    4. Adds static routes to the far-side subnets via the other laptop's Wi-Fi IP
       (ActiveStore = temporary, they disappear on reboot)
    5. Opens Windows Firewall for ping/traceroute and the HTTP port

  Usage (PowerShell **as Administrator**, from the project folder):
    Laptop A:  powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role A -PeerIP <Laptop B Wi-Fi IP>
    Laptop B:  powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role B -PeerIP <Laptop A Wi-Fi IP>
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("A", "B")][string]$Role,
    [Parameter(Mandatory = $true)][string]$PeerIP,
    [string]$WifiAlias = ""
)

$ErrorActionPreference = "Stop"
$RuleGroup = "CN-P20"

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Stop-WithError($msg) { Write-Host "`nERROR: $msg" -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- admin check
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Stop-WithError "Run PowerShell as Administrator (right-click PowerShell -> Run as administrator)."
}

# ---------------------------------------------------------------- Wi-Fi adapter
Write-Step "Finding the Wi-Fi adapter"
if ($WifiAlias -eq "") {
    $wifi = Get-NetAdapter | Where-Object { $_.Status -eq "Up" -and $_.PhysicalMediaType -match "802.11" } | Select-Object -First 1
    if (-not $wifi) { Stop-WithError "No connected Wi-Fi adapter found. Connect to the Wi-Fi first (or pass -WifiAlias)." }
    $WifiAlias = $wifi.Name
}
$wifiIP = (Get-NetIPAddress -InterfaceAlias $WifiAlias -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -ne "WellKnown" } | Select-Object -First 1)
if (-not $wifiIP) { Stop-WithError "Wi-Fi adapter '$WifiAlias' has no IPv4 address." }
Write-Host "Wi-Fi adapter: $WifiAlias   IP: $($wifiIP.IPAddress)/$($wifiIP.PrefixLength)   peer: $PeerIP"

# The project subnets must not clash with the Wi-Fi network itself.
$wifiNet = ([ipaddress]$wifiIP.IPAddress).GetAddressBytes()
foreach ($third in 10, 20, 30) {
    if ($wifiIP.PrefixLength -ge 16 -and $wifiNet[0] -eq 192 -and $wifiNet[1] -eq 168 -and ($wifiIP.PrefixLength -lt 24 -or $wifiNet[2] -eq $third)) {
        Stop-WithError "Your Wi-Fi uses 192.168.$($wifiNet[2]).x which overlaps the project subnets (192.168.10/20/30.0/24). Use another Wi-Fi network or a phone hotspot."
    }
}

# ---------------------------------------------------------------- loopback LANs
Write-Step "Configuring the virtual LAN adapters (Microsoft KM-TEST Loopback)"
if ($Role -eq "A") {
    $lans = @(
        @{ Name = "LAN-CLIENT"; Router = "192.168.10.1"; Host = "192.168.10.10" },
        @{ Name = "LAN-PROXY";  Router = "192.168.20.1"; Host = "192.168.20.10" }
    )
    $routes = @("192.168.30.0/24")
    $httpPort = 3128
} else {
    $lans = @(
        @{ Name = "LAN-SERVER"; Router = "192.168.30.1"; Host = "192.168.30.10" }
    )
    $routes = @("192.168.10.0/24", "192.168.20.0/24")
    $httpPort = 8080
}

$loopbacks = @(Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceDescription -like "*KM-TEST Loopback*" } | Sort-Object ifIndex)
if ($loopbacks.Count -lt $lans.Count) {
    Write-Host "Found $($loopbacks.Count) loopback adapter(s) but Laptop $Role needs $($lans.Count)." -ForegroundColor Yellow
    Write-Host "Install them: Win+R -> hdwwiz -> Next -> 'Install the hardware that I manually select' -> Network adapters"
    Write-Host "-> Manufacturer: Microsoft -> 'Microsoft KM-TEST Loopback Adapter' -> Next -> Finish. Repeat until you have $($lans.Count)."
    Stop-WithError "Not enough loopback adapters."
}

for ($i = 0; $i -lt $lans.Count; $i++) {
    $lan = $lans[$i]
    # Re-use an adapter that already has the right name, otherwise rename the next free one.
    $adapter = $loopbacks | Where-Object { $_.Name -eq $lan.Name } | Select-Object -First 1
    if (-not $adapter) {
        $adapter = $loopbacks | Where-Object { $_.Name -notlike "LAN-*" } | Select-Object -First 1
        if (-not $adapter) { Stop-WithError "No free loopback adapter for $($lan.Name)." }
        Rename-NetAdapter -Name $adapter.Name -NewName $lan.Name
        $loopbacks = @(Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceDescription -like "*KM-TEST Loopback*" } | Sort-Object ifIndex)
    }
    Enable-NetAdapter -Name $lan.Name -Confirm:$false -ErrorAction SilentlyContinue
    Set-NetIPInterface -InterfaceAlias $lan.Name -AddressFamily IPv4 -Dhcp Disabled
    Get-NetIPAddress -InterfaceAlias $lan.Name -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
    New-NetIPAddress -InterfaceAlias $lan.Name -IPAddress $lan.Router -PrefixLength 24 -SkipAsSource $true | Out-Null
    New-NetIPAddress -InterfaceAlias $lan.Name -IPAddress $lan.Host -PrefixLength 24 | Out-Null
    Set-NetIPInterface -InterfaceAlias $lan.Name -AddressFamily IPv4 -InterfaceMetric 500
    Write-Host ("{0,-11} router {1,-14} host {2}" -f $lan.Name, $lan.Router, $lan.Host)
}

# ---------------------------------------------------------------- router mode
Write-Step "Enabling IPv4 forwarding (router mode) and weak-host send/receive"
$ifaces = @($WifiAlias) + ($lans | ForEach-Object { $_.Name })
foreach ($if in $ifaces) {
    Set-NetIPInterface -InterfaceAlias $if -AddressFamily IPv4 -Forwarding Enabled -WeakHostSend Enabled -WeakHostReceive Enabled
}
Get-NetIPInterface -AddressFamily IPv4 -InterfaceAlias $ifaces | Format-Table InterfaceAlias, Forwarding, WeakHostSend, WeakHostReceive -AutoSize

# ---------------------------------------------------------------- static routes
Write-Step "Adding static routes via $PeerIP (temporary - removed on reboot)"
foreach ($prefix in $routes) {
    Get-NetRoute -DestinationPrefix $prefix -ErrorAction SilentlyContinue | Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue
    New-NetRoute -DestinationPrefix $prefix -InterfaceAlias $WifiAlias -NextHop $PeerIP -RouteMetric 1 -PolicyStore ActiveStore | Out-Null
    Write-Host "route $prefix -> $PeerIP via $WifiAlias"
}

# ---------------------------------------------------------------- firewall
Write-Step "Opening Windows Firewall (ICMP echo for ping/tracert, TCP $httpPort)"
Get-NetFirewallRule -Group $RuleGroup -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName "CN-P20 ICMPv4 Echo In" -Group $RuleGroup -Direction Inbound -Protocol ICMPv4 -IcmpType 8 -Action Allow -Profile Any | Out-Null
New-NetFirewallRule -DisplayName "CN-P20 ICMPv4 TimeExceeded In" -Group $RuleGroup -Direction Inbound -Protocol ICMPv4 -IcmpType 11 -Action Allow -Profile Any | Out-Null
New-NetFirewallRule -DisplayName "CN-P20 HTTP TCP $httpPort In" -Group $RuleGroup -Direction Inbound -Protocol TCP -LocalPort $httpPort -Action Allow -Profile Any | Out-Null
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
    New-NetFirewallRule -DisplayName "CN-P20 Python In" -Group $RuleGroup -Direction Inbound -Program $py.Source -Action Allow -Profile Any | Out-Null
}

# ---------------------------------------------------------------- summary
Write-Step "Routing table (IPv4, project subnets)"
Get-NetRoute -AddressFamily IPv4 | Where-Object { $_.DestinationPrefix -like "192.168.*" -and $_.DestinationPrefix -notlike "*/32" } |
    Sort-Object DestinationPrefix | Format-Table DestinationPrefix, NextHop, InterfaceAlias, RouteMetric -AutoSize

Write-Step "Testing reachability of the peer"
if (Test-Connection -ComputerName $PeerIP -Count 2 -Quiet) {
    Write-Host "Peer $PeerIP answers ping." -ForegroundColor Green
} else {
    Write-Host "Peer $PeerIP does not answer yet (run this script on the other laptop too, then try again)." -ForegroundColor Yellow
}
Write-Host "`nLaptop $Role is configured as router R$(if ($Role -eq 'A') {'1'} else {'2'})." -ForegroundColor Green
